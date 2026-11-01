package multidaypaper

import (
	"testing"
	"time"
)

func monitoringBook() Book {
	return Book{MultiDay: []Position{{
		PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609",
		Side: Long, Contracts: 1, PlannedLossTWD: 4_000, OpenedAt: testNow, MaximumHoldingDays: 20,
		EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70,
	}}}
}

func pollInput(now time.Time) PollInput {
	return PollInput{
		Now: now, Session: DaySession, SessionOpen: true, Reconciled: true,
		BrokerSnapshotID: "broker-snapshot", BrokerCapturedAt: now, LossSnapshotID: "loss-snapshot",
		BrokerNetByContract:      map[string]int{"TMF202609": 1},
		LossByPositionTWD:        map[string]int64{"multi-position": 1_000},
		ProtectiveStopByPosition: map[string]bool{},
	}
}

func TestOpenSessionPollRunsAtSixtySecondIntervalsWithoutAI(t *testing.T) {
	book := monitoringBook()
	last := testNow
	notDue := EvaluateRiskPoll(book, last, pollInput(last.Add(59*time.Second)))
	if notDue.Due || notDue.Action != "not_due" || notDue.ContinuousAIDecision {
		t.Fatalf("not due = %+v", notDue)
	}
	due := EvaluateRiskPoll(book, last, pollInput(last.Add(60*time.Second)))
	if !due.Due || due.Action != "hold" || due.ContinuousAIDecision {
		t.Fatalf("due = %+v", due)
	}
}

func TestPollRequiresExitAtFrozenLossOrProtectiveStop(t *testing.T) {
	book := monitoringBook()
	input := pollInput(testNow)
	input.LossByPositionTWD["multi-position"] = 4_000
	decision := EvaluateRiskPoll(book, time.Time{}, input)
	if decision.Action != "exit_required" || len(decision.ExitPositions) != 1 || decision.ExitPositions[0] != "multi-position" {
		t.Fatalf("loss exit = %+v", decision)
	}
	input.LossByPositionTWD["multi-position"] = 0
	input.ProtectiveStopByPosition["multi-position"] = true
	decision = EvaluateRiskPoll(book, time.Time{}, input)
	if decision.Action != "exit_required" {
		t.Fatalf("stop exit = %+v", decision)
	}
}

func TestUnknownLossOrBrokerMismatchRequiresReconciliationAndNoBlindExit(t *testing.T) {
	book := monitoringBook()
	input := pollInput(testNow)
	delete(input.LossByPositionTWD, "multi-position")
	decision := EvaluateRiskPoll(book, time.Time{}, input)
	if decision.Action != "reconcile_required" || len(decision.ExitPositions) != 0 || !decision.BlockNewRisk {
		t.Fatalf("unknown loss = %+v", decision)
	}
	input = pollInput(testNow)
	input.BrokerNetByContract = nil
	decision = EvaluateRiskPoll(book, time.Time{}, input)
	if decision.Action != "reconcile_required" || len(decision.ExitPositions) != 0 {
		t.Fatalf("position mismatch = %+v", decision)
	}
}

func TestStaleMonitoringSnapshotFailsClosed(t *testing.T) {
	input := pollInput(testNow)
	input.BrokerCapturedAt = testNow.Add(-61 * time.Second)
	decision := EvaluateRiskPoll(monitoringBook(), time.Time{}, input)
	if decision.Action != "reconcile_required" || !decision.BlockNewRisk {
		t.Fatalf("stale monitoring snapshot = %+v", decision)
	}
}

func TestClosedSessionDisclosesGapRiskWithoutPretendingToPoll(t *testing.T) {
	input := pollInput(testNow)
	input.SessionOpen = false
	decision := EvaluateRiskPoll(monitoringBook(), testNow, input)
	if decision.Due || decision.Action != "closed_session_no_poll" || !decision.ClosedSessionGapRisk {
		t.Fatalf("closed session = %+v", decision)
	}
}
