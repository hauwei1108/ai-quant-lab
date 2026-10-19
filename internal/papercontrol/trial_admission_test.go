package papercontrol

import (
	"context"
	"strings"
	"testing"
	"time"
)

// Host admission moved out of the Runtime-native Python inventory. Exercise
// the public Go switch with its real immutable files and scoped OS adapters.
func TestTrialSwitchKeepsDateWindowAndCanaryAdmission(t *testing.T) {
	for _, tc := range []struct {
		name, at, state string
		allowed         bool
	}{
		{"next_day_too_early", "2026-10-01T13:59:00+08:00", "canary", false},
		{"next_day_allowed", "2026-10-01T14:00:00+08:00", "canary", true},
		{"same_day_allowed", "2026-10-02T08:14:00+08:00", "canary", true},
		{"same_day_too_late", "2026-10-02T08:15:00+08:00", "canary", false},
		{"future_date", "2026-09-30T21:00:00+08:00", "canary", false},
		{"draft_not_admitted", "2026-10-01T14:00:00+08:00", "draft", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := newDeploymentFixture(t)
			var err error
			p.f.now, err = time.Parse(time.RFC3339, tc.at)
			if err != nil {
				t.Fatal(err)
			}
			p.f.override = func(command Command) (CommandResult, bool) {
				text := strings.Join(command.Args, " ")
				if strings.Contains(text, "/opt/aiql/tools/ops/bin/ops.py") && strings.Contains(text, "release verify") {
					return recoveryTestObject(map[string]any{"status": "ok", "data": map[string]any{"state": tc.state}}), true
				}
				return p.run(command)
			}
			result, err := p.d.Switch(context.Background(), recoveryCanonical(p.trialRequest))
			if (err == nil) != tc.allowed {
				t.Fatalf("admission %s: %+v %v", tc.name, result, err)
			}
			for _, call := range p.f.calls {
				joined := strings.Join(call.Args, " ")
				if strings.Contains(joined, "release retire") {
					t.Fatal("failed switch retired a source release")
				}
				if !tc.allowed && call.Name == "systemctl" && len(call.Args) > 0 && call.Args[0] == "enable" && strings.Contains(joined, "qualified-paper-trial") {
					t.Fatal("unadmitted Trial timers enabled")
				}
			}
		})
	}
}

func TestTrialFutureWakeNeverCallsDataBrokerOrDisablesSchedule(t *testing.T) {
	f := newTrialFixture(t)
	f.header.TrialDate = "2026-10-14"
	f.header.NotBefore = f.header.NotBefore.AddDate(0, 0, 1)
	f.header.ExpiresAt = f.header.ExpiresAt.AddDate(0, 0, 1)
	f.contexts()
	for _, action := range []string{"trial-decide-premarket", "trial-run-session", "trial-eod-safety"} {
		value, err := f.c.Execute(context.Background(), []string{action})
		if err != nil {
			t.Fatal(action, err)
		}
		out, ok := value.(Outcome)
		if !ok || out.Status != "skipped" || out.Reason != "trial_not_before" {
			t.Fatal(action, value)
		}
	}
	if len(f.calls) != 0 || !f.timers || f.safetyCalls != 0 || f.sessionCalls != 0 || len(f.models) != 0 {
		t.Fatal("future wake performed work")
	}
}
