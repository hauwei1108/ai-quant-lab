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
	plan, digest, err := Load(root)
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
	expected := map[string]string{"premarket": "08:15", "session": "08:35", "opening": "08:46", "entry": "08:47", "intraday": "11:00", "intraday_apply": "11:20", "primary_flatten": "13:45", "safety": "13:46"}
	for key, expectedValue := range expected {
		if want[key] != expectedValue {
			t.Fatalf("%s=%s, want %s", key, want[key], expectedValue)
		}
	}
}

func TestPlanCannotGrantLiveSwitchingOrMoreRisk(t *testing.T) {
	plan := validTestPlan(t)
	for name, mutate := range map[string]func(*Plan){
		"live":      func(value *Plan) { value.LiveEffect = "orders" },
		"contracts": func(value *Plan) { value.Limits.MaximumTotalContracts = 2 },
		"loss":      func(value *Plan) { value.Limits.MaximumPlannedLossTWD = 4001 },
		"switch":    func(value *Plan) { value.Limits.MaximumSwitchesPerDay = 1 },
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
	plan := validTestPlan(t)
	timers, err := plan.Timers()
	if err != nil {
		t.Fatal(err)
	}
	for _, timer := range timers {
		if timer.Action == ActionSession {
			if timer.TimeoutSeconds != 18_960 {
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
	plan, _, err := Load(root)
	if err != nil {
		t.Fatal(err)
	}
	return plan
}

func TestCanonicalPlanExistsAtTheOnlyRuntimePath(t *testing.T) {
	_, source, _, _ := runtime.Caller(0)
	root := filepath.Clean(filepath.Join(filepath.Dir(source), "..", ".."))
	if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(PlanPath))); err != nil {
		t.Fatal(err)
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
