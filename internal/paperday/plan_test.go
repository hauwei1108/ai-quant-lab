package paperday

import (
	"os"
	"path/filepath"
	"runtime"
	"testing"
	"time"
)

func TestCanonicalPlanOwnsTheOperatingDay(t *testing.T) {
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("caller unavailable")
	}
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	plan, digest, err := LoadDaily(root)
	if err != nil {
		t.Fatal(err)
	}
	if len(digest) != 64 {
		t.Fatalf("unexpected plan digest %q", digest)
	}
	day := time.Date(2026, 8, 25, 0, 0, 0, 0, Taipei())
	want := map[string]string{
		"premarket":       plan.Phases.PremarketDecision.DueAt.On(day, Taipei()).Format("15:04"),
		"session":         plan.Phases.Session.StartAt.On(day, Taipei()).Format("15:04"),
		"opening":         plan.Phases.Session.OpeningObservationAt.On(day, Taipei()).Format("15:04"),
		"entry":           plan.Phases.Session.EarliestEntryAt.On(day, Taipei()).Format("15:04"),
		"intraday":        plan.Phases.IntradayDecision.DueAt.On(day, Taipei()).Format("15:04"),
		"intraday_apply":  plan.Phases.IntradayDecision.ApplyAt.On(day, Taipei()).Format("15:04"),
		"primary_flatten": plan.Phases.Close.PrimaryFlattenAt.On(day, Taipei()).Format("15:04"),
		"safety":          plan.Phases.Close.IndependentSafetyAt.On(day, Taipei()).Format("15:04"),
	}
	expected := map[string]string{"premarket": "08:15", "session": "08:35", "opening": "08:46", "entry": "08:47", "intraday": "11:00", "intraday_apply": "11:20", "primary_flatten": "13:43", "safety": "13:44"}
	for key, expectedValue := range expected {
		if want[key] != expectedValue {
			t.Fatalf("%s=%s, want %s", key, want[key], expectedValue)
		}
	}
}

func TestDailyPlanKeepsBothFlattenAttemptsBeforeDaySessionClose(t *testing.T) {
	plan := validTestPlan(t)
	day := time.Date(2026, 9, 3, 0, 0, 0, 0, Taipei())
	primary := plan.Phases.Close.PrimaryFlattenAt.On(day, Taipei())
	safety := plan.Phases.Close.IndependentSafetyAt.On(day, Taipei())
	marketClose := time.Date(2026, 9, 3, 13, 45, 0, 0, Taipei())

	if primary.Format("15:04") != "13:43" {
		t.Fatalf("primary flatten starts at %s, want 13:43", primary.Format("15:04"))
	}
	if safety.Format("15:04") != "13:44" {
		t.Fatalf("independent safety starts at %s, want 13:44", safety.Format("15:04"))
	}
	if !primary.Before(safety) || !safety.Before(marketClose) {
		t.Fatalf("flatten attempts must both precede day-session close: primary=%s safety=%s close=%s", primary.Format(time.RFC3339), safety.Format(time.RFC3339), marketClose.Format(time.RFC3339))
	}
}

func TestPlanCannotGrantLiveSwitchingOrMoreRisk(t *testing.T) {
	plan := validTestPlan(t)
	for name, mutate := range map[string]func(*Plan){
		"live":                 func(value *Plan) { value.LiveEffect = "orders" },
		"contracts":            func(value *Plan) { value.Limits.MaximumTotalContracts = 2 },
		"loss":                 func(value *Plan) { value.Limits.MaximumPlannedLossTWD = 4001 },
		"switch":               func(value *Plan) { value.Limits.MaximumSwitchesPerDay = 1 },
		"late_primary_flatten": func(value *Plan) { value.Phases.Close.PrimaryFlattenAt = ClockTime{Hour: 13, Minute: 45} },
		"late_safety_flatten":  func(value *Plan) { value.Phases.Close.IndependentSafetyAt = ClockTime{Hour: 13, Minute: 46} },
		"retired_fixed_plan": func(value *Plan) {
			value.SchemaVersion, value.ID, value.Version = 1, "tmf-agent-paper-day-plan", "2.0.0"
			value.Strategy.SelectionMode, value.Strategy.ID, value.Strategy.Version, value.Strategy.RequiredStage = "fixed", "tmf-foreign-options-agreement-only", "0.1.0", "experimental_paper"
		},
	} {
		t.Run(name, func(t *testing.T) {
			candidate := plan
			mutate(&candidate)
			if candidate.Validate() == nil {
				t.Fatal("unsafe plan accepted")
			}
		})
	}
}

func TestSessionSystemdTimeoutIsDerivedFromThePlan(t *testing.T) {
	plan, _, err := LoadTrial(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	timers, err := plan.Timers()
	if err != nil {
		t.Fatal(err)
	}
	for _, timer := range timers {
		if timer.Action == ActionSession {
			if timer.TimeoutSeconds != 18_840 {
				t.Fatalf("session timeout=%d", timer.TimeoutSeconds)
			}
			return
		}
	}
	t.Fatal("session timer missing")
}

func validTestPlan(t *testing.T) Plan {
	t.Helper()
	_, source, _, _ := runtime.Caller(0)
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	plan, _, err := LoadDaily(root)
	if err != nil {
		t.Fatal(err)
	}
	return plan
}

func TestCanonicalPlanExistsAtTheOnlyRuntimePath(t *testing.T) {
	_, source, _, _ := runtime.Caller(0)
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(DailyPlanPath))); err != nil {
		t.Fatal(err)
	}
	// The fixed daily Paper plan is retired; nothing in the Runtime reads it.
	if _, err := os.Stat(filepath.Join(root, "workspace", "automation", "definitions", "tmf-agent-paper-day-plan-2.0.0.yaml")); !os.IsNotExist(err) {
		t.Fatalf("the retired fixed day plan must not come back: %v", err)
	}
}

func TestTrialPlanIsSeparateAndAlwaysPausesAfterOneDay(t *testing.T) {
	_, source, _, _ := runtime.Caller(0)
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	plan, _, err := LoadTrial(root)
	if err != nil {
		t.Fatal(err)
	}
	if plan.Strategy.SelectionMode != "trial_context" || plan.Limits.MaximumPlannedLossTWD != 6000 || plan.Operation.Duration != "single_trading_day_then_paused" || plan.Operation.SafeDayKeepsFutureSchedules {
		t.Fatalf("invalid trial plan: %+v", plan)
	}
}
