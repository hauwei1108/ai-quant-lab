//go:build linux

package paperday

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func portfolioNextSystemdWake(t *testing.T, plan Plan, after time.Time) time.Time {
	t.Helper()
	command, err := exec.LookPath("systemd-analyze")
	if err != nil {
		t.Skip("systemd-analyze is required to verify the actual calendar parser")
	}
	timers, err := plan.PortfolioTimers()
	if err != nil {
		t.Fatal(err)
	}
	if len(timers) != 1 || timers[0].Persistent {
		t.Fatal("normal wake must remain one non-persistent timer")
	}
	args := []string{"calendar", "--no-pager", "--base-time=" + after.UTC().Format("2006-01-02 15:04:05 MST")}
	args = append(args, strings.Split(timers[0].Calendar, "\n")...)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, command, args...)
	cmd.Env = append(os.Environ(), "TZ=UTC", "LC_ALL=C", "SYSTEMD_COLORS=0")
	raw, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("actual systemd calendar rejected the plan: %v %s", err, raw)
	}
	var next time.Time
	for _, line := range strings.Split(string(raw), "\n") {
		line = strings.TrimSpace(line)
		if !strings.HasPrefix(line, "Next elapse:") {
			continue
		}
		value := strings.TrimSpace(strings.TrimPrefix(line, "Next elapse:"))
		if value == "never" {
			continue
		}
		at, err := time.Parse("Mon 2006-01-02 15:04:05 MST", value)
		if err != nil || !at.After(after) {
			t.Fatalf("invalid next wake %q: %v", value, err)
		}
		if next.IsZero() || at.Before(next) {
			next = at
		}
	}
	if next.IsZero() {
		t.Fatal("systemd returned no next wake")
	}
	return next.In(Taipei())
}

func TestPortfolioSystemdWakeReachesLateDayFinalizeWithoutReopening(t *testing.T) {
	root := os.Getenv("AIQL_VALIDATION_REPOSITORY_ROOT")
	if root == "" {
		var err error
		root, err = filepath.Abs("../..")
		if err != nil {
			t.Fatal(err)
		}
	}
	plan, _, err := LoadDaily(root)
	if err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	for _, tc := range []struct {
		hour, minute, nextHour, nextMinute int
		kind, session                      string
	}{
		{13, 45, 13, 46, "finalize", "day"},
		{14, 58, 14, 59, "finalize", "day"},
		{14, 59, 15, 0, "open", "night"},
	} {
		base := time.Date(2026, 10, 13, tc.hour, tc.minute, 1, 0, Taipei())
		t.Run(base.Format("15:04:05"), func(t *testing.T) {
			next := portfolioNextSystemdWake(t, plan, base)
			want := time.Date(2026, 10, 13, tc.nextHour, tc.nextMinute, 0, 0, Taipei())
			if !next.Equal(want) {
				t.Fatalf("next actual wake=%s, want %s", next, want)
			}
			work, err := plan.PortfolioWork(calendar, next)
			if err != nil || len(work) != 1 || work[0].Kind != tc.kind || work[0].Session != tc.session {
				t.Fatalf("actual wake did not resolve to the bounded work: %+v %v", work, err)
			}
			for _, step := range work {
				if step.Kind == "open" && step.Session == "day" {
					t.Fatal("missed day entry was caught up")
				}
			}
		})
	}
}
