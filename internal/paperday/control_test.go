package paperday

import (
	"errors"
	"testing"
	"time"
)

func TestResolveRejectsLateDecisionAndKeepsSafetyIndependent(t *testing.T) {
	plan := validTestPlan(t)
	late := time.Date(2026, 8, 25, 8, 36, 0, 0, Taipei())
	decision, err := plan.Resolve(ActionPremarketDecision, late)
	if !errors.Is(err, ErrNotDue) || decision.MissingEffect != "cash" {
		t.Fatalf("late decision=%+v err=%v", decision, err)
	}
	safety, err := plan.Resolve(ActionEODSafety, time.Date(2026, 8, 25, 13, 46, 0, 0, Taipei()))
	if err != nil || !safety.Independent || safety.RiskPosture != RiskPostureSafetyFlatten {
		t.Fatalf("safety=%+v err=%v", safety, err)
	}
}

func TestResolveUsesTheNormalRecurringWindowOnEveryTradingDate(t *testing.T) {
	plan := validTestPlan(t)
	for _, day := range []time.Time{
		time.Date(2026, 9, 4, 8, 15, 0, 0, Taipei()),
		time.Date(2026, 9, 8, 8, 15, 0, 0, Taipei()),
	} {
		directive, err := plan.Resolve(ActionPremarketDecision, day)
		if err != nil || directive.DueAt.Format("15:04") != "08:15" || directive.DeadlineAt.Format("15:04") != "08:35" {
			t.Fatalf("normal directive=%+v err=%v", directive, err)
		}
	}
	if _, err := plan.Resolve(ActionPremarketDecision, time.Date(2026, 9, 8, 8, 50, 0, 0, Taipei())); !errors.Is(err, ErrNotDue) {
		t.Fatalf("normal day accepted delayed decision: %v", err)
	}
}

func TestTimersAreRenderedFromPlan(t *testing.T) {
	daily, _, err := LoadDaily(repositoryRoot(t))
	if err != nil {
		t.Fatal(err)
	}
	for _, plan := range []Plan{validTestPlan(t), daily} {
		timers, err := plan.PortfolioTimers()
		if err != nil || len(timers) != 1 || timers[0].Unit != "aiql-portfolio-paper-tick" || timers[0].Persistent || timers[0].TimeoutSeconds != 600 {
			t.Fatalf("Portfolio timers=%+v err=%v", timers, err)
		}
	}
}
