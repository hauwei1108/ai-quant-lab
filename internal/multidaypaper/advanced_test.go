package multidaypaper

import (
	"testing"
	"time"
)

func advancedMulti() *Position {
	return &Position{
		PositionID: "multi-position", Lane: MultiDayLane, StrategyID: "multi", StrategyVersion: "1",
		ContractID: "TMF202609", Side: Long, Contracts: 1, PlannedLossTWD: 4_000,
		OpenedAt: testNow, HoldingTradingDays: 3, MaximumHoldingDays: 10,
		WeekendHoldingAllowed: true, WeekendStressLossTWD: 6_000, WeekendStressEvidenceID: "weekend-stress",
		RollAllowed: true, RollMaximumCostTWD: 1_000, RollEvidenceID: "roll-backtest",
		EntryRegime: "Bull", HeldRegimes: []string{"Bull", "Sideway"}, RegimePolicy: ExitOutsideHeldRegimes,
		RegimeConfidenceThreshold: 0.70,
	}
}

func hedgedBook() Book {
	multi := advancedMulti()
	day := Position{
		PositionID: "day-position", Lane: DayLane, StrategyID: "day", StrategyVersion: "1",
		ContractID: multi.ContractID, Side: Short, Contracts: 1, PlannedLossTWD: 3_000,
		OpenedAt: testNow, MaximumHoldingDays: 1, EntryRegime: "Bull",
		RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.70,
		HedgeOfPositionID: multi.PositionID, JointBacktestEvidenceID: "joint-backtest",
	}
	return Book{Day: []Position{day}, MultiDay: []Position{*multi}}
}

func TestHeldRegimeUsesFrozenStrategySpecificRule(t *testing.T) {
	position := *advancedMulti()
	if decision := EvaluateHeldRegime(position, RegimeObservation{Known: true, Regime: "Bull", Confidence: 0.75}); decision.Action != "hold" {
		t.Fatalf("matching regime = %+v", decision)
	}
	if decision := EvaluateHeldRegime(position, RegimeObservation{Known: true, Regime: "Bear", Confidence: 0.80}); decision.Action != "exit_required" {
		t.Fatalf("mismatched regime = %+v", decision)
	}
	if decision := EvaluateHeldRegime(position, RegimeObservation{Known: true, Regime: "Bull", Confidence: 0.65}); decision.Action != "exit_required" {
		t.Fatalf("low-confidence regime = %+v", decision)
	}
	position.RegimePolicy = IgnoreRegimeAfterEntry
	if decision := EvaluateHeldRegime(position, RegimeObservation{}); decision.Action != "hold" {
		t.Fatalf("predeclared ignore rule = %+v", decision)
	}
}

func TestWeekendHoldRequiresFrozenStressAndVerifiedAggregateRisk(t *testing.T) {
	book := Book{MultiDay: []Position{*advancedMulti()}}
	account := snapshot(1_000_000, map[string]int{"TMF202609": 1})
	decision := GateWeekendHold(book, account, testNow)
	if !decision.Allowed || decision.WeekendStressLossTWD != 6_000 {
		t.Fatalf("weekend decision = %+v", decision)
	}
	account.VerifiedEquityTWD = 100_000
	decision = GateWeekendHold(book, account, testNow)
	if decision.Allowed {
		t.Fatal("weekend stress above 5% aggregate limit must fail")
	}
	book.MultiDay[0].WeekendStressEvidenceID = ""
	if GateWeekendHold(book, snapshot(1_000_000, map[string]int{"TMF202609": 1}), testNow).Allowed {
		t.Fatal("missing frozen weekend evidence must fail")
	}
}

func TestRollUnknownEvidenceMeansCloseOnlyAndKnownEvidenceCanRoll(t *testing.T) {
	book := Book{MultiDay: []Position{*advancedMulti()}}
	account := snapshot(1_000_000, map[string]int{"TMF202609": 1})
	unknown := PlanRoll(book, account, RollInput{Now: testNow, NewContractID: "TMF202610"})
	if unknown.Action != "close_old_without_opening_new" || len(unknown.Reasons) == 0 {
		t.Fatalf("unknown roll = %+v", unknown)
	}
	approved := PlanRoll(book, account, RollInput{
		Now: testNow, NewContractID: "TMF202610", ContractIdentityKnown: true,
		LiquidityPassed: true, EstimatedCostTWD: 800, RegimeAllows: true, EvidenceKnown: true,
	})
	if approved.Action != "roll_close_old_then_open_new" || approved.ExpectedNetAfterByContract["TMF202610"] != 1 {
		t.Fatalf("approved roll = %+v", approved)
	}
	after := snapshot(1_000_000, map[string]int{"TMF202610": 1})
	after.SnapshotID = "snapshot-after-roll"
	updated, err := RecordConfirmedRoll(book, approved, after)
	if err != nil || updated.MultiDay[0].ContractID != "TMF202610" || updated.MultiDay[0].RollCount != 1 {
		t.Fatalf("recorded roll = %+v, %v", updated, err)
	}
}

func TestRollCannotRunWhileDayLaneIsOpen(t *testing.T) {
	book := hedgedBook()
	account := snapshot(1_000_000, nil)
	plan := PlanRoll(book, account, RollInput{
		Now: testNow, NewContractID: "TMF202610", ContractIdentityKnown: true,
		LiquidityPassed: true, EstimatedCostTWD: 800, RegimeAllows: true, EvidenceKnown: true,
	})
	if plan.Action != "close_old_without_opening_new" || !contains(plan.Reasons, "day_lane_must_be_flat_before_roll") {
		t.Fatalf("roll with day lane = %+v", plan)
	}
}

func TestOppositeDayLaneRequiresJointBacktestEvidence(t *testing.T) {
	book := Book{MultiDay: []Position{*advancedMulti()}}
	account := snapshot(1_000_000, map[string]int{"TMF202609": 1})
	day := request(DayLane, Short, 3_000)
	if GateNewRisk(book, account, day).Allowed {
		t.Fatal("opposite day signal without joint backtest must fail")
	}
	day.HedgeOfPositionID = "multi-position"
	day.JointBacktestPassed = true
	day.JointBacktestEvidenceID = "joint-backtest"
	if gate := GateNewRisk(book, account, day); !gate.Allowed || len(gate.ExpectedNetAfterByContract) != 0 {
		t.Fatalf("jointly tested hedge gate = %+v", gate)
	}
}

func TestHedgeCloseReviewCanKeepCashAfterCompleteDay(t *testing.T) {
	book := hedgedBook()
	account := snapshot(1_000_000, nil)
	account.CapturedAt = time.Date(2026, 8, 31, 13, 46, 0, 0, testNow.Location())
	plan := ReviewCrossHorizonHedge(book, HedgeReviewInput{
		Choice: KeepCash, Now: account.CapturedAt, CompleteDayData: true, CurrentAccountSnapshot: account,
	})
	if !plan.Allowed || plan.Action != "keep_cash_and_close_both_logical_lanes" || len(plan.ExpectedBook.Positions()) != 0 {
		t.Fatalf("cash review = %+v", plan)
	}
}

func TestHedgeRestoreWaitsUntilNightOpenAndCannotChangeDirectionOrSize(t *testing.T) {
	book := hedgedBook()
	account := snapshot(1_000_000, nil)
	account.CapturedAt = time.Date(2026, 8, 31, 14, 59, 0, 0, testNow.Location())
	input := HedgeReviewInput{
		Choice: RestoreOriginal, Now: account.CapturedAt, CompleteDayData: true,
		OriginalHoldRule: true, Regime: RegimeObservation{Known: true, Regime: "Bull", Confidence: 0.80},
		CurrentAccountSnapshot: account,
	}
	if ReviewCrossHorizonHedge(book, input).Allowed {
		t.Fatal("restore before 15:00 must fail")
	}
	input.Now = time.Date(2026, 8, 31, 15, 0, 0, 0, testNow.Location())
	input.CurrentAccountSnapshot.CapturedAt = input.Now
	plan := ReviewCrossHorizonHedge(book, input)
	if !plan.Allowed || plan.OrderSide != Long || plan.OrderContracts != 1 || len(plan.ExpectedBook.Day) != 0 || len(plan.ExpectedBook.MultiDay) == 0 {
		t.Fatalf("restore plan = %+v", plan)
	}
	input.StopTriggered = true
	if ReviewCrossHorizonHedge(book, input).Allowed {
		t.Fatal("triggered stop must forbid restoration")
	}
}
