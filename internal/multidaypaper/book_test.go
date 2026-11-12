package multidaypaper

import (
	"testing"
	"time"
)

var testNow = time.Date(2026, 8, 30, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))

func snapshot(equity int64, net map[string]int) AccountSnapshot {
	return AccountSnapshot{
		SnapshotID: "snapshot-before", CapturedAt: testNow, VerifiedEquityTWD: equity, EquityVerified: true,
		Reconciled: true, NetByContract: net,
	}
}

func request(lane Lane, side Side, loss int64) OpenRequest {
	holdingDays := 1
	if lane == MultiDayLane {
		holdingDays = 20
	}
	return OpenRequest{
		PositionID: "position-new", Lane: lane, StrategyID: "strategy", StrategyVersion: "0.1.0", ContractID: "TMF202609",
		Side: side, Contracts: 1, PlannedLossTWD: loss, OpenedAt: testNow,
		MaximumHoldingDays: holdingDays, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry,
		RegimeConfidenceThreshold: 0.70,
	}
}

func TestAggregateLimitUsesVerifiedEquityFivePercentCappedAtTwelveThousand(t *testing.T) {
	if limit, ok := AggregateLossLimitTWD(snapshot(100_000, nil)); !ok || limit != 5_000 {
		t.Fatalf("low equity limit = %d, %v", limit, ok)
	}
	if limit, ok := AggregateLossLimitTWD(snapshot(1_000_000, nil)); !ok || limit != 12_000 {
		t.Fatalf("capped limit = %d, %v", limit, ok)
	}
	unknown := snapshot(1_000_000, nil)
	unknown.EquityVerified = false
	if _, ok := AggregateLossLimitTWD(unknown); ok {
		t.Fatal("unknown equity must block a usable limit")
	}
}

func TestIntradayCeilingDoesNotReplaceTheApprovedMultiDayAggregateRule(t *testing.T) {
	if GateNewRisk(Book{}, snapshot(1_000_000, nil), request(DayLane, Long, 4_001)).Allowed {
		t.Fatal("intraday planned loss exceeded its 4,000 ceiling")
	}
	if gate := GateNewRisk(Book{}, snapshot(88_889, nil), request(MultiDayLane, Long, 10_000)); !gate.Allowed {
		t.Fatalf("a bounded multi-day plan was incorrectly limited to 4,000: %+v", gate)
	}
	// Owner Decision 2026-11-01: 11.25 percent of verified equity.
	if GateNewRisk(Book{}, snapshot(88_888, nil), request(MultiDayLane, Long, 10_000)).Allowed {
		t.Fatal("multi-day plan exceeded 11.25 percent of verified equity")
	}
	book := Book{Day: []Position{{PositionID: "day", Lane: DayLane, StrategyID: "day-strategy", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 4_001, OpenedAt: testNow, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	if book.Validate() == nil {
		t.Fatal("restored intraday position exceeded its frozen lane ceiling")
	}
}

func TestOppositeLanesRemainSeparateWhileBrokerNetIsFlat(t *testing.T) {
	book := Book{
		Day:      []Position{{PositionID: "day-position", Lane: DayLane, StrategyID: "day", StrategyVersion: "1", ContractID: "TMF202609", Side: Short, Contracts: 1, PlannedLossTWD: 3_000, OpenedAt: testNow, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}},
		MultiDay: []Position{{PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 5_000, OpenedAt: testNow, HoldingTradingDays: 3, MaximumHoldingDays: 10, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}},
	}
	if err := book.Validate(); err != nil {
		t.Fatal(err)
	}
	if len(book.Positions()) != 2 || len(book.NetByContract()) != 0 {
		t.Fatalf("gross lanes or broker net is wrong: %+v", book)
	}
}

func TestNewRiskFailsClosedOnUnknownEquityMismatchOrAggregateLimit(t *testing.T) {
	book := Book{MultiDay: []Position{{PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 5_000, OpenedAt: testNow, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	unknown := snapshot(200_000, map[string]int{"TMF202609": 1})
	unknown.EquityVerified = false
	if gate := GateNewRisk(book, unknown, request(DayLane, Short, 3_000)); gate.Allowed {
		t.Fatal("unknown equity must reject new risk")
	}
	mismatch := snapshot(200_000, nil)
	if gate := GateNewRisk(book, mismatch, request(DayLane, Short, 3_000)); gate.Allowed {
		t.Fatal("broker mismatch must reject new risk")
	}
	overLimit := snapshot(100_000, map[string]int{"TMF202609": 1})
	if gate := GateNewRisk(book, overLimit, request(DayLane, Short, 3_000)); gate.Allowed {
		t.Fatal("aggregate planned loss over 5% must reject new risk")
	}
}

func TestNewRiskAllowsOnePositionPerLaneWithinAggregateLimit(t *testing.T) {
	book := Book{MultiDay: []Position{{PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 5_000, OpenedAt: testNow, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	before := snapshot(1_000_000, map[string]int{"TMF202609": 1})
	open := request(DayLane, Short, 3_000)
	open.HedgeOfPositionID = "multi-position"
	open.JointBacktestPassed = true
	open.JointBacktestEvidenceID = "joint-backtest-evidence"
	gate := GateNewRisk(book, before, open)
	if !gate.Allowed || gate.AggregatePlannedLossTWD != 8_000 || len(gate.ExpectedNetAfterByContract) != 0 {
		t.Fatalf("gate = %+v", gate)
	}
	after := snapshot(1_000_000, nil)
	after.SnapshotID = "snapshot-after"
	updated, err := RecordConfirmedOpen(book, before, open, after)
	if err != nil {
		t.Fatal(err)
	}
	if len(updated.Positions()) != 2 || len(updated.Day) != 1 || len(updated.MultiDay) == 0 {
		t.Fatalf("updated book = %+v", updated)
	}
}

func TestNewRiskRejectsAnAccountLevelStop(t *testing.T) {
	account := snapshot(200_000, nil)
	account.ActiveStopConditions = []string{"paper_equity_depleted"}
	if gate := GateNewRisk(Book{}, account, request(DayLane, Long, 3_000)); gate.Allowed || !contains(gate.Reasons, "account_stop_active") {
		t.Fatalf("account stop did not block new risk: %+v", gate)
	}
}

func TestNewMultiDayPositionCannotSilentlyNetAnExistingIntradayPosition(t *testing.T) {
	book := Book{Day: []Position{{PositionID: "day-position", Lane: DayLane, StrategyID: "day", StrategyVersion: "1", ContractID: "TMF202609", Side: Short, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: testNow, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	account := snapshot(200_000, map[string]int{"TMF202609": -1})
	if GateNewRisk(book, account, request(MultiDayLane, Long, 6000)).Allowed {
		t.Fatal("opening the multi-day lane second bypassed the joint-strategy requirement")
	}
	if gate := GateNewRisk(book, account, request(MultiDayLane, Short, 6000)); !gate.Allowed {
		t.Fatalf("same-direction lanes within the approved budget were rejected: %+v", gate)
	}
}

func TestUnimplementedWeekendAndRollCannotSlipIntoPhaseThree(t *testing.T) {
	weekend := request(MultiDayLane, Long, 4_000)
	weekend.WeekendHoldingDeclared = true
	if GateNewRisk(Book{}, snapshot(1_000_000, nil), weekend).Allowed {
		t.Fatal("weekend behavior must remain disabled until phase four")
	}
	roll := request(MultiDayLane, Long, 4_000)
	roll.RollDeclared = true
	if GateNewRisk(Book{}, snapshot(1_000_000, nil), roll).Allowed {
		t.Fatal("roll behavior must remain disabled until phase four")
	}
}

func TestConfirmedCloseMutatesOnlyAfterReconciliation(t *testing.T) {
	book := Book{MultiDay: []Position{{PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 5_000, OpenedAt: testNow, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	if _, err := RecordConfirmedClose(book, "multi-position", snapshot(1_000_000, map[string]int{"TMF202609": 1})); err == nil {
		t.Fatal("unreconciled close must fail")
	}
	updated, err := RecordConfirmedClose(book, "multi-position", snapshot(1_000_000, nil))
	if err != nil || len(updated.MultiDay) > 0 {
		t.Fatalf("confirmed close = %+v, %v", updated, err)
	}
}

func TestStaleSnapshotCannotAuthorizeOpen(t *testing.T) {
	before := snapshot(1_000_000, nil)
	before.CapturedAt = testNow.Add(-61 * time.Second)
	if GateNewRisk(Book{}, before, request(MultiDayLane, Long, 4_000)).Allowed {
		t.Fatal("stale snapshot must reject new risk")
	}
}

func TestStrategySpecificHoldingLimitRequestsExit(t *testing.T) {
	book := Book{MultiDay: []Position{{PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 5_000, OpenedAt: testNow, HoldingTradingDays: 2, MaximumHoldingDays: 3, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}}}
	updated, exits, err := AdvanceTradingDay(book)
	if err != nil || updated.MultiDay[0].HoldingTradingDays != 3 || len(exits) != 1 || exits[0] != "multi-position" {
		t.Fatalf("advance = %+v, %+v, %v", updated, exits, err)
	}
}

func multiDayLot(id, strategy string, loss int64) Position {
	return Position{PositionID: id, Lane: MultiDayLane, StrategyID: strategy, StrategyVersion: "0.1.0", ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: loss, OpenedAt: testNow, MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70}
}

// Owner Decision 2026-11-01: the multi-day lane holds one lot per multi-day
// strategy, up to the Context's multi-day limit.
func TestMultiDayLaneHoldsOneLotPerStrategyUpToItsLimit(t *testing.T) {
	limits := PortfolioLimits{MaximumDayContracts: 6, MaximumMultiDayContracts: 3, MaximumAccountContracts: 9, MaximumPlannedLossTWD: 36_000}
	if err := limits.Validate(); err != nil {
		t.Fatalf("Decision limits rejected: %v", err)
	}
	book := Book{MultiDay: []Position{multiDayLot("e1", "e1", 3_960)}}
	open := request(MultiDayLane, Long, 3_960)
	open.StrategyID, open.Limits = "t1", limits
	if gate := GateNewRisk(book, snapshot(320_000, map[string]int{"TMF202609": 1}), open); !gate.Allowed || gate.AggregateLossLimitTWD != 36_000 {
		t.Fatalf("a second multi-day strategy was refused: %+v", gate)
	}
	same := open
	same.StrategyID = "e1"
	if gate := GateNewRisk(book, snapshot(320_000, map[string]int{"TMF202609": 1}), same); gate.Allowed || !containsReason(gate.Reasons, "lane_already_occupied") {
		t.Fatalf("one strategy opened a second multi-day lot: %+v", gate)
	}
	full := Book{MultiDay: []Position{multiDayLot("e1", "e1", 3_960), multiDayLot("b1", "b1", 3_960), multiDayLot("t1", "t1", 3_960)}}
	if err := full.Validate(); err != nil {
		t.Fatalf("three multi-day lots rejected: %v", err)
	}
	fourth := open
	fourth.StrategyID = "s4"
	if gate := GateNewRisk(full, snapshot(320_000, map[string]int{"TMF202609": 3}), fourth); gate.Allowed || !containsReason(gate.Reasons, "multi_day_lane_full") {
		t.Fatalf("a fourth multi-day lot was allowed: %+v", gate)
	}
	single := open
	single.Limits = PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}
	if gate := GateNewRisk(book, snapshot(320_000, map[string]int{"TMF202609": 1}), single); gate.Allowed || !containsReason(gate.Reasons, "multi_day_lane_full") {
		t.Fatalf("a Context without a multi-day limit widened the lane: %+v", gate)
	}
	twice := Book{MultiDay: []Position{multiDayLot("e1-a", "e1", 3_960), multiDayLot("e1-b", "e1", 3_960)}}
	if twice.Validate() == nil {
		t.Fatal("one strategy held two multi-day lots")
	}
	four := Book{MultiDay: append(append([]Position(nil), full.MultiDay...), multiDayLot("s4", "s4", 3_960))}
	if four.Validate() == nil {
		t.Fatal("the multi-day lane exceeded its structural bound")
	}
	updated, exits, err := AdvanceTradingDay(full)
	if err != nil || len(exits) != 0 || len(updated.MultiDay) != 3 || updated.MultiDay[2].HoldingTradingDays != 1 {
		t.Fatalf("every multi-day clock must age: %+v %v %v", updated, exits, err)
	}
	closed, err := RecordConfirmedClose(full, "b1", AccountSnapshot{SnapshotID: "after", CapturedAt: testNow, Reconciled: true, NetByContract: map[string]int{"TMF202609": 2}})
	if err != nil || len(closed.MultiDay) != 2 || closed.MultiDay[0].PositionID != "e1" || closed.MultiDay[1].PositionID != "t1" {
		t.Fatalf("closing one multi-day lot touched another: %+v %v", closed, err)
	}
}

func TestLimitsRejectAnAccountThatIsNotTheSumOfBothLanes(t *testing.T) {
	for _, limits := range []PortfolioLimits{
		{MaximumDayContracts: 6, MaximumMultiDayContracts: 3, MaximumAccountContracts: 10, MaximumPlannedLossTWD: 36_000},
		{MaximumDayContracts: 6, MaximumMultiDayContracts: 4, MaximumAccountContracts: 10, MaximumPlannedLossTWD: 36_000},
		{MaximumDayContracts: 6, MaximumMultiDayContracts: 3, MaximumAccountContracts: 9, MaximumPlannedLossTWD: 36_001},
	} {
		if limits.Validate() == nil {
			t.Fatalf("invalid limits accepted: %+v", limits)
		}
	}
	if err := (PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}).Validate(); err != nil {
		t.Fatalf("the current single multi-day lot limits were rejected: %v", err)
	}
}

// The day lane is free only when the Broker holds exactly the multi-day lots:
// same contract, same side, same count, and no day lot in the book.
func TestCarriesOnlyMultiDayRequiresTheExactMultiDayLane(t *testing.T) {
	lot := func(lane Lane, contract string, side Side) Position {
		return Position{PositionID: string(lane) + contract + string(side), Lane: lane, ContractID: contract, Side: side, Contracts: 1}
	}
	carried := Book{MultiDay: []Position{lot(MultiDayLane, "TMF202611", Long)}}
	for name, c := range map[string]struct {
		book Book
		net  map[string]int
		want bool
	}{
		"flat book, flat account":     {Book{}, nil, true},
		"exactly the carried lot":     {carried, map[string]int{"TMF202611": 1}, true},
		"two carried lots, one month": {Book{MultiDay: []Position{lot(MultiDayLane, "TMF202611", Long), {PositionID: "second", Lane: MultiDayLane, ContractID: "TMF202611", Side: Long, Contracts: 1}}}, map[string]int{"TMF202611": 2}, true},
		"one lot more":                {carried, map[string]int{"TMF202611": 2}, false},
		"one lot fewer":               {carried, nil, false},
		"opposite side":               {carried, map[string]int{"TMF202611": -1}, false},
		"another delivery month":      {carried, map[string]int{"TMF202612": 1}, false},
		"extra month beside it":       {carried, map[string]int{"TMF202611": 1, "TMF202612": 1}, false},
		"unknown holding, flat book":  {Book{}, map[string]int{"TMF202611": 1}, false},
		"day lot beside carried lot":  {Book{Day: []Position{lot(DayLane, "TMF202611", Long)}, MultiDay: carried.MultiDay}, map[string]int{"TMF202611": 2}, false},
		"day lot only":                {Book{Day: []Position{lot(DayLane, "TMF202611", Long)}}, map[string]int{"TMF202611": 1}, false},
	} {
		if got := c.book.CarriesOnlyMultiDay(c.net); got != c.want {
			t.Errorf("%s: got %v want %v", name, got, c.want)
		}
	}
}
