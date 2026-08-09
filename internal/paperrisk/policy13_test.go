package paperrisk

import (
	"context"
	"math"
	"testing"
)

func TestEvaluateTMFPolicy13RejectsUnverifiedSnapshot(t *testing.T) {
	decision, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{
		Snapshot: TMFAccountSnapshot{Current: true},
		Order:    validTMFOpenOrder(),
		Evidence: mustEvidence(t),
	})
	if err != nil {
		t.Fatalf("EvaluateTMFPolicy13() error = %v", err)
	}
	if decision.Allowed() || decision.ReasonCode() != ReasonSnapshotUnverified {
		t.Fatalf("decision = allowed:%v reason:%q, want rejected %q", decision.Allowed(), decision.ReasonCode(), ReasonSnapshotUnverified)
	}
}

func TestEvaluateTMFPolicy13BlocksOpenAtDailyNewRiskStopButAllowsClose(t *testing.T) {
	snapshot := validTMFSnapshot()
	snapshot.DailyRealizedPNLTWD = -10_000

	open, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{
		Snapshot: snapshot,
		Order:    validTMFOpenOrder(),
		Evidence: mustEvidence(t),
	})
	if err != nil {
		t.Fatalf("open EvaluateTMFPolicy13() error = %v", err)
	}
	if open.Allowed() || open.ReasonCode() != ReasonDailyNewRiskBlocked {
		t.Fatalf("open = allowed:%v reason:%q, want rejected %q", open.Allowed(), open.ReasonCode(), ReasonDailyNewRiskBlocked)
	}

	closeSnapshot := snapshot
	closeSnapshot.CurrentTotalContracts = 1
	close, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{
		Snapshot: closeSnapshot,
		Order:    TMFOrder{Quantity: 1, PositionEffect: PositionEffectClose},
		Evidence: mustEvidence(t),
	})
	if err != nil {
		t.Fatalf("close EvaluateTMFPolicy13() error = %v", err)
	}
	if !close.Allowed() {
		t.Fatalf("close = allowed:%v reason:%q, want allowed", close.Allowed(), close.ReasonCode())
	}
}

func TestEvaluateTMFPolicy13FailsClosedForActiveStopAndMarginCap(t *testing.T) {
	for name, order := range map[string]TMFOrder{
		"active stop": func() TMFOrder { order := validTMFOpenOrder(); order.ActiveStop = true; return order }(),
		"margin cap":  func() TMFOrder { order := validTMFOpenOrder(); order.EstimatedMarginTWD = 80_001; return order }(),
	} {
		t.Run(name, func(t *testing.T) {
			decision, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: validTMFSnapshot(), Order: order, Evidence: mustEvidence(t)})
			if err != nil {
				t.Fatalf("EvaluateTMFPolicy13() error = %v", err)
			}
			if decision.Allowed() {
				t.Fatalf("decision = allowed, want rejected")
			}
		})
	}
}

func validTMFSnapshot() TMFAccountSnapshot {
	return TMFAccountSnapshot{Verified: true, Current: true, EquityTWD: 200_000, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000}
}

func validTMFOpenOrder() TMFOrder {
	return TMFOrder{Quantity: 1, Side: OrderSideBuy, PositionEffect: PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}
}

func TestEvaluateTMFPolicy13RecomputesPlannedLossGolden(t *testing.T) {
	decision, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: validTMFSnapshot(), Order: validTMFOpenOrder(), Evidence: mustEvidence(t)})
	if err != nil {
		t.Fatalf("EvaluateTMFPolicy13() error = %v", err)
	}
	if !decision.Allowed() {
		t.Fatalf("decision = allowed:%v reason:%q, want 4,000 TWD Golden approved", decision.Allowed(), decision.ReasonCode())
	}
}

func TestEvaluateTMFPolicy13PreservesDrawdownWarningBelowDeRiskBoundary(t *testing.T) {
	snapshot := validTMFSnapshot()
	snapshot.EquityTWD = 180_000
	snapshot.AvailableMarginTWD = 180_000
	decision, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: snapshot, Order: validTMFOpenOrder(), Evidence: mustEvidence(t)})
	if err != nil {
		t.Fatalf("EvaluateTMFPolicy13() error = %v", err)
	}
	if !decision.Allowed() || decision.ReasonCode() != ReasonDrawdownWarning {
		t.Fatalf("decision = allowed:%v reason:%q, want allowed warning", decision.Allowed(), decision.ReasonCode())
	}
}

func TestEvaluateTMFPolicy13ExposesRiskStateAndLetsCloseReduceForcedPause(t *testing.T) {
	snapshot := validTMFSnapshot()
	snapshot.CurrentTotalContracts = 1
	snapshot.DailyRealizedPNLTWD = -15_000
	close, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: snapshot, Order: TMFOrder{Quantity: 1, PositionEffect: PositionEffectClose}, Evidence: mustEvidence(t)})
	if err != nil || !close.Allowed() || close.RiskState() != RiskStateForcedPause {
		t.Fatalf("close = allowed:%v state:%q err:%v", close.Allowed(), close.RiskState(), err)
	}
	openSnapshot := snapshot
	openSnapshot.CurrentTotalContracts = 0
	open, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: openSnapshot, Order: validTMFOpenOrder(), Evidence: mustEvidence(t)})
	if err != nil || open.Allowed() || open.RiskState() != RiskStateForcedPause {
		t.Fatalf("open = allowed:%v state:%q err:%v", open.Allowed(), open.RiskState(), err)
	}
}

func TestEvaluateTMFPolicy13RejectsNonFiniteSnapshot(t *testing.T) {
	snapshot := validTMFSnapshot()
	snapshot.EquityTWD = math.NaN()
	decision, err := EvaluateTMFPolicy13(context.Background(), TMFPolicy13Request{Snapshot: snapshot, Order: validTMFOpenOrder(), Evidence: mustEvidence(t)})
	if err != nil || decision.Allowed() {
		t.Fatalf("decision = allowed:%v err:%v, want fail closed", decision.Allowed(), err)
	}
}

func mustEvidence(t *testing.T) EvidenceIdentity {
	t.Helper()
	evidence, err := NewEvidenceIdentity("risk_decision", "workspace/risk/decision.yaml", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
	if err != nil {
		t.Fatal(err)
	}
	return evidence
}
