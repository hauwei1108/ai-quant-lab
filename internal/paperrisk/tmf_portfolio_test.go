package paperrisk

import (
	"context"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func portfolioRequest() TMFPortfolioRequest {
	base := validTMFPolicyRequest()
	base.Context.StrategyID, base.Context.StrategyVersion, base.Context.StrategyStatus = "day", "1", "provisional_paper"
	base.Proposal = base.Context
	base.Snapshot.EquityTWD, base.Snapshot.AvailableMarginTWD, base.Snapshot.AccountHighWaterTWD = 200000, 168200, 200000
	base.Snapshot.CurrentTotalContracts = 1
	base.Order.ContractID = "TMF202610"
	base.Order.EntryPriceTWD, base.Order.ProtectiveStopTWD = 45000, 44620
	base.Order.CostsTWD, base.Order.PlannedLossTWD, base.MaximumPlannedLossTWD = 160, 3960, 4000
	held := multidaypaper.Position{PositionID: "multi-position", Lane: multidaypaper.MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 6000, OpenedAt: base.EvaluatedAt, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}
	opening := multidaypaper.OpenRequest{PositionID: "day-position", Lane: multidaypaper.DayLane, StrategyID: "day", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 3960, OpenedAt: base.EvaluatedAt, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}
	return TMFPortfolioRequest{Risk: base, Book: multidaypaper.Book{MultiDay: &held}, Account: multidaypaper.AccountSnapshot{SnapshotID: "verified-account", CapturedAt: base.Snapshot.AsOf, VerifiedEquityTWD: 200000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{"TMF202610": 1}}, Opening: opening}
}

func TestPortfolioRiskAddsSecondLotOnlyWithWholeAccountProof(t *testing.T) {
	request := portfolioRequest()
	old, err := EvaluateTMFPolicy13(context.Background(), request.Risk)
	if err != nil || old.Allowed() {
		t.Fatal("legacy single-position policy was widened")
	}
	allowed, err := EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || !allowed.Allowed() {
		t.Fatalf("approved same-direction lanes were rejected: %+v %v", allowed, err)
	}
	request.Risk.Snapshot.CurrentTotalContracts = 0
	denied, err := EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || denied.Allowed() {
		t.Fatal("a filtered snapshot hid the existing account position")
	}
}

func TestPortfolioRiskCannotNetAwayAnotherLaneOrRaiseDayLimit(t *testing.T) {
	request := portfolioRequest()
	request.Opening.Side, request.Risk.Order.Side = multidaypaper.Short, OrderSideSell
	request.Risk.Order.ProtectiveStopTWD = 45380
	denied, _ := EvaluateTMFPortfolio(context.Background(), request)
	if denied.Allowed() {
		t.Fatal("opposite unvalidated lanes were netted")
	}
	request = portfolioRequest()
	request.Opening.PlannedLossTWD, request.Risk.Order.PlannedLossTWD, request.Risk.MaximumPlannedLossTWD = 6000, 6000, 6000
	request.Risk.Order.ProtectiveStopTWD = 44416
	denied, _ = EvaluateTMFPortfolio(context.Background(), request)
	if denied.Allowed() {
		t.Fatal("day lane borrowed the multi-day loss ceiling")
	}
}

func TestPortfolioCloseIsBoundToOneOwnedStrategyAndContract(t *testing.T) {
	request := portfolioRequest()
	request.Risk.Context.StrategyID, request.Risk.Proposal.StrategyID = "multi", "multi"
	request.Risk.Order.PositionEffect, request.Risk.Order.Side = PositionEffectClose, OrderSideSell
	request.CloseLane = multidaypaper.MultiDayLane
	allowed, err := EvaluateTMFPortfolio(context.Background(), request)
	if err != nil || !allowed.Allowed() {
		t.Fatalf("known owned close was rejected: %+v %v", allowed, err)
	}
	request.Risk.Order.ContractID = "TMF202611"
	denied, _ := EvaluateTMFPortfolio(context.Background(), request)
	if denied.Allowed() {
		t.Fatal("close authorization changed the held contract")
	}
}

func TestPortfolioCannotEnableOppositeNettingWithResearchMetadata(t *testing.T) {
	request := portfolioRequest()
	request.Opening.Side, request.Risk.Order.Side = multidaypaper.Short, OrderSideSell
	request.Risk.Order.ProtectiveStopTWD = 45380
	request.Opening.HedgeOfPositionID = request.Book.MultiDay.PositionID
	request.Opening.JointBacktestPassed = true
	request.Opening.JointBacktestEvidenceID = "joint-research"
	denied, _ := EvaluateTMFPortfolio(context.Background(), request)
	if denied.Allowed() {
		t.Fatal("research metadata enabled an unsupported netted execution")
	}
}

func TestPortfolioRejectsOtherProductOrInvalidDeliveryMonth(t *testing.T) {
	for _, contract := range []string{"TXF202610", "TMFR1", "TMF202613", "TMF202600", "TMF000010"} {
		request := portfolioRequest()
		request.Risk.Order.ContractID, request.Opening.ContractID = contract, contract
		denied, _ := EvaluateTMFPortfolio(context.Background(), request)
		if denied.Allowed() {
			t.Fatalf("invalid TMF delivery identity accepted: %s", contract)
		}
	}
}
