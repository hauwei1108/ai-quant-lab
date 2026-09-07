package paperday

import (
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestObservationAnswersTheWholeSafeDay(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 8, 25, 13, 50, 0, 0, Taipei())
	status := opsruntime.AgentPaperControlStatus{ReleaseID: "release", ReleaseState: "canary", IntegrityValid: true}
	result := agentpaper.DayResult{TradingDate: "2026-08-25", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true}
	host := completeHostSnapshot(t, plan, now)
	observation := plan.Observe(now, status, nil, []agentpaper.DayResult{result}, host)
	if observation.OverallState != "safe_cash" || len(observation.Unknowns) != 0 || !observation.PositionVerified || observation.PositionContracts != 0 || observation.FullCycleCompleted {
		t.Fatalf("observation=%+v", observation)
	}
}

func completeHostSnapshot(t *testing.T, plan Plan, now time.Time) *HostSnapshot {
	t.Helper()
	host := &HostSnapshot{CapturedAt: now, PositionVerified: true, Timers: map[string]bool{}, Services: map[string]ServiceObservation{}}
	timers, err := plan.Timers()
	if err != nil {
		t.Fatal(err)
	}
	for _, timer := range timers {
		host.Timers[timer.Unit+".timer"] = true
		host.Services[timer.Unit+".service"] = ServiceObservation{ActiveState: "inactive", Result: "success", StartedAt: now.Add(-time.Minute), FinishedAt: now.Add(-time.Second)}
	}
	return host
}

func TestObservationRequiresBothFillsAndSuccessfulOuterService(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 9, 7, 14, 0, 0, 0, Taipei())
	host := completeHostSnapshot(t, plan, now)
	result := agentpaper.DayResult{TradingDate: "2026-09-07", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2}
	states := []opsruntime.AgentPaperStateRecord{
		{State: "agent_entry_reconciled", At: now.Add(-time.Hour), Details: map[string]any{"state": "filled", "external_verified": true}},
		{State: "agent_exit_reconciled", At: now.Add(-time.Minute), Details: map[string]any{"state": "filled", "external_verified": true}},
	}
	status := opsruntime.AgentPaperControlStatus{IntegrityValid: true}
	observation := plan.Observe(now, status, states, []agentpaper.DayResult{result}, host)
	if !observation.FullCycleCompleted {
		t.Fatalf("verified round trip not recognized: %+v", observation)
	}
	service := host.Services["aiql-agent-paper-eod.service"]
	service.Result, service.ExitStatus, service.ActiveState = "exit-code", 1, "failed"
	host.Services["aiql-agent-paper-eod.service"] = service
	observation = plan.Observe(now, status, states, []agentpaper.DayResult{result}, host)
	if observation.OverallState != "failed" || observation.FullCycleCompleted {
		t.Fatalf("outer failure hidden: %+v", observation)
	}
	service.StartedAt, service.FinishedAt = now.AddDate(0, 0, -1), now.AddDate(0, 0, -1)
	host.Services["aiql-agent-paper-eod.service"] = service
	observation = plan.Observe(now, status, states, []agentpaper.DayResult{result}, host)
	if observation.OverallState == "failed" || observation.FullCycleCompleted {
		t.Fatalf("yesterday was treated as today's service: %+v", observation)
	}
}

func TestObservationDoesNotTreatSubmittedOrFutureEventsAsFills(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 9, 7, 14, 0, 0, 0, Taipei())
	host := completeHostSnapshot(t, plan, now)
	result := agentpaper.DayResult{TradingDate: "2026-09-07", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2}
	for _, state := range []opsruntime.AgentPaperStateRecord{
		{State: "agent_entry_submitted", At: now.Add(-time.Hour)},
		{State: "agent_entry_reconciled", At: now.Add(-time.Hour), Details: map[string]any{"state": "submitted", "external_verified": true}},
		{State: "agent_entry_reconciled", At: now.Add(time.Hour), Details: map[string]any{"state": "filled", "external_verified": true}},
	} {
		observation := plan.Observe(now, opsruntime.AgentPaperControlStatus{IntegrityValid: true}, []opsruntime.AgentPaperStateRecord{state}, []agentpaper.DayResult{result}, host)
		if observation.FullCycleCompleted {
			t.Fatalf("incomplete fill evidence accepted: %+v", state)
		}
		for _, step := range observation.Steps {
			if step.ID == "earliest_entry" && step.State == StepSucceeded {
				t.Fatalf("entry falsely succeeded: %+v", state)
			}
		}
	}
}

func TestObservationDoesNotGuessMissingHostState(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 8, 25, 9, 0, 0, 0, Taipei())
	observation := plan.Observe(now, opsruntime.AgentPaperControlStatus{IntegrityValid: true}, nil, nil, nil)
	if observation.OverallState != "unknown" || len(observation.Unknowns) == 0 {
		t.Fatalf("observation=%+v", observation)
	}
}

func TestObservationCashDoesNotClaimUnobservedTradingSteps(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 9, 7, 14, 0, 0, 0, Taipei())
	result := agentpaper.DayResult{TradingDate: "2026-09-07", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 0}
	host := &HostSnapshot{CapturedAt: now, PositionVerified: true, Timers: map[string]bool{"premarket": true, "session": true, "intraday": true, "eod": true}}
	observation := plan.Observe(now, opsruntime.AgentPaperControlStatus{IntegrityValid: true}, nil, []agentpaper.DayResult{result}, host)
	for _, step := range observation.Steps {
		if step.ID == "earliest_entry" || step.ID == "primary_flatten" || step.ID == "independent_safety" {
			if step.State == StepSucceeded {
				t.Errorf("cash result claimed unobserved %s succeeded", step.ID)
			}
		}
	}
}

func TestObservationPastFlatResultDoesNotHidePausedOrUnknownHost(t *testing.T) {
	plan := validTestPlan(t)
	now := time.Date(2026, 9, 7, 14, 0, 0, 0, Taipei())
	result := agentpaper.DayResult{TradingDate: "2026-09-07", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true}
	for name, host := range map[string]*HostSnapshot{
		"paused":  {CapturedAt: now, PositionVerified: true, Timers: map[string]bool{"premarket": false, "session": false, "intraday": false, "eod": false}},
		"missing": nil,
		"stale":   {CapturedAt: now.Add(-time.Hour), PositionVerified: true, Timers: map[string]bool{"premarket": true, "session": true, "intraday": true, "eod": true}},
	} {
		t.Run(name, func(t *testing.T) {
			observation := plan.Observe(now, opsruntime.AgentPaperControlStatus{IntegrityValid: true}, nil, []agentpaper.DayResult{result}, host)
			if observation.OverallState == "flat_reconciled" {
				t.Fatalf("old day result hid %s host: %+v", name, observation)
			}
		})
	}
}
