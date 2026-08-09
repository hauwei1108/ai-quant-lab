package runtime

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
)

func TestCandidatePortfolioAcceptsOnlyRuntimeDesiredTarget(t *testing.T) {
	t.Parallel()
	candidate := newRuntimeCandidate(t, paperbroker.NewLocalLedger())
	ports := candidate.runtimePorts()

	target, err := ports.Portfolio.Target(context.Background(), TargetRequest{CycleID: "portfolio", AggregateWeight: 10000, DesiredTarget: 2, MaxContracts: 2})
	if err != nil || target != 2 {
		t.Fatalf("deterministic target=%d err=%v", target, err)
	}
	if _, err := ports.Portfolio.Target(context.Background(), TargetRequest{CycleID: "portfolio", AggregateWeight: 10000, DesiredTarget: 1, MaxContracts: 2}); !errors.Is(err, ErrCandidateTargetInvalid) {
		t.Fatalf("caller override error=%v", err)
	}
	if _, err := ports.Portfolio.Target(context.Background(), TargetRequest{CycleID: "portfolio", AggregateWeight: 10000, DesiredTarget: 3, MaxContracts: 2}); !errors.Is(err, ErrCandidateTargetInvalid) {
		t.Fatalf("expanded target error=%v", err)
	}
}

func TestCandidateLocalExecutionAdapterIsBoundedToLocalLedger(t *testing.T) {
	t.Parallel()
	ledger := paperbroker.NewLocalLedger()
	candidate := newRuntimeCandidate(t, ledger)
	ports := candidate.runtimePorts()
	if ledger.MayConnectFormalBroker() {
		t.Fatal("candidate adapter may not expose a formal broker")
	}
	receipt, err := ports.Execution.Submit(context.Background(), ExecutionRequest{CycleID: "bounded-adapter", Target: 1})
	if err != nil {
		t.Fatal(err)
	}
	if receipt.Target != 1 || receipt.FilledContracts != 1 || candidate.Calls().Execution != 1 {
		t.Fatalf("local execution receipt=%#v calls=%#v", receipt, candidate.Calls())
	}
	reconciled, err := ports.Reconciliation.Reconcile(context.Background(), ReconciliationRequest{CycleID: "bounded-adapter", ExpectedPosition: 1, Receipt: &receipt})
	if err != nil || !reconciled.Reconciled || reconciled.ActualPosition != 1 {
		t.Fatalf("local reconciliation=%#v err=%v", reconciled, err)
	}
}

func newRuntimeCandidate(t *testing.T, ledger *paperbroker.LocalLedger) PaperCandidateRuntime {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://candidate/risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	decision, err := paperrisk.Evaluate(context.Background(), paperrisk.Request{Context: "context", Policy: "policy", Snapshot: "snapshot", AutomationGate: "gate", SessionEvidence: "session", DecisionEvidence: evidence, Approved: true, ReasonCode: "approved"})
	if err != nil {
		t.Fatal(err)
	}
	candidate, err := NewPaperCandidatePorts(PaperCandidatePortsRequest{Market: runtimeCandidateMarket{}, Signals: runtimeCandidateSignals{}, Decision: decision, Ledger: ledger, At: runtimeCandidateAt()})
	if err != nil {
		t.Fatal(err)
	}
	return candidate
}

type runtimeCandidateMarket struct{}

func (runtimeCandidateMarket) Snapshot(context.Context, policylease.Lease) (MarketFrame, error) {
	return MarketFrame{FrameID: "candidate-frame", Session: "day"}, nil
}

type runtimeCandidateSignals struct{}

func (runtimeCandidateSignals) Calculate(context.Context, MarketFrame, []policylease.StrategyAllocation) ([]StrategySignal, error) {
	return []StrategySignal{{StrategyID: "candidate", StrategyVersion: "1", Direction: 1}}, nil
}

func runtimeCandidateAt() time.Time {
	return time.Date(2026, 8, 10, 9, 0, 0, 0, time.FixedZone("CST", 8*60*60))
}
