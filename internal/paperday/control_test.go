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

func TestTimersAreRenderedFromPlan(t *testing.T) {
	timers, err := validTestPlan(t).Timers()
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{"aiql-agent-paper-decision-premarket": "Mon..Fri *-*-* 08:15:00 Asia/Taipei", "aiql-agent-paper-session": "Mon..Fri *-*-* 08:35:00 Asia/Taipei", "aiql-agent-paper-decision-intraday": "Mon..Fri *-*-* 11:00:00 Asia/Taipei", "aiql-agent-paper-eod": "Mon..Fri *-*-* 13:46:00 Asia/Taipei"}
	if len(timers) != len(want) {
		t.Fatalf("timers=%v", timers)
	}
	for _, timer := range timers {
		if timer.Calendar != want[timer.Unit] {
			t.Fatalf("timer %s=%s", timer.Unit, timer.Calendar)
		}
	}
}
