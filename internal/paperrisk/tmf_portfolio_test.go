package paperrisk

import (
	"context"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func portfolioRequest() TMFPortfolioRequest {
	base := validTMFPolicyRequest()
	base.Context.StrategyID, base.Context.StrategyVersion, base.Context.StrategyStatus = "day", "1", "provisional_paper"
	base.Proposal = base.Context
	base.Snapshot.EquityTWD, base.Snapshot.AvailableMarginTWD, base.Snapshot.AccountHighWaterTWD = 320000, 288200, 320000
	base.Snapshot.CurrentTotalContracts = 1
	base.Order.ContractID = "TMF202610"
	base.Order.EntryPriceTWD, base.Order.ProtectiveStopTWD = 45000, 44620
	base.Order.CostsTWD, base.Order.PlannedLossTWD, base.MaximumPlannedLossTWD = 160, 3960, 4000
	held := multidaypaper.Position{PositionID: "multi-position", Lane: multidaypaper.MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 6000, OpenedAt: base.EvaluatedAt, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}
	opening := multidaypaper.OpenRequest{PositionID: "day-position", Lane: multidaypaper.DayLane, StrategyID: "day", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 3960, OpenedAt: base.EvaluatedAt, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}
	return TMFPortfolioRequest{Risk: base, Book: multidaypaper.Book{MultiDay: []multidaypaper.Position{held}}, Account: multidaypaper.AccountSnapshot{SnapshotID: "verified-account", CapturedAt: base.Snapshot.AsOf, VerifiedEquityTWD: 320000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{"TMF202610": 1}}, Opening: opening}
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
	request.ClosePositionID = "multi-position"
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
	request.Opening.HedgeOfPositionID = request.Book.MultiDay[0].PositionID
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

func fourLotRequest(id string, side multidaypaper.Side, book multidaypaper.Book) TMFPortfolioRequest {
	request := portfolioRequest()
	limits := multidaypaper.PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 16_000}
	request.Limits, request.Opening.Limits = limits, limits
	request.Risk.Context.StrategyID, request.Risk.Proposal.StrategyID = TMFStrategyID(id), TMFStrategyID(id)
	request.Opening.StrategyID, request.Opening.PositionID, request.Opening.Side = id, "pos-"+id, side
	if side == multidaypaper.Short {
		request.Risk.Order.Side, request.Risk.Order.ProtectiveStopTWD = OrderSideSell, 45380
	}
	request.Book = book
	net := book.NetByContract()
	request.Account.NetByContract = net
	total := 0
	for _, count := range net {
		if count < 0 {
			count = -count
		}
		total += count
	}
	request.Risk.Snapshot.CurrentTotalContracts = total
	return request
}

func dayLot(id string, side multidaypaper.Side, at time.Time) multidaypaper.Position {
	return multidaypaper.Position{PositionID: "pos-" + id, Lane: multidaypaper.DayLane, StrategyID: id, StrategyVersion: "1", ContractID: "TMF202610", Side: side, Contracts: 1, PlannedLossTWD: 3960, OpenedAt: at, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}
}

func TestPortfolioRiskAllowsUpToTheContextLimitOneContractPerOrder(t *testing.T) {
	at := portfolioRequest().Risk.EvaluatedAt
	book := multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at), dayLot("b", multidaypaper.Long, at), dayLot("c", multidaypaper.Long, at)}}
	request := fourLotRequest("d", multidaypaper.Long, book)
	if allowed, err := EvaluateTMFPortfolio(context.Background(), request); err != nil || !allowed.Allowed() {
		t.Fatalf("fourth lot within the Context limit was rejected: %+v %v", allowed, err)
	}
	request.Risk.Order.Quantity, request.Opening.Contracts = 2, 2
	if denied, _ := EvaluateTMFPortfolio(context.Background(), request); denied.Allowed() {
		t.Fatal("a two-contract order was authorized")
	}
	full := multidaypaper.Book{Day: append(append([]multidaypaper.Position(nil), book.Day...), dayLot("d", multidaypaper.Long, at))}
	if denied, _ := EvaluateTMFPortfolio(context.Background(), fourLotRequest("e", multidaypaper.Long, full)); denied.Allowed() {
		t.Fatal("a fifth day lot exceeded the Context limit")
	}
	unstated := fourLotRequest("d", multidaypaper.Long, multidaypaper.Book{Day: book.Day[:1]})
	unstated.Limits, unstated.Opening.Limits = multidaypaper.PortfolioLimits{}, multidaypaper.PortfolioLimits{}
	if denied, _ := EvaluateTMFPortfolio(context.Background(), unstated); denied.Allowed() {
		t.Fatal("a request without Context limits widened the single day lot")
	}
	mismatched := fourLotRequest("d", multidaypaper.Long, book)
	mismatched.Opening.Limits = multidaypaper.PortfolioLimits{}
	if denied, _ := EvaluateTMFPortfolio(context.Background(), mismatched); denied.Allowed() {
		t.Fatal("the lot's limits differ from the Context limits")
	}
}

func TestPortfolioOpenOrderCannotNetAgainstTheAccountAndCloseOnlyRetiresNetSideLots(t *testing.T) {
	at := portfolioRequest().Risk.EvaluatedAt
	long := multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at)}}
	if denied, _ := EvaluateTMFPortfolio(context.Background(), fourLotRequest("b", multidaypaper.Short, long)); denied.Allowed() {
		t.Fatal("an opening order netted another strategy's lot")
	}
	pair := multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at), dayLot("b", multidaypaper.Short, at)}}
	opening := fourLotRequest("c", multidaypaper.Short, pair)
	if allowed, err := EvaluateTMFPortfolio(context.Background(), opening); err != nil || !allowed.Allowed() {
		t.Fatalf("a real lot beside an offset pair was rejected: %+v %v", allowed, err)
	}
	closing := fourLotRequest("b", multidaypaper.Short, pair)
	closing.Risk.Order.PositionEffect, closing.Risk.Order.Side, closing.ClosePositionID = PositionEffectClose, OrderSideBuy, "pos-b"
	if denied, _ := EvaluateTMFPortfolio(context.Background(), closing); denied.Allowed() {
		t.Fatal("a Close order retired an offset lot and opened account exposure")
	}
	netShort := multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at), dayLot("b", multidaypaper.Short, at), dayLot("c", multidaypaper.Short, at)}}
	closing = fourLotRequest("c", multidaypaper.Short, netShort)
	closing.Risk.Order.PositionEffect, closing.Risk.Order.Side, closing.ClosePositionID = PositionEffectClose, OrderSideBuy, "pos-c"
	if allowed, err := EvaluateTMFPortfolio(context.Background(), closing); err != nil || !allowed.Allowed() {
		t.Fatalf("a net-side close was rejected: %+v %v", allowed, err)
	}
}

func TestVirtualOpenPassesPolicyAndCountsEveryLotsPlannedLoss(t *testing.T) {
	long, short := fourLotRequest("a", multidaypaper.Long, multidaypaper.Book{}), fourLotRequest("b", multidaypaper.Short, multidaypaper.Book{})
	if allowed, err := EvaluateTMFVirtualOpen(context.Background(), []TMFPortfolioRequest{long, short}); err != nil || !allowed.Allowed() {
		t.Fatalf("offsetting pair was rejected: %+v %v", allowed, err)
	}
	if denied, _ := EvaluateTMFVirtualOpen(context.Background(), []TMFPortfolioRequest{long, fourLotRequest("c", multidaypaper.Long, multidaypaper.Book{})}); denied.Allowed() {
		t.Fatal("a same-side batch opened without a Broker order")
	}
	if denied, _ := EvaluateTMFVirtualOpen(context.Background(), []TMFPortfolioRequest{long}); denied.Allowed() {
		t.Fatal("a single virtual lot was authorized")
	}
	poorLong, poorShort := long, short
	for _, request := range []*TMFPortfolioRequest{&poorLong, &poorShort} {
		request.Risk.Snapshot.EquityTWD, request.Account.VerifiedEquityTWD = 120000, 120000
		request.Risk.Snapshot.AvailableMarginTWD = 120000
	}
	if denied, _ := EvaluateTMFVirtualOpen(context.Background(), []TMFPortfolioRequest{poorLong, poorShort}); denied.Allowed() {
		t.Fatal("virtual lots bypassed the equity planned-loss limit")
	}
	blocked, blockedShort := long, short
	for _, request := range []*TMFPortfolioRequest{&blocked, &blockedShort} {
		request.Risk.Snapshot.DailyRealizedPNLTWD = -10_000
	}
	if denied, _ := EvaluateTMFVirtualOpen(context.Background(), []TMFPortfolioRequest{blocked, blockedShort}); denied.Allowed() || denied.ReasonCode() != ReasonDailyNewRiskBlocked {
		t.Fatalf("virtual lots bypassed the daily new-risk stop: %+v", denied)
	}
}

// Owner decision 2026-10-29: a stopped offset lot may leave by its own order
// while its partner keeps holding. That order adds one account contract, so
// Risk allows it only as an explicit day-lot offset exit that the account
// could take as new exposure.
func TestOffsetExitIsExplicitDayOnlyAndCheckedLikeNewExposure(t *testing.T) {
	at := portfolioRequest().Risk.EvaluatedAt
	pair := multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at), dayLot("b", multidaypaper.Short, at)}}
	exit := func(book multidaypaper.Book) TMFPortfolioRequest {
		request := fourLotRequest("b", multidaypaper.Short, book)
		request.Risk.Order.PositionEffect, request.Risk.Order.Side, request.ClosePositionID, request.OffsetExit = PositionEffectClose, OrderSideBuy, "pos-b", true
		return request
	}
	if allowed, err := EvaluateTMFPortfolio(context.Background(), exit(pair)); err != nil || !allowed.Allowed() {
		t.Fatalf("explicit offset exit was rejected: %+v %v", allowed, err)
	}
	for name, mutate := range map[string]func(*TMFPortfolioRequest){
		"not_explicit":       func(r *TMFPortfolioRequest) { r.OffsetExit = false },
		"wrong_side":         func(r *TMFPortfolioRequest) { r.Risk.Order.Side = OrderSideSell },
		"two_contracts":      func(r *TMFPortfolioRequest) { r.Risk.Order.Quantity = 2 },
		"new_risk_blocked":   func(r *TMFPortfolioRequest) { r.Risk.Snapshot.DailyRealizedPNLTWD = -10_000 },
		"forced_pause":       func(r *TMFPortfolioRequest) { r.Risk.Snapshot.DailyRealizedPNLTWD = -15_000 },
		"account_limit":      func(r *TMFPortfolioRequest) { r.Risk.Snapshot.CurrentTotalContracts = 5 },
		"margin":             func(r *TMFPortfolioRequest) { r.Risk.Snapshot.AvailableMarginTWD = r.Risk.Snapshot.EquityTWD * 0.55 },
		"night_session":      func(r *TMFPortfolioRequest) { r.Risk.Order.Session = TMFTradingSessionNight },
		"other_strategy_lot": func(r *TMFPortfolioRequest) { r.ClosePositionID = "pos-a" },
	} {
		request := exit(pair)
		mutate(&request)
		if denied, _ := EvaluateTMFPortfolio(context.Background(), request); denied.Allowed() {
			t.Errorf("%s: offset exit was authorized", name)
		}
	}
	multi := dayLot("b", multidaypaper.Short, at)
	multi.Lane, multi.MaximumHoldingDays = multidaypaper.MultiDayLane, 5
	if denied, _ := EvaluateTMFPortfolio(context.Background(), exit(multidaypaper.Book{Day: []multidaypaper.Position{dayLot("a", multidaypaper.Long, at)}, MultiDay: []multidaypaper.Position{multi}})); denied.Allowed() {
		t.Fatal("a multi-day lot left by an account-increasing order")
	}
	opening := fourLotRequest("c", multidaypaper.Long, pair)
	opening.OffsetExit = true
	if denied, _ := EvaluateTMFPortfolio(context.Background(), opening); denied.Allowed() {
		t.Fatal("an opening order carried the offset exit flag")
	}
}

// multiDayEntryRequest is a lone multi-day lot entering an empty account: the
// E1 turn-of-month shape (380-point stop, 3,960 planned, buffered worst
// overnight loss declared from the frozen backtest).
func multiDayEntryRequest(overnightStress float64) TMFPortfolioRequest {
	request := portfolioRequest()
	request.Book = multidaypaper.Book{}
	request.Account.NetByContract = map[string]int{}
	request.Risk.Snapshot.CurrentTotalContracts = 0
	request.Risk.Context.StrategyID, request.Risk.Context.StrategyVersion = "turn-of-month", "0.1.0"
	request.Risk.Proposal = request.Risk.Context
	request.Risk.Order.OvernightPosition = true
	request.Risk.Stress = TMFOvernightStress{TaskID: request.Risk.Proposal.TaskID, Product: "TMF", StrategyID: request.Risk.Proposal.StrategyID, StrategyVersion: request.Risk.Proposal.StrategyVersion, Passed: true, BufferedWorstLossTWD: overnightStress}
	request.Opening = multidaypaper.OpenRequest{PositionID: "multi-position", Lane: multidaypaper.MultiDayLane, StrategyID: "turn-of-month", StrategyVersion: "0.1.0", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 3960, OpenedAt: request.Risk.EvaluatedAt, MaximumHoldingDays: 4, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.6, WeekendHoldingDeclared: true, WeekendStressPassed: true, WeekendStressLossTWD: 17130, WeekendStressEvidenceID: "development-evidence-e1", Limits: request.Limits}
	return request
}

func TestMultiDayOvernightStressIsBoundByTheAggregateCapNotTheDailyForcedPause(t *testing.T) {
	// Owner Decision 2026-10-31: a multi-day lot may declare a buffered worst
	// overnight loss above the 15,000 daily forced pause, up to the 20,000
	// aggregate cap. Day and night lane lots keep the forced-pause bound.
	allowed, err := EvaluateTMFPortfolio(context.Background(), multiDayEntryRequest(17_130))
	if err != nil || !allowed.Allowed() {
		t.Fatalf("multi-day lot with 17,130 overnight stress rejected: %+v %v", allowed, err)
	}
	denied, err := EvaluateTMFPortfolio(context.Background(), multiDayEntryRequest(TMFMultiDayOvernightStressCapTWD+1))
	if err != nil || denied.Allowed() || denied.ReasonCode() != ReasonInvalidOvernightStress {
		t.Fatalf("multi-day lot above the aggregate cap accepted: %+v %v", denied, err)
	}
	night := multiDayEntryRequest(17_130)
	night.Opening.Lane, night.Opening.MaximumHoldingDays, night.Opening.WeekendHoldingDeclared, night.Opening.WeekendStressPassed, night.Opening.WeekendStressLossTWD, night.Opening.WeekendStressEvidenceID = multidaypaper.DayLane, 1, false, false, 0, ""
	night.Risk.Order.Session = TMFTradingSessionNight
	denied, err = EvaluateTMFPortfolio(context.Background(), night)
	if err != nil || denied.Allowed() || denied.ReasonCode() != ReasonInvalidOvernightStress {
		t.Fatalf("day lane night lot borrowed the multi-day overnight cap: %+v %v", denied, err)
	}
	night.Risk.Stress.BufferedWorstLossTWD = TMFDailyForcedPauseTWD
	if allowed, err = EvaluateTMFPortfolio(context.Background(), night); err != nil || !allowed.Allowed() {
		t.Fatalf("night lot at the forced-pause bound rejected: %+v %v", allowed, err)
	}
	if validOvernightStress(night.Risk.Proposal, night.Risk.Stress, 25_000) {
		t.Fatal("an unknown overnight cap was accepted")
	}
}
