package multidaypaper

import (
	"strings"
	"testing"
)

var fourLotLimits = PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 16_000}

func dayRequest(id string, side Side) OpenRequest {
	r := request(DayLane, side, 4_000)
	r.PositionID, r.StrategyID, r.Limits = "pos-"+id, id, fourLotLimits
	return r
}

func dayFill(r OpenRequest, entry float64, virtual bool) FilledPosition {
	stop := entry - 380
	if r.Side == Short {
		stop = entry + 380
	}
	fill := FilledPosition{OwnerTaskID: "owner", EntryCycleID: "cycle", FillEvidenceSHA: strings.Repeat("a", 64), RuleSHA: strings.Repeat("b", 64), EntryPricePoints: entry, StopPricePoints: stop, CostsTWD: 200, VirtualEntry: virtual}
	if !virtual {
		fill.EntryOrderID = "order-" + r.PositionID
	}
	return fill
}

func TestLimitsComeFromTheRequestAndNeverWidenSilently(t *testing.T) {
	if (PortfolioLimits{}).Validate() != nil || fourLotLimits.Validate() != nil {
		t.Fatal("historical and Decision limits must be valid")
	}
	// Owner Decision 2026-10-31: the multi-day lot counts, so 5 account
	// contracts may declare 20,000; one TWD more is still refused.
	if (PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}).Validate() != nil {
		t.Fatal("five account contracts must be able to declare 20,000")
	}
	for _, invalid := range []PortfolioLimits{{MaximumDayContracts: 8, MaximumAccountContracts: 9, MaximumPlannedLossTWD: 16_000}, {MaximumDayContracts: 4, MaximumAccountContracts: 6, MaximumPlannedLossTWD: 16_000}, {MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_001}, {MaximumDayContracts: 1, MaximumAccountContracts: 2, MaximumPlannedLossTWD: 12_001}} {
		if invalid.Validate() == nil {
			t.Fatalf("invalid limits accepted: %+v", invalid)
		}
	}
	// Without stated limits only one day lot is allowed, as before.
	held := Book{Day: []Position{positionFromRequest(dayRequest("a", Long))}}
	legacy := dayRequest("b", Long)
	legacy.Limits = PortfolioLimits{}
	if gate := GateNewRisk(held, snapshot(320_000, map[string]int{"TMF202609": 1}), legacy); gate.Allowed || !containsReason(gate.Reasons, "day_lane_full") {
		t.Fatalf("unstated limits widened the day lane: %+v", gate)
	}
}

func TestDayLaneHoldsOneLotPerStrategyUpToTheContextLimit(t *testing.T) {
	book := Book{}
	net := 0
	for _, id := range []string{"a", "b", "c", "d"} {
		r := dayRequest(id, Long)
		gate := GateNewRisk(book, snapshot(320_000, map[string]int{"TMF202609": net}), r)
		if !gate.Allowed || gate.ExpectedNetAfterByContract["TMF202609"] != net+1 {
			t.Fatalf("lot %s rejected: %+v", id, gate)
		}
		book = book.withPosition(positionFromRequest(r))
		net++
	}
	if book.PlannedLossTWD() != 16_000 || book.NetByContract()["TMF202609"] != 4 || book.Validate() != nil {
		t.Fatalf("four-lot book = %+v", book)
	}
	fifth := GateNewRisk(book, snapshot(1_000_000, map[string]int{"TMF202609": 4}), dayRequest("e", Long))
	if fifth.Allowed || !containsReason(fifth.Reasons, "day_lane_full") || !containsReason(fifth.Reasons, "aggregate_planned_loss_over_limit") {
		t.Fatalf("fifth lot not rejected: %+v", fifth)
	}
	again := dayRequest("a", Short)
	again.PositionID = "pos-a2"
	if gate := GateNewRisk(Book{Day: book.Day[:1]}, snapshot(320_000, map[string]int{"TMF202609": 1}), again); gate.Allowed || !containsReason(gate.Reasons, "strategy_already_holds_day_lot") {
		t.Fatalf("a strategy opened a second day lot: %+v", gate)
	}
	// 11.25 percent of verified equity still caps simultaneous planned loss:
	// 100,000 allows 11,250, so a third 4,000 lot (12,000) is refused while
	// 320,000 allows the full 20,000 cap.
	if gate := GateNewRisk(Book{Day: book.Day[:2]}, snapshot(100_000, map[string]int{"TMF202609": 2}), dayRequest("c", Long)); gate.Allowed || !containsReason(gate.Reasons, "aggregate_planned_loss_over_limit") {
		t.Fatalf("equity rule bypassed: %+v", gate)
	}
	if limit, ok := AggregateLossLimitWithinTWD(snapshot(320_000, nil), PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}); !ok || limit != 20_000 {
		t.Fatalf("Decision equity fraction = %d %v", limit, ok)
	}
	if limit, ok := AggregateLossLimitWithinTWD(snapshot(160_000, nil), PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 20_000}); !ok || limit != 18_000 {
		t.Fatalf("Decision equity fraction = %d %v", limit, ok)
	}
}

func TestOffsettingLotsOpenAndCloseWithoutBrokerOrders(t *testing.T) {
	long, short := dayRequest("a", Long), dayRequest("b", Short)
	account := snapshot(320_000, nil)
	if gate := GateVirtualOpen(Book{}, account, []OpenRequest{long, dayRequest("c", Long)}); gate.Allowed || !containsReason(gate.Reasons, "virtual_open_must_net_to_zero") {
		t.Fatalf("a non-offsetting batch opened virtually: %+v", gate)
	}
	ledger, err := Ledger{}.WithVirtualOpen(account, []OpenRequest{long, short}, []FilledPosition{dayFill(long, 20_000, true), dayFill(short, 20_000, true)})
	if err != nil || len(ledger.Book().Day) != 2 || len(ledger.Book().NetByContract()) != 0 {
		t.Fatalf("virtual open = %+v %v", ledger, err)
	}
	if _, err := (Ledger{}).WithVirtualOpen(account, []OpenRequest{long, short}, []FilledPosition{dayFill(long, 20_000, false), dayFill(short, 20_000, true)}); err == nil {
		t.Fatal("a virtual lot named a Broker order")
	}
	losses, stops, err := ledger.Losses(map[string]float64{"TMF202609": 19_700})
	if err != nil || losses["pos-a"] != 3_200 || losses["pos-b"] != 0 || stops["pos-a"] || stops["pos-b"] {
		t.Fatalf("per-lot losses = %v %v %v", losses, stops, err)
	}
	// Retiring one side of a pair changes the account net; only the pair closes
	// virtually.
	if _, err := ledger.WithVirtualClose(VirtualCloseConfirmation{PositionIDs: []string{"pos-a"}, ObservedAt: testNow, MarkPricePoints: 19_700, ObservationEvidence: strings.Repeat("d", 64), Reasons: []string{"end_of_day"}, After: account}); err == nil {
		t.Fatal("a single lot closed virtually")
	}
	closed, err := ledger.WithVirtualClose(VirtualCloseConfirmation{PositionIDs: []string{"pos-a", "pos-b"}, ObservedAt: testNow, MarkPricePoints: 19_700, ObservationEvidence: strings.Repeat("d", 64), Reasons: []string{"protective_stop", "offset_partner_exit"}, After: account})
	if err != nil || len(closed.Positions) != 0 || closed.RealizedPNLTWD != -400 || len(closed.ClosedLots) != 2 {
		t.Fatalf("pair close = %+v %v", closed, err)
	}
	if lot := closed.ClosedLots[0]; lot.StrategyID != "a" || lot.NetPNLTWD != -3_200 || !lot.VirtualEntry || !lot.VirtualExit || lot.Reason != "protective_stop" || closed.ClosedLots[1].Reason != "offset_partner_exit" || !closed.ClosedToday("b", "0.1.0", "2026-08-30") {
		t.Fatalf("strategy record = %+v", lot)
	}
}

func TestClosingOneLotLeavesTheOtherStrategiesAndRecordsItsOwnResult(t *testing.T) {
	a, b := dayRequest("a", Long), dayRequest("b", Long)
	ledger := Ledger{Positions: []FilledPosition{dayFill(a, 20_000, false), dayFill(b, 20_100, false)}}
	ledger.Positions[0].Risk, ledger.Positions[1].Risk = positionFromRequest(a), positionFromRequest(b)
	if ledger.Validate() != nil {
		t.Fatal("two broker lots must be valid")
	}
	after := snapshot(320_000, map[string]int{"TMF202609": 1})
	after.SnapshotID = "after"
	closed, err := ledger.WithConfirmedClose(CloseConfirmation{Lane: DayLane, PositionID: "pos-b", EntryOrderID: "order-pos-b", CloseOrderID: "close-b", FillEvidenceSHA: strings.Repeat("c", 64), FilledQuantity: 1, FilledAt: testNow, ExitPricePoints: 19_800, Reason: "protective_stop", After: after})
	if err != nil || len(closed.Positions) != 1 || closed.Positions[0].Risk.PositionID != "pos-a" || closed.RealizedPNLTWD != -3_200 || closed.ClosedLots[0].StrategyID != "b" || closed.ClosedLots[0].VirtualExit {
		t.Fatalf("one-lot close = %+v %v", closed, err)
	}
}

func containsReason(reasons []string, wanted string) bool {
	for _, reason := range reasons {
		if reason == wanted {
			return true
		}
	}
	return false
}
