package paperrisk

import (
	"context"
	"math"
	"testing"
	"time"
)

func TestEvaluateTMFPolicy13RejectsUnverifiedSnapshot(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Snapshot.Verified = false
	assertTMFRejected(t, request, ReasonSnapshotUnverified)
}

func TestEvaluateTMFPolicy13RequiresExactContextProposalAndAllowedPaperStrategy(t *testing.T) {
	for name, change := range map[string]func(*TMFPolicy13Request){
		"task mismatch":      func(r *TMFPolicy13Request) { r.Proposal.TaskID = "other" },
		"non-paper mode":     func(r *TMFPolicy13Request) { r.Proposal.Mode = "live"; r.Context.Mode = "live" },
		"wrong product":      func(r *TMFPolicy13Request) { r.Proposal.Product = "TX"; r.Context.Product = "TX" },
		"unallowed strategy": func(r *TMFPolicy13Request) { r.Proposal.StrategyStatus = "draft"; r.Context.StrategyStatus = "draft" },
	} {
		t.Run(name, func(t *testing.T) {
			request := validTMFPolicyRequest()
			change(&request)
			decision, err := EvaluateTMFPolicy13(context.Background(), request)
			if err != nil || decision.Allowed() {
				t.Fatalf("decision=%+v err=%v, want rejected", decision, err)
			}
		})
	}
}

func TestEvaluateTMFPolicy13AllowsStricterLossWithoutTaskNameCoupling(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Context.TaskID = "qualified-single-day-paper-trial-20260831"
	request.Proposal.TaskID = request.Context.TaskID
	request.MaximumPlannedLossTWD = 3800
	request.Order.PlannedLossTWD = 3800
	request.Order.ProtectiveStopTWD = 44_628
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("bounded Trial loss should be allowed decision=%+v err=%v", decision, err)
	}
	request.Context.TaskID = "ordinary-paper-task"
	request.Proposal.TaskID = request.Context.TaskID
	decision, err = EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("a stricter ordinary Paper cap should be allowed decision=%+v err=%v", decision, err)
	}
	request.MaximumPlannedLossTWD = 4001
	assertTMFRejected(t, request, ReasonPlannedLossExceeded)
}

func TestEvaluateTMFPolicy13RejectsStaleFixtureFutureOrActiveStopSnapshot(t *testing.T) {
	for name, change := range map[string]func(*TMFPolicy13Request){
		"fixture":      func(r *TMFPolicy13Request) { r.Snapshot.Fixture = true },
		"wrong source": func(r *TMFPolicy13Request) { r.Snapshot.SourceTool = "risk" },
		"stale":        func(r *TMFPolicy13Request) { r.Snapshot.AsOf = r.EvaluatedAt.Add(-16 * time.Minute) },
		"future":       func(r *TMFPolicy13Request) { r.Snapshot.AsOf = r.EvaluatedAt.Add(time.Minute) },
		"active stop":  func(r *TMFPolicy13Request) { r.Snapshot.ActiveStopConditions = []string{"kill_switch"} },
	} {
		t.Run(name, func(t *testing.T) {
			request := validTMFPolicyRequest()
			change(&request)
			decision, err := EvaluateTMFPolicy13(context.Background(), request)
			if err != nil || decision.Allowed() {
				t.Fatalf("decision=%+v err=%v, want rejected", decision, err)
			}
		})
	}
}

func TestEvaluateTMFPolicy13BlocksOpenAtDailyNewRiskStopButAllowsClose(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Snapshot.DailyRealizedPNLTWD = -10_000
	assertTMFRejected(t, request, ReasonDailyNewRiskBlocked)
	request.Order = TMFOrder{Quantity: 1, PositionEffect: PositionEffectClose}
	request.Snapshot.CurrentTotalContracts = 1
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("close=%+v err=%v, want allowed", decision, err)
	}
}

func TestEvaluateTMFPolicy13AllowsVerifiedCloseAfterEquityDepletion(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Snapshot.EquityTWD = -1_000
	request.Snapshot.AvailableMarginTWD = 0
	assertTMFRejected(t, request, ReasonSnapshotUnverified)
	request.Order = TMFOrder{Quantity: 1, PositionEffect: PositionEffectClose}
	request.Snapshot.CurrentTotalContracts = 1
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("depleted close=%+v err=%v, want allowed", decision, err)
	}
}

func TestEvaluateTMFPolicy13RequiresExactRoundTripCostAndRecomputesGolden(t *testing.T) {
	request := validTMFPolicyRequest()
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("golden=%+v err=%v, want approved", decision, err)
	}
	request.Order.CostsTWD = 0
	assertTMFRejected(t, request, ReasonPlannedLossExceeded)
}

func TestEvaluateTMFPolicy13AllowsOnlyExplicitSixThousandTrialCap(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Context.TaskID = "qualified-single-day-paper-trial-20260831"
	request.Proposal.TaskID = request.Context.TaskID
	request.MaximumPlannedLossTWD = 6000
	request.Order.ProtectiveStopTWD = 44_408
	request.Order.PlannedLossTWD = 6000
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("six-thousand trial=%+v err=%v", decision, err)
	}
	request.MaximumPlannedLossTWD = 5000
	assertTMFRejected(t, request, ReasonPlannedLossExceeded)
}

func TestEvaluateTMFPolicy13AppliesSameAbsoluteLimitsToShioajiSimulation(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Context.Mode = "simulation"
	request.Proposal.Mode = "simulation"
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("simulation decision=%+v err=%v, want approved", decision, err)
	}
	request.Order.Quantity = 2
	assertTMFRejected(t, request, ReasonOrderLimitExceeded)
}

func TestEvaluateTMFPolicy13RequiresMatchingPassedOvernightStress(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Order.Session = TMFTradingSessionNight
	assertTMFRejected(t, request, ReasonInvalidOvernightStress)
	request.Order.OvernightPosition = true
	assertTMFRejected(t, request, ReasonInvalidOvernightStress)
	request.Stress = TMFOvernightStress{TaskID: request.Proposal.TaskID, Product: "TMF", StrategyID: request.Proposal.StrategyID, StrategyVersion: request.Proposal.StrategyVersion, Passed: true, BufferedWorstLossTWD: 15_000}
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() {
		t.Fatalf("stress decision=%+v err=%v, want allowed", decision, err)
	}
}

func TestEvaluateTMFPolicy13PreservesDrawdownWarningBelowDeRiskBoundary(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Snapshot.EquityTWD, request.Snapshot.AvailableMarginTWD = TMFCapitalTWD-20_000, TMFCapitalTWD-20_000
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || !decision.Allowed() || decision.ReasonCode() != ReasonDrawdownWarning {
		t.Fatalf("decision=%+v err=%v", decision, err)
	}
}

func TestEvaluateTMFPolicy13RejectsNonFiniteSnapshot(t *testing.T) {
	request := validTMFPolicyRequest()
	request.Snapshot.EquityTWD = math.NaN()
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || decision.Allowed() {
		t.Fatalf("decision=%+v err=%v, want rejected", decision, err)
	}
}

func validTMFPolicyRequest() TMFPolicy13Request {
	at := time.Date(2026, time.August, 10, 9, 0, 0, 0, time.UTC)
	identity := TMFProposalIdentity{TaskID: "tmf-paper-day", Mode: "paper", Product: "TMF", StrategyID: "price-shock", StrategyVersion: "1.0.0", StrategyStatus: "experimental_paper"}
	return TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: TMFCapitalTWD, AccountHighWaterTWD: TMFCapitalTWD, AvailableMarginTWD: TMFCapitalTWD}, Order: TMFOrder{Session: TMFTradingSessionDay, Quantity: 1, Side: OrderSideBuy, PositionEffect: PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800}, EvaluatedAt: at, Evidence: validEvidence()}
}

func assertTMFRejected(t *testing.T, request TMFPolicy13Request, reason string) {
	t.Helper()
	decision, err := EvaluateTMFPolicy13(context.Background(), request)
	if err != nil || decision.Allowed() || decision.ReasonCode() != reason {
		t.Fatalf("decision=%+v err=%v, want %q", decision, err, reason)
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

func validEvidence() EvidenceIdentity {
	evidence, err := NewEvidenceIdentity("risk_decision", "workspace/risk/decision.yaml", "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
	if err != nil {
		panic(err)
	}
	return evidence
}
