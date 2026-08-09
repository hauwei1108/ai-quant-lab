package paperruntime_test

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestCandidateCallerIsTypedFailsClosedBeforeExecutionAndCreatesNoPosition(t *testing.T) {
	t.Parallel()

	decision := approvedCandidateDecision(t)
	ledger := paperbroker.NewLocalLedger()
	caller := paperruntime.NewCandidateCaller()
	evidencePath := filepath.Join(t.TempDir(), "candidate-risk-gate.json")
	result, calls, err := caller.Run(context.Background(), paperruntime.CandidateRequest{
		CycleID:      "candidate-risk-gate",
		At:           candidateAt(),
		LeaseJSON:    candidateLease(t, 1),
		EvidencePath: evidencePath,
		Market:       candidateMarket{},
		Signals:      candidateSignals{direction: 1},
		Decision:     decision,
		Ledger:       ledger,
		Evidence:     runtime.ImmutableEvidencePublisher{},
	})
	if err != nil {
		t.Fatal(err)
	}
	if result.RuntimeMode != "paper_candidate" || result.OperationalEffect != "none" || result.NewRisk || result.RiskAccess || result.BrokerAccess || result.CanaryEligible {
		t.Fatalf("candidate authority = %#v", result)
	}
	if result.Outcome != "risk_rejected" || result.Risk == nil || result.Risk.Allowed || result.Risk.ReasonCode != "operational_qa_required" || len(result.Risk.Evidence) != 1 {
		t.Fatalf("candidate result = %#v", result)
	}
	if evidence := result.Risk.Evidence[0]; evidence.Type != "risk_decision" || evidence.Path != "memory://candidate/risk" || evidence.SHA256 != "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" {
		t.Fatalf("candidate risk evidence=%#v", evidence)
	}
	if calls.Execution != 0 {
		t.Fatalf("candidate execution was called: %#v", calls)
	}
	content, err := os.ReadFile(evidencePath)
	if err != nil {
		t.Fatal(err)
	}
	var document map[string]any
	if err := json.Unmarshal(content, &document); err != nil {
		t.Fatal(err)
	}
	if mode := document["result"].(map[string]any)["runtime_mode"]; mode != "paper_candidate" {
		t.Fatalf("candidate evidence runtime_mode=%#v", mode)
	}
	immutableRisk := document["result"].(map[string]any)["risk"].(map[string]any)
	if len(immutableRisk["evidence"].([]any)) != 1 {
		t.Fatalf("candidate immutable risk evidence=%#v", immutableRisk)
	}
	snapshot, err := ledger.Snapshot(context.Background(), paperbroker.SnapshotRequest{CycleID: "candidate-risk-gate", At: candidateAt()})
	if err != nil || snapshot.Position() != 0 {
		t.Fatalf("candidate created paper position: snapshot=%#v err=%v", snapshot, err)
	}
}

func TestPaperCandidateRuntimePublicCapabilityDoesNotExposePorts(t *testing.T) {
	t.Parallel()

	capability := reflect.TypeOf((*runtime.PaperCandidateRuntime)(nil)).Elem()
	if _, exposed := capability.MethodByName("Ports"); exposed {
		t.Fatal("public PaperCandidateRuntime leaked runtime Ports")
	}
}

func TestCandidateCallerPreservesImmutableRejectedDecision(t *testing.T) {
	t.Parallel()

	ledger := paperbroker.NewLocalLedger()
	evidencePath := filepath.Join(t.TempDir(), "candidate-rejected-decision.json")
	result, calls, err := paperruntime.NewCandidateCaller().Run(context.Background(), paperruntime.CandidateRequest{
		CycleID:      "candidate-rejected-decision",
		At:           candidateAt(),
		LeaseJSON:    candidateLease(t, 1),
		EvidencePath: evidencePath,
		Market:       candidateMarket{},
		Signals:      candidateSignals{direction: 1},
		Decision:     candidateDecision(t, false, "immutable_rejected"),
		Ledger:       ledger,
		Evidence:     runtime.ImmutableEvidencePublisher{},
	})
	if err != nil {
		t.Fatal(err)
	}
	if result.Risk == nil || result.Risk.Allowed || result.Risk.ReasonCode != "immutable_rejected" || len(result.Risk.Evidence) != 1 || calls.Execution != 0 {
		t.Fatalf("rejected decision was not preserved: result=%#v calls=%#v", result, calls)
	}
	content, err := os.ReadFile(evidencePath)
	if err != nil {
		t.Fatal(err)
	}
	var document map[string]any
	if err = json.Unmarshal(content, &document); err != nil {
		t.Fatal(err)
	}
	immutableRisk := document["result"].(map[string]any)["risk"].(map[string]any)
	if len(immutableRisk["evidence"].([]any)) != 1 {
		t.Fatalf("rejected immutable risk evidence=%#v", immutableRisk)
	}
}

type candidateMarket struct{}

func (candidateMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "candidate-frame", Session: "day"}, nil
}

type candidateSignals struct{ direction int }

func (s candidateSignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "candidate", StrategyVersion: "1", Direction: s.direction}}, nil
}

func approvedCandidateDecision(t *testing.T) paperrisk.Decision {
	return candidateDecision(t, true, "approved")
}

func candidateDecision(t *testing.T, approved bool, reason string) paperrisk.Decision {
	t.Helper()
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "memory://candidate/risk", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	if err != nil {
		t.Fatal(err)
	}
	decision, err := paperrisk.Evaluate(context.Background(), paperrisk.Request{Context: "context", Policy: "policy", Snapshot: "snapshot", AutomationGate: "gate", SessionEvidence: "session", DecisionEvidence: evidence, Approved: approved, ReasonCode: reason})
	if err != nil {
		t.Fatal(err)
	}
	return decision
}

func candidateLease(t *testing.T, maxContracts int) []byte {
	t.Helper()
	value := map[string]any{
		"schema_version": 1, "lease_id": "candidate-lease", "lease_version": "1",
		"issued_at": "2026-08-10T00:00:00+08:00", "expires_at": "2026-08-11T00:00:00+08:00", "session": "day",
		"strategy_allocations": []map[string]any{{"strategy_id": "candidate", "strategy_version": "1", "weight_bps": 10000}},
		"risk_budget":          map[string]any{"max_contracts": maxContracts}, "no_trade": false,
		"invalidation_conditions": []map[string]any{{"code": "always", "description": "test"}},
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}

func candidateAt() time.Time {
	return time.Date(2026, 8, 10, 9, 0, 0, 0, time.FixedZone("CST", 8*60*60))
}
