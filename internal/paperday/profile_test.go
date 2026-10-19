package paperday

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func TestDefaultExecutionProfileKeepsFixedPlanAndPrompt(t *testing.T) {
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	profile, err := LoadDefaultExecutionProfile(root)
	if err != nil {
		t.Fatal(err)
	}
	prompt, err := profile.Prompt(agentpaper.PhasePremarket)
	if err != nil {
		t.Fatal(err)
	}
	if profile.Plan().ID != "tmf-agent-paper-day-plan" || len(profile.PlanSHA256()) != 64 || prompt.Name != "agent-paper-premarket-1.3.0.md" || prompt.Version != "1.3.0" {
		t.Fatalf("profile=%+v prompt=%+v", profile, prompt)
	}
}

func TestExecutionProfileConcentratesDayAndNightSessionDates(t *testing.T) {
	day := time.Date(2026, 9, 21, 0, 0, 0, 0, Taipei())
	dayPlan := Plan{}
	dayPlan.Phases.Session.EarliestEntryAt = ClockTime{Hour: 8, Minute: 47}
	dayPlan.Phases.IntradayDecision.ApplyAt = ClockTime{Hour: 11, Minute: 20}
	dayPlan.Phases.Close.PrimaryFlattenAt = ClockTime{Hour: 13, Minute: 43}
	daySchedule, err := (ExecutionProfile{plan: dayPlan, session: "day"}).SessionSchedule(day.Format(time.DateOnly), nil)
	if err != nil || daySchedule.OpenAt.Format(time.RFC3339) != "2026-09-21T08:47:00+08:00" || daySchedule.ReviewAt.Format(time.RFC3339) != "2026-09-21T11:20:00+08:00" || daySchedule.CloseAt.Format(time.RFC3339) != "2026-09-21T13:43:00+08:00" {
		t.Fatalf("day schedule=%+v err=%v", daySchedule, err)
	}

	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	nightPlan := Plan{}
	nightPlan.Phases.Session.EarliestEntryAt = ClockTime{Hour: 15}
	nightPlan.Phases.IntradayDecision.ApplyAt = ClockTime{Hour: 0, Minute: 5}
	nightPlan.Phases.Close.PrimaryFlattenAt = ClockTime{Hour: 4, Minute: 59}
	nightSchedule, err := (ExecutionProfile{plan: nightPlan, session: "night"}).SessionSchedule(day.Format(time.DateOnly), &calendar)
	if err != nil || nightSchedule.OpenAt.Format(time.RFC3339) != "2026-09-18T15:00:00+08:00" || nightSchedule.ReviewAt.Format(time.RFC3339) != "2026-09-19T00:05:00+08:00" || nightSchedule.CloseAt.Format(time.RFC3339) != "2026-09-19T04:59:00+08:00" {
		t.Fatalf("night schedule=%+v err=%v", nightSchedule, err)
	}
}

func TestNightExecutionProfileFailsClosedWithoutAValidWindow(t *testing.T) {
	plan := Plan{}
	plan.Phases.Session.EarliestEntryAt = ClockTime{Hour: 15}
	plan.Phases.IntradayDecision.ApplyAt = ClockTime{Hour: 0, Minute: 5}
	plan.Phases.Close.PrimaryFlattenAt = ClockTime{Hour: 5}
	profile := ExecutionProfile{plan: plan, session: "night"}
	if _, err := profile.SessionSchedule("2026-09-21", nil); err == nil {
		t.Fatal("night schedule without the official calendar was accepted")
	}
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	if _, err = profile.SessionSchedule("2026-09-21", &calendar); err == nil {
		t.Fatal("a close at the exclusive 05:00 session boundary was accepted")
	}
	if _, err = profile.SessionSchedule("2026-09-20", &calendar); err == nil {
		t.Fatal("a non-trading exchange date was accepted")
	}
}

func TestTrialPromptIsConcentratedInTheExecutionProfile(t *testing.T) {
	profile := ExecutionProfile{promptRoot: "agent-paper-trial"}
	prompt, err := profile.Prompt(agentpaper.PhaseIntraday)
	if err != nil {
		t.Fatal(err)
	}
	if prompt.Name != "agent-paper-trial-intraday-1.1.0.md" || prompt.Version != "1.1.0" {
		t.Fatalf("prompt=%+v", prompt)
	}
	for _, phase := range []agentpaper.Phase{agentpaper.PhasePremarket, agentpaper.PhaseIntraday} {
		spec, specErr := profile.Prompt(phase)
		if specErr != nil {
			t.Fatal(specErr)
		}
		path := filepath.Join("..", "..", "workspace", "automation", "prompts", spec.Name)
		if info, statErr := os.Stat(path); statErr != nil || !info.Mode().IsRegular() {
			t.Fatalf("trial prompt %s is not a regular file: %v", spec.Name, statErr)
		}
	}
}
