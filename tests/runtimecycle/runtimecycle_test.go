package runtimecycletest

import (
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimecycle"
)

func TestNewAcceptsEveryRequiredSession(t *testing.T) {
	for _, session := range []string{"day", "night", "cross_midnight"} {
		cycle, err := runtimecycle.New("cycle-1", session)
		if err != nil {
			t.Fatalf("New(%q) error = %v", session, err)
		}
		if got := cycle.Snapshot().State; got != runtimecycle.StatePending {
			t.Fatalf("New(%q) state = %q, want %q", session, got, runtimecycle.StatePending)
		}
	}
}

func TestApprovedExecutionPath(t *testing.T) {
	cycle := newCycle(t, "day")
	for _, event := range []runtimecycle.Event{
		{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_ready"},
		{Type: runtimecycle.EventTargetPlanned, ReasonCode: "target_ready"},
		{Type: runtimecycle.EventRiskApproved, ReasonCode: "risk_pass"},
		{Type: runtimecycle.EventExecutionSubmitted, ReasonCode: "order_submitted"},
		{Type: runtimecycle.EventReconciled, ReasonCode: "fill_reconciled"},
		{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	} {
		if err := cycle.Apply(event); err != nil {
			t.Fatalf("Apply(%q) error = %v", event.Type, err)
		}
	}

	snapshot := cycle.Snapshot()
	if snapshot.State != runtimecycle.StateCompleted {
		t.Fatalf("state = %q, want %q", snapshot.State, runtimecycle.StateCompleted)
	}
	if len(snapshot.Events) != 7 {
		t.Fatalf("event count = %d, want 7", len(snapshot.Events))
	}
	for index, event := range snapshot.Events {
		if event.Sequence != uint64(index+1) {
			t.Fatalf("event %d sequence = %d, want %d", index, event.Sequence, index+1)
		}
	}
}

func TestNoTradePath(t *testing.T) {
	cycle := newCycle(t, "night")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventNoTrade, ReasonCode: "cash_fallback"},
		runtimecycle.Event{Type: runtimecycle.EventReconciled, ReasonCode: "zero_exposure_reconciled"},
		runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	)
	assertCompletedWithoutExecution(t, cycle)
}

func TestSignalConflictCashNoTradeCompletesWithoutExecution(t *testing.T) {
	cycle := newCycle(t, "day")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_conflict_cash"},
		runtimecycle.Event{Type: runtimecycle.EventNoTrade, ReasonCode: "signal_conflict_cash"},
		runtimecycle.Event{Type: runtimecycle.EventReconciled, ReasonCode: "zero_exposure_reconciled"},
		runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	)
	assertCompletedWithoutExecution(t, cycle)
}

func TestZeroTargetCashNoTradeCompletesWithoutExecution(t *testing.T) {
	cycle := newCycle(t, "cross_midnight")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_ready"},
		runtimecycle.Event{Type: runtimecycle.EventTargetPlanned, ReasonCode: "zero_target_cash"},
		runtimecycle.Event{Type: runtimecycle.EventNoTrade, ReasonCode: "zero_target_cash"},
		runtimecycle.Event{Type: runtimecycle.EventReconciled, ReasonCode: "zero_exposure_reconciled"},
		runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	)
	assertCompletedWithoutExecution(t, cycle)
}

func TestRiskRejectedPathCannotExecute(t *testing.T) {
	cycle := newCycle(t, "cross_midnight")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_ready"},
		runtimecycle.Event{Type: runtimecycle.EventTargetPlanned, ReasonCode: "target_ready"},
		runtimecycle.Event{Type: runtimecycle.EventRiskRejected, ReasonCode: "risk_limit"},
	)
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventExecutionSubmitted, ReasonCode: "order_submitted"}); err == nil {
		t.Fatal("execution after risk rejection unexpectedly succeeded")
	}
	if got := cycle.Snapshot().State; got != runtimecycle.StateRiskRejected {
		t.Fatalf("state = %q, want %q", got, runtimecycle.StateRiskRejected)
	}
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"}); err == nil {
		t.Fatal("direct completion after risk rejection unexpectedly succeeded")
	}
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventReconciled, ReasonCode: "zero_exposure_reconciled"},
		runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	)
	assertCompletedWithoutExecution(t, cycle)
}

func TestIllegalTransitionsAndInvalidInputsFailClosed(t *testing.T) {
	for _, cycleID := range []string{"", " ", "\t\n"} {
		if _, err := runtimecycle.New(cycleID, "day"); err == nil {
			t.Fatalf("cycle id %q unexpectedly accepted", cycleID)
		}
	}
	if _, err := runtimecycle.New("cycle-1", "weekly"); err == nil {
		t.Fatal("unknown session unexpectedly accepted")
	}
	cycle := newCycle(t, "day")
	for _, event := range []runtimecycle.Event{
		{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_ready"},
		{Type: runtimecycle.EventLeaseValidated},
		{Type: runtimecycle.EventType("unknown"), ReasonCode: "unknown"},
	} {
		if err := cycle.Apply(event); err == nil {
			t.Fatalf("invalid event %q unexpectedly accepted", event.Type)
		}
	}
}

func TestTerminalIdempotencyAndConflict(t *testing.T) {
	cycle := newCycle(t, "day")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventNoTrade, ReasonCode: "cash_fallback"},
		runtimecycle.Event{Type: runtimecycle.EventReconciled, ReasonCode: "zero_exposure_reconciled"},
		runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"},
	)
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"}); err != nil {
		t.Fatalf("exact terminal replay error = %v", err)
	}
	if got := len(cycle.Snapshot().Events); got != 4 {
		t.Fatalf("event count after replay = %d, want 4", got)
	}
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "different"}); err == nil {
		t.Fatal("conflicting terminal replay unexpectedly accepted")
	}
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventFailed, ReasonCode: "late_failure"}); err == nil {
		t.Fatal("non-matching terminal event unexpectedly accepted")
	}
}

func TestDirectCompletedFromNoTradeAndRiskRejectedIsRejected(t *testing.T) {
	noTrade := newCycle(t, "day")
	applyEvents(t, noTrade,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventNoTrade, ReasonCode: "cash_fallback"},
	)
	if err := noTrade.Apply(runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"}); err == nil {
		t.Fatal("direct completion from no-trade unexpectedly succeeded")
	}

	riskRejected := newCycle(t, "night")
	applyEvents(t, riskRejected,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventSignalComputed, ReasonCode: "signal_ready"},
		runtimecycle.Event{Type: runtimecycle.EventTargetPlanned, ReasonCode: "target_ready"},
		runtimecycle.Event{Type: runtimecycle.EventRiskRejected, ReasonCode: "risk_limit"},
	)
	if err := riskRejected.Apply(runtimecycle.Event{Type: runtimecycle.EventCompleted, ReasonCode: "cycle_complete"}); err == nil {
		t.Fatal("direct completion from risk rejection unexpectedly succeeded")
	}
}

func TestMissingReasonCodeAndRiskBypassFailClosed(t *testing.T) {
	cycle := newCycle(t, "day")
	for _, reasonCode := range []string{"", " ", "\t\n"} {
		if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: reasonCode}); err == nil {
			t.Fatalf("reason code %q unexpectedly accepted", reasonCode)
		}
	}
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventExecutionSubmitted, ReasonCode: "order_submitted"}); err == nil {
		t.Fatal("execution before lease/risk unexpectedly accepted")
	}
}

func TestSnapshotIsDefensiveCopy(t *testing.T) {
	cycle := newCycle(t, "day")
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"}); err != nil {
		t.Fatal(err)
	}
	snapshot := cycle.Snapshot()
	snapshot.Events[0].ReasonCode = "tampered"
	snapshot.Events = append(snapshot.Events, runtimecycle.RecordedEvent{Type: runtimecycle.EventFailed, ReasonCode: "tampered"})

	actual := cycle.Snapshot()
	if len(actual.Events) != 1 || actual.Events[0].ReasonCode != "lease_valid" {
		t.Fatalf("snapshot was not defensive: %#v", actual)
	}
}

func TestFailedIsTerminalFromNonTerminalState(t *testing.T) {
	cycle := newCycle(t, "cross_midnight")
	applyEvents(t, cycle,
		runtimecycle.Event{Type: runtimecycle.EventLeaseValidated, ReasonCode: "lease_valid"},
		runtimecycle.Event{Type: runtimecycle.EventFailed, ReasonCode: "dependency_unknown"},
	)
	if got := cycle.Snapshot().State; got != runtimecycle.StateFailed {
		t.Fatalf("state = %q, want %q", got, runtimecycle.StateFailed)
	}
}

func newCycle(t *testing.T, session string) *runtimecycle.Cycle {
	t.Helper()
	cycle, err := runtimecycle.New("cycle-1", session)
	if err != nil {
		t.Fatal(err)
	}
	return cycle
}

func applyEvents(t *testing.T, cycle *runtimecycle.Cycle, events ...runtimecycle.Event) {
	t.Helper()
	for _, event := range events {
		if err := cycle.Apply(event); err != nil {
			t.Fatalf("Apply(%q) error = %v", event.Type, err)
		}
	}
}

func assertCompletedWithoutExecution(t *testing.T, cycle *runtimecycle.Cycle) {
	t.Helper()
	snapshot := cycle.Snapshot()
	if snapshot.State != runtimecycle.StateCompleted {
		t.Fatalf("state = %q, want %q", snapshot.State, runtimecycle.StateCompleted)
	}
	reconciled := false
	for _, event := range snapshot.Events {
		if event.Type == runtimecycle.EventExecutionSubmitted {
			t.Fatal("no-trade path recorded execution submission")
		}
		if event.Type == runtimecycle.EventReconciled {
			reconciled = true
		}
	}
	if !reconciled {
		t.Fatal("completed no-trade or risk-rejected path omitted reconciliation")
	}
	if err := cycle.Apply(runtimecycle.Event{Type: runtimecycle.EventExecutionSubmitted, ReasonCode: "late_order"}); err == nil {
		t.Fatal("execution after completed no-trade path unexpectedly succeeded")
	}
}
