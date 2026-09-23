package multidaypaper

import (
	"math"
	"strings"
	"testing"
	"time"
)

func ledgerLot(id string, lane Lane, entry, stop float64, loss int64) FilledPosition {
	return FilledPosition{Risk: Position{PositionID: id, Lane: lane, StrategyID: id, StrategyVersion: "1", ContractID: "TMF202610", Side: Long, Contracts: 1, PlannedLossTWD: loss, OpenedAt: testNow, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: 0.7}, OwnerTaskID: "owner-" + id, EntryCycleID: "cycle-" + id, EntryOrderID: "order-" + id, FillEvidenceSHA: strings.Repeat("a", 64), RuleSHA: strings.Repeat("b", 64), EntryPricePoints: entry, StopPricePoints: stop, CostsTWD: 160}
}

func twoLotLedger() Ledger {
	day := ledgerLot("day", DayLane, 1000, 620, 3960)
	multi := ledgerLot("multi", MultiDayLane, 1100, 516, 6000)
	multi.Risk.MaximumHoldingDays = 20
	return Ledger{Positions: []FilledPosition{day, multi}}
}

func ledgerClose(lane Lane, after AccountSnapshot, price float64, reason string) CloseConfirmation {
	id := "day"
	if lane == MultiDayLane {
		id = "multi"
	}
	return CloseConfirmation{Lane: lane, PositionID: id, EntryOrderID: "order-" + id, CloseOrderID: "close-" + id, FillEvidenceSHA: strings.Repeat("c", 64), FilledQuantity: 1, FilledAt: testNow, ExitPricePoints: price, Reason: reason, After: after}
}

func TestLedgerUsesEachStrategyFillInsteadOfBrokerAverage(t *testing.T) {
	ledger := twoLotLedger()
	unrealized, unrealizedErr := ledger.UnrealizedPNLTWD(map[string]float64{"TMF202610": 900})
	if unrealizedErr != nil || unrealized != -3_320 {
		t.Fatalf("per-lot unrealized=%v err=%v", unrealized, unrealizedErr)
	}
	losses, stops, err := ledger.Losses(map[string]float64{"TMF202610": 900})
	if err != nil || losses[DayLane] != 1160 || losses[MultiDayLane] != 2160 || stops[DayLane] || stops[MultiDayLane] {
		t.Fatalf("lot-specific loss attribution failed: %v %v %v", losses, stops, err)
	}
	after := snapshot(200000, map[string]int{"TMF202610": 1})
	closed, err := ledger.WithConfirmedClose(ledgerClose(DayLane, after, 1200, "end_of_day"))
	if err != nil || closed.Book().Day != nil || closed.Book().MultiDay == nil || closed.RealizedPNLTWD != 1840 || closed.Positions[0].EntryPricePoints != 1100 {
		t.Fatalf("day flatten changed the multi-day lot: %+v %v", closed, err)
	}
	if len(ledger.Positions) != 2 || ledger.RealizedPNLTWD != 0 {
		t.Fatal("a new projection changed the original ledger")
	}
	if unrealized, err = closed.UnrealizedPNLTWD(map[string]float64{"TMF202610": 900}); err != nil || unrealized != -2_160 {
		t.Fatalf("remaining lot unrealized=%v err=%v", unrealized, err)
	}
}

func TestLedgerStopKeepsGapLossAndRequiresActualReset(t *testing.T) {
	ledger := twoLotLedger()
	after := snapshot(190000, map[string]int{"TMF202610": 1})
	closed, err := ledger.WithConfirmedClose(ledgerClose(MultiDayLane, after, 400, "protective_stop"))
	if err != nil || closed.RealizedPNLTWD != -7160 || !closed.StoppedAtByStrategy["multi@1"].Equal(testNow) || closed.Book().Day == nil {
		t.Fatalf("stop loss or rearm state was lost: %+v %v", closed, err)
	}
	if closed.ObserveTrendReset("multi", "1", testNow.Add(time.Hour), false).StoppedAtByStrategy["multi@1"].IsZero() || !closed.ObserveTrendReset("multi", "1", testNow.Add(time.Hour), true).StoppedAtByStrategy["multi@1"].IsZero() {
		t.Fatal("only a completed strategy reset may rearm the position")
	}
	for _, observed := range []time.Time{testNow.Add(-time.Hour), testNow, {}} {
		if closed.ObserveTrendReset("multi", "1", observed, true).StoppedAtByStrategy["multi@1"].IsZero() {
			t.Fatal("old or undated reset unlocked a stopped strategy")
		}
	}
}

func TestLedgerHoldingClockSurvivesDuplicateAndLateEOD(t *testing.T) {
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	lot := ledgerLot("multi", MultiDayLane, 1100, 516, 6000)
	lot.Risk.MaximumHoldingDays = 20
	lot.Risk.OpenedAt = time.Date(2026, 9, 18, 15, 0, 0, 0, zone)
	ledger := Ledger{Positions: []FilledPosition{lot}}
	late, err := ledger.CountCompletedTradingDate("2026-09-18", time.Date(2026, 9, 18, 13, 45, 0, 0, zone))
	if err != nil || late.Positions[0].Risk.HoldingTradingDays != 0 {
		t.Fatal("late day EOD aged a subsequently opened night position")
	}
	end := time.Date(2026, 9, 21, 13, 45, 0, 0, zone)
	first, err := late.CountCompletedTradingDate("2026-09-21", end)
	if err != nil || first.Positions[0].Risk.HoldingTradingDays != 1 {
		t.Fatal("first completed trading date was not counted")
	}
	retry, err := first.CountCompletedTradingDate("2026-09-21", end)
	if err != nil || retry.Positions[0].Risk.HoldingTradingDays != 1 {
		t.Fatal("restarted EOD counted the same trading date twice")
	}
	if _, err := first.CountCompletedTradingDate("2026-09-22", end); err == nil {
		t.Fatal("another date reused this close timestamp")
	}
}

func TestLedgerRejectsDuplicateFillAttribution(t *testing.T) {
	ledger := twoLotLedger()
	ledger.Positions[1].EntryOrderID = ledger.Positions[0].EntryOrderID
	if ledger.Validate() == nil {
		t.Fatal("one confirmed order was attributed to two strategy lots")
	}
}

func TestLedgerRejectsOldCloseForReplacementLotAndStaleSnapshot(t *testing.T) {
	ledger := twoLotLedger()
	confirmation := ledgerClose(DayLane, snapshot(200000, map[string]int{"TMF202610": 1}), 1200, "end_of_day")
	confirmation.PositionID = "previous-day-position"
	if _, err := ledger.WithConfirmedClose(confirmation); err == nil {
		t.Fatal("a prior lot's close removed the current lot")
	}
	confirmation.PositionID = "day"
	confirmation.EntryOrderID = "previous-entry-order"
	if _, err := ledger.WithConfirmedClose(confirmation); err == nil {
		t.Fatal("a prior entry order closed the current lot")
	}
	confirmation.EntryOrderID = "order-day"
	confirmation.After.CapturedAt = confirmation.FilledAt.Add(-time.Second)
	if _, err := ledger.WithConfirmedClose(confirmation); err == nil {
		t.Fatal("a pre-fill snapshot confirmed a later close")
	}
}

func TestLedgerPersistsAccountHighWaterWithoutChangingPositions(t *testing.T) {
	ledger := twoLotLedger()
	first := snapshot(240000, ledger.Book().NetByContract())
	observed, err := ledger.ObserveVerifiedAccount(first, first.CapturedAt)
	if err != nil || observed.AccountHighWaterTWD != 240000 || len(observed.Positions) != 2 {
		t.Fatalf("first account observation=%+v err=%v", observed, err)
	}
	lower := snapshot(210000, ledger.Book().NetByContract())
	lower.SnapshotID = "snapshot-lower-equity"
	lower.CapturedAt = first.CapturedAt.Add(time.Minute)
	retained, err := observed.ObserveVerifiedAccount(lower, lower.CapturedAt)
	if err != nil || retained.AccountHighWaterTWD != 240000 || len(retained.Positions) != 2 {
		t.Fatalf("historical peak was lost: %+v err=%v", retained, err)
	}
	mismatched := lower
	mismatched.SnapshotID = "snapshot-mismatched"
	mismatched.NetByContract = map[string]int{"TMF202610": 1}
	if _, err = retained.ObserveVerifiedAccount(mismatched, mismatched.CapturedAt); err == nil {
		t.Fatal("mismatched Broker position advanced the account high water")
	}
	depleted := lower
	depleted.SnapshotID = "snapshot-depleted"
	depleted.VerifiedEquityTWD = -1_000
	depleted.CapturedAt = lower.CapturedAt.Add(time.Minute)
	preserved, err := retained.ObserveVerifiedAccount(depleted, depleted.CapturedAt)
	if err != nil || preserved.AccountHighWaterTWD != 240_000 {
		t.Fatalf("depleted verified account could not reconcile safely: %+v err=%v", preserved, err)
	}
}

func TestLedgerLossCannotOverflowIntoNegativeRisk(t *testing.T) {
	lot := ledgerLot("multi", MultiDayLane, 1100, 1684, 6000)
	lot.Risk.Side = Short
	ledger := Ledger{Positions: []FilledPosition{lot}}
	if _, _, err := ledger.Losses(map[string]float64{"TMF202610": math.MaxFloat64}); err == nil {
		t.Fatal("overflowed loss became usable risk data")
	}
}
