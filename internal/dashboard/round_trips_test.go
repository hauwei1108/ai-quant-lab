package dashboard

import (
	"context"
	"encoding/json"
	"math"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func tradesOf(t *testing.T, reader *Reader, request HistoryRequest) HistoricalTradesResponse {
	t.Helper()
	value, err := reader.HistoricalTrades(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	return value
}

func portfolioRows(rows []HistoricalTrade) []HistoricalTrade {
	result := []HistoricalTrade{}
	for _, row := range rows {
		if isPortfolioTrade(row) {
			result = append(result, row)
		}
	}
	return result
}

// TestRoundTripNightFillIsDatedToItsTradingDay: a night lot opened on Friday
// 15:05 for Monday's cycle and filled out at Saturday 04:50 is one trip on
// Monday; its fields come from the ledger lot, including a short side.
func TestRoundTripNightFillIsDatedToItsTradingDay(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-18", septemberAt(18, 8, 40))
	f.w.completed("2026-09-18", septemberAt(18, 13, 46))
	night := f.w.open("2026-09-21", multidaypaper.DayLane, multidaypaper.Short, 23020, septemberAt(18, 15, 5))
	f.w.close("2026-09-21", night, 22980, septemberAt(19, 4, 50))
	f.w.completed("2026-09-21", septemberAt(21, 13, 46))
	reader := f.reader(septemberAt(22, 9, 0), ModePaper)
	rows := portfolioRows(tradesOf(t, reader, HistoryRequest{Range: HistoryRangeAll}).Trades)
	if len(rows) != 1 {
		t.Fatalf("rows=%+v", rows)
	}
	trip := rows[0]
	if trip.TradingDate != "2026-09-21" || valueOrEmpty(trip.ExitTradingDate) != "2026-09-21" || valueOrEmpty(trip.EntryTradingDate) != "2026-09-21" || trip.Lifecycle != lifecycleClosed || !trip.Verified || trip.Completeness != HistoryRecordComplete {
		t.Fatalf("trip=%+v", trip)
	}
	if valueOrEmpty(trip.Side) != "Sell" || valueOrEmpty(trip.Direction) != "short" || valueOrEmpty(trip.Contract) != "TMF202610" || *trip.RealizedPNLTWD != 400 || *trip.FeeTWD != 160 || *trip.NetPNLTWD != 240 || valueOrEmpty(trip.Result) != "win" {
		t.Fatalf("trip fields=%+v", trip)
	}
	if trip.EntryAt != nil || !contains(trip.UnknownFields, "entry_at") || trip.EntryRecordedAt == nil || trip.EntryAuthorizedAt == nil || valueOrEmpty(trip.PriceUnit) != priceUnitIndexPoints || valueOrEmpty(trip.FeeBasis) != feeBasisModelCost || valueOrEmpty(trip.Lane) != "day" {
		t.Fatalf("trip provenance=%+v", trip)
	}
	daily, err := reader.Trades(context.Background(), "2026-09-21", 20)
	if err != nil {
		t.Fatal(err)
	}
	for _, trade := range daily.Trades {
		if trade.Effect == "entry" && (valueOrEmpty(trade.Side) != "Sell" || valueOrEmpty(trade.Direction) != "short" || valueOrEmpty(trade.Contract) != "TMF202610") {
			t.Fatalf("a short entry shows as %+v", trade)
		}
	}
	if day := classesByDate(t, performanceOf(t, reader, septemberRange(18, 21)))["2026-09-21"]; day.DayEvidence != string(dayClosed) || !samePointer(day.NetRealizedPNLTWD, float64Ptr(240)) {
		t.Fatalf("Monday %+v", day)
	}
}

// TestRoundTripLateConfirmationKeepsIntentDay: a 13:43 close confirmed under
// the next cycle keeps its intent day.
func TestRoundTripLateConfirmationKeepsIntentDay(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-15", septemberAt(15, 8, 40))
	lot := f.w.open("2026-09-15", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(15, 9, 0))
	f.w.rows(f.w.ledger.intentClose(fixtureCycle("2026-09-15"), lot, "session_end", septemberAt(15, 13, 43))...)
	f.w.rows(f.w.ledger.confirmClose(fixtureCycle("2026-09-16"), 23010, septemberAt(15, 13, 43).Add(30*time.Second), septemberAt(15, 15, 1)))
	f.w.completed("2026-09-16", septemberAt(16, 13, 46))
	reader := f.reader(septemberAt(17, 9, 0), ModePaper)
	rows := portfolioRows(tradesOf(t, reader, HistoryRequest{Range: HistoryRangeAll}).Trades)
	if len(rows) != 1 || rows[0].TradingDate != "2026-09-15" || !contains(rows[0].UnknownFields, "exit_trading_date.late_confirmation") || !rows[0].Verified {
		t.Fatalf("rows=%+v", rows)
	}
	points := classesByDate(t, performanceOf(t, reader, septemberRange(15, 16)))
	if points["2026-09-15"].DayEvidence != string(dayUnknown) || points["2026-09-16"].DayEvidence != string(dayClosed) {
		t.Fatalf("a day whose close was still pending at its end is unknown: %+v", points)
	}
}

// TestRoundTripFillSessionMismatchMakesBothDaysUnknown: an exit filled in
// another session than its intent's cycle day is partial and both days are
// unknown.
func TestRoundTripFillSessionMismatchMakesBothDaysUnknown(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-15", septemberAt(15, 8, 40))
	lot := f.w.open("2026-09-15", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(15, 9, 0))
	f.w.rows(f.w.ledger.intentClose(fixtureCycle("2026-09-16"), lot, "session_end", septemberAt(15, 13, 0))...)
	f.w.rows(f.w.ledger.confirmClose(fixtureCycle("2026-09-16"), 23010, septemberAt(15, 13, 0).Add(30*time.Second), septemberAt(15, 13, 1)))
	f.w.completed("2026-09-15", septemberAt(15, 13, 46))
	f.w.completed("2026-09-16", septemberAt(16, 13, 46))
	reader := f.reader(septemberAt(17, 9, 0), ModePaper)
	rows := portfolioRows(tradesOf(t, reader, HistoryRequest{Range: HistoryRangeAll}).Trades)
	if len(rows) != 1 || rows[0].Verified || rows[0].Completeness != HistoryRecordPartial || !contains(rows[0].UnknownFields, "exit_trading_date.fill_session_mismatch") || rows[0].TradingDate != "2026-09-16" {
		t.Fatalf("rows=%+v", rows)
	}
	points := classesByDate(t, performanceOf(t, reader, septemberRange(15, 16)))
	for _, date := range []string{"2026-09-15", "2026-09-16"} {
		if point := points[date]; point.DayEvidence != string(dayUnknown) || valueOrEmpty(point.UnknownReason) != reasonExitConflict {
			t.Fatalf("%s: %+v", date, point)
		}
	}
}

// TestOpenLotAppearsInEveryLaterWindow: a multi-day lot opened 15 trading
// days ago is one open row in 7d, on each later day view, and not before it.
func TestOpenLotAppearsInEveryLaterWindow(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-01", septemberAt(1, 8, 40))
	f.w.open("2026-09-01", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(1, 9, 0))
	f.w.completed("2026-09-01", septemberAt(1, 13, 46))
	f.w.snapshot("2026-09-22", septemberAt(22, 9, 0), 0)
	reader := f.reader(septemberAt(22, 10, 0), ModePaper)
	rows := portfolioRows(tradesOf(t, reader, HistoryRequest{Range: HistoryRange7D}).Trades)
	if len(rows) != 1 || rows[0].Lifecycle != lifecycleOpen || rows[0].Verified || rows[0].ExitAt != nil || valueOrEmpty(rows[0].EntryTradingDate) != "2026-09-01" {
		t.Fatalf("7d rows=%+v", rows)
	}
	if before := portfolioRows(tradesOf(t, reader, HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-20", To: "2026-08-31"}).Trades); len(before) != 0 {
		t.Fatalf("a lot listed before its entry: %+v", before)
	}
	day, err := reader.HistoricalDay(context.Background(), "2026-09-10")
	if err != nil {
		t.Fatal(err)
	}
	if rows := portfolioRows(day.Trades.Trades); len(rows) != 1 || rows[0].Lifecycle != lifecycleOpen {
		t.Fatalf("day rows=%+v", day.Trades.Trades)
	}
}

// TestRoundTripPropertiesOnRandomHistories checks, on randomized production
// histories: one row per lot, the closed trips' net equals the final realized
// P&L minus revision 1's, the open rows are the final lots, and every exit
// day is its close intent's cycle day.
func TestRoundTripPropertiesOnRandomHistories(t *testing.T) {
	for seed := uint64(1); seed <= 120; seed++ {
		events, stats := fuzzLedgerHistory(t, seed)
		fold := foldEvents(events)
		view := projectLedgerView(fold, nil)
		if len(view.closed)+len(view.open) != stats.opens || len(view.closed) != stats.closes {
			t.Fatalf("seed %d: %d closed + %d open rows for %d opens and %d closes", seed, len(view.closed), len(view.open), stats.opens, stats.closes)
		}
		ids := map[string]bool{}
		net := 0.0
		for _, row := range append(append([]HistoricalTrade{}, view.closed...), view.open...) {
			if ids[row.ID] {
				t.Fatalf("seed %d: two rows for %s", seed, row.ID)
			}
			ids[row.ID] = true
			if row.Lifecycle == lifecycleClosed {
				net += *row.NetPNLTWD
			}
		}
		latest, _ := fold.latestState()
		if diff := net - (latest.State.RealizedPNLTWD - fold.rev1.realized); math.Abs(diff) > 1e-6 {
			t.Fatalf("seed %d: trips net %v, ledger realized %v", seed, net, latest.State.RealizedPNLTWD)
		}
		if len(view.open) != len(latest.State.Positions) {
			t.Fatalf("seed %d: %d open rows for %d lots", seed, len(view.open), len(latest.State.Positions))
		}
		for index, lot := range latest.State.Positions {
			if valueOrEmpty(view.open[index].PositionID) != lot.Risk.PositionID {
				t.Fatalf("seed %d: open row %d is not lot %s", seed, index, lot.Risk.PositionID)
			}
		}
		intents := map[int64]string{}
		lastIntent := ""
		for _, event := range events {
			if event.eventType != portfolioLedgerEventType {
				continue
			}
			var payload portfolioLedgerPayload
			if err := json.Unmarshal([]byte(event.payload), &payload); err != nil {
				t.Fatal(err)
			}
			switch payload.Reason {
			case "authorized_order_intent":
				lastIntent = payload.Transition.Intent.CycleID
			case "confirmed_close":
				intents[event.sequence] = portfolioCycleDate(lastIntent)
			}
		}
		for _, trip := range fold.trips {
			if trip.exitDay != intents[trip.closeSeq] {
				t.Fatalf("seed %d: trip closed at %d exits %s, intent day %s", seed, trip.closeSeq, trip.exitDay, intents[trip.closeSeq])
			}
		}
	}
}

// TestPNLKeepsV1MeaningOnNormalData: on the production-writer fixture the
// daily /pnl values equal the v1 per-date fold for every date with ledger
// rows (no late confirmation), and the v2 rules apply only where v1 guessed:
// a held book's mark that is not the last session's (polled until 10:00 on
// 2026-09-22 and read at 14:30: that day and the two later dates) is null
// with pnl.unrealized_mark.
func TestPNLKeepsV1MeaningOnNormalData(t *testing.T) {
	reader := historyEquivalenceReader(t, "full")
	snapshot, err := referenceSnapshot(reader, "")
	if err != nil {
		t.Fatal(err)
	}
	source := snapshot.source.(*referenceSource)
	compared, corrected := 0, 0
	for day := time.Date(2026, 9, 14, 0, 0, 0, 0, taipei); !day.After(time.Date(2026, 9, 24, 0, 0, 0, 0, taipei)); day = day.AddDate(0, 0, 1) {
		date := day.Format(time.DateOnly)
		v1 := referenceExtractAgentData(context.Background(), source.events, nil, date).portfolioPNL
		pnl, err := reader.PNL(context.Background(), date)
		if err != nil {
			t.Fatal(err)
		}
		if v1 == nil {
			if pnl.Source == "portfolio_ledger" {
				t.Fatalf("%s: Portfolio P&L without ledger rows", date)
			}
			continue
		}
		compared++
		cumulative, unrealized, todayNet := v1.cumulativeNet, v1.unrealized, v1.todayNet
		if !markValueKnown(markForDate(date, snapshot.currentDay, snapshot.now, snapshot.calendars, v1.lots, v1.pending, v1.account)) {
			if !contains(pnl.UnknownFields, "pnl.unrealized_mark") && !contains(pnl.UnknownFields, "pnl.pending_order") {
				t.Fatalf("%s: a mark v2 cannot show lacks its reason: %v", date, pnl.UnknownFields)
			}
			cumulative, unrealized, todayNet = nil, nil, nil
			corrected++
		}
		if !samePointer(pnl.CumulativePNLTWD, cumulative) || !samePointer(pnl.CurrentUnrealizedPNLTWD, unrealized) || *pnl.CumulativeRealizedPNLTWD != v1.cumulativeRealized || *pnl.CumulativeFeesTWD != v1.cumulativeFees {
			t.Fatalf("%s: cumulative %+v, v1 %+v", date, pnl, v1)
		}
		if v1.currentDayObserved && (!samePointer(pnl.TodayRealizedPNLTWD, float64Ptr(v1.todayRealized)) || !samePointer(pnl.TodayFeesTWD, float64Ptr(v1.todayFees)) || !samePointer(pnl.TodayNetPNLTWD, todayNet)) {
			t.Fatalf("%s: today %+v, v1 %+v", date, pnl, v1)
		}
	}
	if compared < 8 || corrected != 3 {
		t.Fatalf("compared %d dates, %d with a mark v2 cannot show (want 3)", compared, corrected)
	}
}

// TestPNLRefusesGuessedValues: a missing baseline, a stale mark and a pending
// order make the values null with the reason, never a zero.
func TestPNLRefusesGuessedValues(t *testing.T) {
	t.Run("ledger_starts_on_the_day", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-15", septemberAt(15, 8, 40))
		f.dayRound(15, 23000, 23050, true)
		pnl, err := f.reader(septemberAt(16, 9, 0), ModePaper).PNL(context.Background(), "2026-09-15")
		if err != nil || !samePointer(pnl.TodayNetPNLTWD, float64Ptr(340)) || pnl.EvidenceStatus != "observed" {
			t.Fatalf("pnl=%+v %v", pnl, err)
		}
	})
	t.Run("missing_baseline", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-16", septemberAt(15, 8, 40))
		f.w.snapshot("2026-09-15", septemberAt(15, 9, 0), 0)
		pnl, err := f.reader(septemberAt(17, 9, 0), ModePaper).PNL(context.Background(), "2026-09-15")
		if err != nil || pnl.TodayNetPNLTWD != nil || !contains(pnl.UnknownFields, "pnl.today_net_baseline") || pnl.CumulativePNLTWD == nil {
			t.Fatalf("pnl=%+v %v", pnl, err)
		}
	})
	t.Run("stale_mark", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-15", septemberAt(15, 8, 40))
		f.w.completed("2026-09-15", septemberAt(15, 13, 46))
		f.w.open("2026-09-16", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(16, 9, 0))
		reader := f.reader(septemberAt(16, 10, 0), ModePaper)
		pnl, err := reader.PNL(context.Background(), "2026-09-16")
		if err != nil || pnl.TodayNetPNLTWD != nil || pnl.CumulativePNLTWD != nil || pnl.CurrentUnrealizedPNLTWD != nil || !contains(pnl.UnknownFields, "pnl.unrealized_mark") {
			t.Fatalf("pnl=%+v %v", pnl, err)
		}
		performance := performanceOf(t, reader, septemberRange(15, 16))
		if performance.Metrics.CurrentUnrealizedPNLTWD != nil {
			t.Fatalf("performance showed a stale unrealized value: %+v", performance.Metrics)
		}
	})
	t.Run("pending_order", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-15", septemberAt(15, 8, 40))
		f.w.rows(f.w.ledger.intentOpen(fixtureCycle("2026-09-15"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23000}, septemberAt(15, 9, 0))...)
		pnl, err := f.reader(septemberAt(15, 14, 30), ModePaper).PNL(context.Background(), "2026-09-15")
		if err != nil || pnl.TodayNetPNLTWD != nil || pnl.CumulativePNLTWD != nil || !contains(pnl.UnknownFields, "pnl.pending_order") {
			t.Fatalf("pnl=%+v %v", pnl, err)
		}
	})
}
