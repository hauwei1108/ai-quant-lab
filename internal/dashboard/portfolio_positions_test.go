package dashboard

import (
	"context"
	"math"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func positionsOf(t *testing.T, reader *Reader) PortfolioPositionsResponse {
	t.Helper()
	value, err := reader.PortfolioPositions(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if value.SchemaVersion != SchemaVersion || value.Positions != nil && value.Status == positionsUnavailable {
		t.Fatalf("positions meta %+v", value)
	}
	return value
}

// TestPortfolioPositionsStatuses covers each status row: flat, holding with
// each account mark, a pending order, an untrusted ledger, no ledger and Live.
func TestPortfolioPositionsStatuses(t *testing.T) {
	t.Run("flat", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.dayRound(14, 23000, 23050, true)
		value := positionsOf(t, f.reader(septemberAt(14, 14, 30), ModePaper))
		if value.Status != positionsFlat || value.Positions == nil || len(value.Positions) != 0 || value.DataStatus != APIDataComplete {
			t.Fatalf("flat: %+v", value)
		}
		if value.Account.UnrealizedStatus != string(markZeroFlat) || value.Account.UnrealizedPNLTWD == nil || *value.Account.UnrealizedPNLTWD != 0 || *value.Account.RealizedPNLTWD != 340 || *value.Account.GrossContracts != 0 {
			t.Fatalf("flat account %+v", value.Account)
		}
		if value.Ledger.Integrity != "verified" || value.Ledger.Revision == nil || value.LastVerifiedState != nil || value.PendingOrder != nil {
			t.Fatalf("flat ledger %+v", value.Ledger)
		}
	})
	holding := func(t *testing.T, now time.Time) PortfolioPositionsResponse {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Short, 23000, septemberAt(14, 9, 0))
		f.w.snapshot("2026-09-14", septemberAt(14, 9, 30), 500)
		return positionsOf(t, f.reader(now, ModePaper))
	}
	t.Run("holding_known", func(t *testing.T) {
		value := holding(t, septemberAt(14, 9, 31))
		if value.Status != positionsHolding || value.DataStatus != APIDataComplete || len(value.Positions) != 1 {
			t.Fatalf("holding: %+v", value)
		}
		lot := value.Positions[0]
		if lot.Side != "short" || lot.Lane != "day" || *lot.Contract != "TMF202610" || lot.EntryPriceTWD != 23000 || lot.StopPriceTWD != 23038 || lot.PriceUnit != priceUnitIndexPoints || lot.Contracts != 1 || lot.ModelRoundTripCostTWD != 160 {
			t.Fatalf("lot fields %+v", lot)
		}
		if lot.UnrealizedStatus != string(markKnown) || lot.UnrealizedPNLTWD == nil || *lot.UnrealizedPNLTWD != 500 || valueOrEmpty(lot.UnrealizedBasis) != unrealizedSingleLot {
			t.Fatalf("lot mark %+v", lot)
		}
		if valueOrEmpty(lot.EntryTradingDate) != "2026-09-14" || lot.EntryRecordedAt == nil || lot.EntryAuthorizedAt == nil || !contains(lot.UnknownFields, "entry_at") {
			t.Fatalf("lot dates %+v", lot)
		}
		if value.Account.UnrealizedStatus != string(markKnown) || *value.Account.UnrealizedPNLTWD != 500 || *value.Account.VerifiedEquityTWD != 200500 || *value.Account.SnapshotAgeSeconds != 61 || *value.Account.GrossContracts != 1 {
			t.Fatalf("account %+v", value.Account)
		}
	})
	t.Run("holding_stale", func(t *testing.T) {
		value := holding(t, septemberAt(14, 9, 40))
		if value.Status != positionsHolding || value.DataStatus != APIDataPartial || value.Account.UnrealizedStatus != string(markStale) || value.Account.UnrealizedPNLTWD != nil || value.Positions[0].UnrealizedPNLTWD != nil {
			t.Fatalf("stale: %+v", value)
		}
	})
	t.Run("holding_last_session_mark", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Short, 23000, septemberAt(14, 9, 0))
		for minute := 1; minute <= 39; minute++ {
			f.w.snapshot("2026-09-14", septemberAt(14, 13, minute), 500)
		}
		value := positionsOf(t, f.reader(septemberAt(14, 14, 0), ModePaper))
		if value.Account.UnrealizedStatus != string(markLastSessionMark) || *value.Positions[0].UnrealizedPNLTWD != 500 || value.DataStatus != APIDataComplete {
			t.Fatalf("last session mark: %+v", value)
		}
	})
	t.Run("future_snapshot_is_unknown", func(t *testing.T) {
		// Read at 14:30 between sessions, the latest snapshot was captured at
		// 14:39:59: it measures no poll gap and is not the last session mark.
		value := holding(t, septemberAt(14, 14, 30))
		if value.Account.UnrealizedStatus != string(markStale) {
			t.Fatalf("the 09:30 snapshot read at 14:30: %s", value.Account.UnrealizedStatus)
		}
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Short, 23000, septemberAt(14, 9, 0))
		f.w.snapshot("2026-09-14", septemberAt(14, 14, 40), 500)
		future := positionsOf(t, f.reader(septemberAt(14, 14, 30), ModePaper))
		if future.Account.UnrealizedStatus != string(markUnknown) || future.Account.UnrealizedPNLTWD != nil || future.Positions[0].UnrealizedPNLTWD != nil || future.DataStatus != APIDataPartial {
			t.Fatalf("a snapshot from after now became %s: %+v", future.Account.UnrealizedStatus, future.Account)
		}
	})
	t.Run("stale_before_close_stays_stale_after_close", func(t *testing.T) {
		// The last snapshot is from 09:30: stale in the session, and still
		// stale after the close, as the equity route reports the same gap.
		for _, now := range []time.Time{septemberAt(14, 13, 30), septemberAt(14, 13, 46), septemberAt(14, 14, 30)} {
			f := newLedgerFixture(t)
			f.w.initial("2026-09-14", septemberAt(14, 8, 40))
			f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Short, 23000, septemberAt(14, 9, 0))
			f.w.snapshot("2026-09-14", septemberAt(14, 9, 30), 500)
			reader := f.reader(now, ModePaper)
			value := positionsOf(t, reader)
			if value.Account.UnrealizedStatus != string(markStale) || value.Account.UnrealizedPNLTWD != nil || value.Positions[0].UnrealizedPNLTWD != nil || value.DataStatus != APIDataPartial {
				t.Fatalf("%s: a stale mark became %s (%s): %+v", now.Format(time.TimeOnly), value.Account.UnrealizedStatus, value.DataStatus, value.Account)
			}
			equity := equityOf(t, reader, PortfolioEquityRequest{Range: HistoryRangeToday, MaxPoints: 500})
			if equity.Summary.EndStatus != equityEndStale || equity.DataStatus != APIDataPartial {
				t.Fatalf("%s: equity end %s (%s)", now.Format(time.TimeOnly), equity.Summary.EndStatus, equity.DataStatus)
			}
			performance := performanceOf(t, reader, septemberRange(14, 14))
			if performance.Metrics.CurrentUnrealizedPNLTWD != nil {
				t.Fatalf("%s: performance shows a stale mark as current: %v", now.Format(time.TimeOnly), *performance.Metrics.CurrentUnrealizedPNLTWD)
			}
		}
	})
	t.Run("two_lots_one_contract", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
		f.w.open("2026-09-14", multidaypaper.MultiDayLane, multidaypaper.Long, 23060, septemberAt(14, 10, 0))
		f.w.snapshot("2026-09-14", septemberAt(14, 10, 30), -90)
		value := positionsOf(t, f.reader(septemberAt(14, 10, 31), ModePaper))
		if value.Status != positionsHolding || len(value.Positions) != 2 || *value.Account.UnrealizedPNLTWD != -90 || *value.Account.GrossContracts != 2 {
			t.Fatalf("pair: %+v", value)
		}
		// m = 23030 + (-90 + 320) / 20 = 23041.5
		want := map[string]float64{"day": 255, "multi_day": -345}
		sum := 0.0
		for _, lot := range value.Positions {
			if lot.UnrealizedPNLTWD == nil || math.Abs(*lot.UnrealizedPNLTWD-want[lot.Lane]) > 1e-9 || valueOrEmpty(lot.UnrealizedBasis) != unrealizedSharedMark {
				t.Fatalf("pair lot %+v", lot)
			}
			sum += *lot.UnrealizedPNLTWD
		}
		if math.Abs(sum+90) > 1e-9 {
			t.Fatalf("pair sum %v", sum)
		}
	})
	t.Run("pending_order", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.rows(f.w.ledger.intentOpen(fixtureCycle("2026-09-14"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23000}, septemberAt(14, 9, 0))...)
		value := positionsOf(t, f.reader(septemberAt(14, 9, 1), ModePaper))
		if value.Status != positionsUnknown || !contains(value.StatusReasons, reasonPositionsPending) || value.Positions == nil || len(value.Positions) != 0 || value.DataStatus != APIDataPartial {
			t.Fatalf("pending: %+v", value)
		}
		if value.PendingOrder == nil || value.PendingOrder.PositionEffect != "Open" || value.PendingOrder.Lane != "day" || value.Account.UnrealizedStatus != string(markUnknown) || value.Account.UnrealizedPNLTWD != nil {
			t.Fatalf("pending order %+v account %+v", value.PendingOrder, value.Account)
		}
	})
	t.Run("untrusted", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.dayRound(14, 23000, 23050, true)
		f.w.snapshot("2026-09-15", septemberAt(15, 9, 0), 0)
		f.w.forgeLedgerRow(septemberAt(15, 9, 0), eventForge{payload: forgeRealized})
		value := positionsOf(t, f.reader(septemberAt(15, 9, 1), ModePaper))
		if value.Status != positionsUnknown || !contains(value.StatusReasons, reasonLedgerUntrusted) || value.Positions != nil || value.DataStatus != APIDataUnknown {
			t.Fatalf("untrusted: %+v", value)
		}
		if value.LastVerifiedState == nil || value.LastVerifiedState.LotCount != 0 || value.LastVerifiedState.PendingOrder || value.Ledger.Integrity != "untrusted" || value.Ledger.UntrustedFromSequence == nil || valueOrEmpty(value.Ledger.UntrustedReason) != ledgerFailStateMismatch {
			t.Fatalf("untrusted ledger %+v %+v", value.LastVerifiedState, value.Ledger)
		}
		if value.Account.RealizedPNLTWD != nil || value.Account.UnrealizedPNLTWD != nil || !contains(value.UnknownFields, "positions") {
			t.Fatalf("untrusted account %+v", value.Account)
		}
	})
	t.Run("no_ledger_and_live", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.agentState("agent-paper-20260915", "agent_waiting_entry", map[string]any{}, septemberAt(15, 9, 0))
		value := positionsOf(t, f.reader(septemberAt(15, 9, 1), ModePaper))
		if value.Status != positionsUnavailable || !contains(value.StatusReasons, reasonLedgerUnavailable) || value.Positions != nil || value.DataStatus != APIDataUnavailable || value.Ledger.Integrity != "unavailable" {
			t.Fatalf("no ledger: %+v", value)
		}
		live := positionsOf(t, f.reader(septemberAt(15, 9, 1), ModeLive))
		if live.Status != positionsUnavailable || !contains(live.StatusReasons, reasonModeHasNoLedger) || live.Positions != nil || live.DataStatus != APIDataUnavailable {
			t.Fatalf("live: %+v", live)
		}
	})
}

// TestPortfolioPositionsNonPortfolioSources: a Trial context or a Paper day
// session today makes the book unknown, with the confirmed lots listed.
func TestPortfolioPositionsNonPortfolioSources(t *testing.T) {
	setup := func(t *testing.T) *ledgerFixture {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.dayRound(14, 23000, 23050, true)
		return f
	}
	t.Run("trial_context", func(t *testing.T) {
		f := setup(t)
		reader := f.reader(septemberAt(15, 9, 0), ModePaper)
		if err := os.WriteFile(filepath.Join(filepath.Dir(f.runtimePath), trialContextName), []byte(`{"trial_date":"2026-09-15","expires_at":"2026-09-30T00:00:00+08:00"}`), 0o600); err != nil {
			t.Fatal(err)
		}
		value := positionsOf(t, reader)
		if value.Status != positionsUnknown || !contains(value.StatusReasons, reasonNonPortfolioSource) || value.Positions == nil || len(value.Positions) != 0 || value.DataStatus != APIDataPartial {
			t.Fatalf("trial: %+v", value)
		}
	})
	t.Run("paper_day_session", func(t *testing.T) {
		f := setup(t)
		f.w.operation("2026-09-15", "paper-day-20260915", paperDaySessionStage, "started", septemberAt(15, 8, 50), map[string]any{})
		value := positionsOf(t, f.reader(septemberAt(15, 9, 0), ModePaper))
		if value.Status != positionsUnknown || !contains(value.StatusReasons, reasonNonPortfolioSource) {
			t.Fatalf("paper day session: %+v", value)
		}
	})
	// The daily read selects the date's rows by trading_date; a session row
	// whose trading_date cannot be read is found by its occurred_at, and one
	// that cannot be placed at all makes every day's book unknown.
	for name, raw := range map[string]string{
		"paper_day_session_unparsable_date": `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','not-a-date','paper-day-20260915','runtime','paper-day.session','started','2026-09-15T08:50:00+08:00',0,0,'{}')`,
		"paper_day_session_unplaceable":     `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','2026-02-30','paper-day-x','runtime','paper-day.session','started','yesterday',0,0,'{}')`,
	} {
		t.Run(name, func(t *testing.T) {
			f := setup(t)
			reader := f.reader(septemberAt(15, 9, 0), ModePaper)
			execOperationLog(t, f.operationLog, raw)
			value := positionsOf(t, reader)
			if value.Status != positionsUnknown || !contains(value.StatusReasons, reasonNonPortfolioSource) || !contains(value.UnknownFields, "positions.non_portfolio_activity") {
				t.Fatalf("%s: status %s reasons %v", name, value.Status, value.StatusReasons)
			}
		})
	}
	t.Run("paper_day_session_unparsable_date_on_another_day", func(t *testing.T) {
		f := setup(t)
		reader := f.reader(septemberAt(15, 9, 0), ModePaper)
		execOperationLog(t, f.operationLog, `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','not-a-date','paper-day-20260914','runtime','paper-day.session','started','2026-09-14T08:50:00+08:00',0,0,'{}')`)
		if value := positionsOf(t, reader); value.Status != positionsFlat {
			t.Fatalf("a session of another day blocked today's book: status %s reasons %v", value.Status, value.StatusReasons)
		}
	})
}

// TestPerLotUnrealized: one lot takes the account value, lots of one contract
// and side share a solved mark, and anything else is not determined.
func TestPerLotUnrealized(t *testing.T) {
	lot := func(lane multidaypaper.Lane, side multidaypaper.Side, contract string, entry float64) multidaypaper.FilledPosition {
		return multidaypaper.FilledPosition{Risk: multidaypaper.Position{Lane: lane, Side: side, ContractID: contract, Contracts: 1}, EntryPricePoints: entry, CostsTWD: 160}
	}
	if _, _, ok := perLotUnrealized([]multidaypaper.FilledPosition{lot(multidaypaper.DayLane, multidaypaper.Long, "TMF202610", 23000)}, nil); ok {
		t.Fatal("an unknown account value must not split")
	}
	values, basis, ok := perLotUnrealized([]multidaypaper.FilledPosition{lot(multidaypaper.DayLane, multidaypaper.Long, "TMF202610", 23000)}, float64Ptr(-120))
	if !ok || basis != unrealizedSingleLot || values[0] != -120 {
		t.Fatalf("single %v %s", values, basis)
	}
	shorts := []multidaypaper.FilledPosition{lot(multidaypaper.DayLane, multidaypaper.Short, "TMF202610", 23000), lot(multidaypaper.MultiDayLane, multidaypaper.Short, "TMF202610", 23100)}
	values, basis, ok = perLotUnrealized(shorts, float64Ptr(680))
	// m = 23050 + (680 + 320) / (10 * -1 * 2) = 23000; values 0*10-160 and 100*10-160.
	if !ok || basis != unrealizedSharedMark || math.Abs(values[0]+160) > 1e-9 || math.Abs(values[1]-840) > 1e-9 {
		t.Fatalf("shorts %v", values)
	}
	for name, lots := range map[string][]multidaypaper.FilledPosition{
		"hedge":          {lot(multidaypaper.DayLane, multidaypaper.Long, "TMF202610", 23000), lot(multidaypaper.MultiDayLane, multidaypaper.Short, "TMF202610", 23100)},
		"two_contracts":  {lot(multidaypaper.DayLane, multidaypaper.Long, "TMF202610", 23000), lot(multidaypaper.MultiDayLane, multidaypaper.Long, "TMF202611", 23100)},
		"empty_contract": {lot(multidaypaper.DayLane, multidaypaper.Long, "", 23000), lot(multidaypaper.MultiDayLane, multidaypaper.Long, "", 23100)},
	} {
		if _, _, ok := perLotUnrealized(lots, float64Ptr(100)); ok {
			t.Fatalf("%s must not be solved", name)
		}
	}
	rows := portfolioLots(emptyLedgerFold(), []multidaypaper.FilledPosition{lot(multidaypaper.DayLane, multidaypaper.Long, "TMF202610", 23000), lot(multidaypaper.MultiDayLane, multidaypaper.Short, "TMF202611", 23100)}, markKnown, float64Ptr(100))
	for _, row := range rows {
		if row.UnrealizedPNLTWD != nil || !contains(row.UnknownFields, unknownPerLotMarkNotSaved) || row.UnrealizedStatus != string(markKnown) {
			t.Fatalf("hedge row %+v", row)
		}
	}
}

// TestDailyPositionWithholdsStaleMark: the daily position views (/today,
// /position and /history/day, whose session panel the home page reads) show
// the Portfolio book's unrealized P&L only when its account mark is known
// (mark_status.go), as /api/portfolio/positions and /pnl do. A 09:30 snapshot
// read at 13:30, 13:46 or 14:30 is stale: the value is null, the position is
// not verified, position.unrealized_mark is unknown and as_of is the
// snapshot's capture time, never the time of a later ledger row.
func TestDailyPositionWithholdsStaleMark(t *testing.T) {
	type view struct {
		name     string
		position PositionView
		unknown  []string
	}
	views := func(t *testing.T, now time.Time) []view {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.w.open("2026-09-14", multidaypaper.DayLane, multidaypaper.Short, 23000, septemberAt(14, 9, 0))
		f.w.snapshot("2026-09-14", septemberAt(14, 9, 30), 500)
		reader := f.reader(now, ModePaper)
		ctx := context.Background()
		today, err := reader.Today(ctx, "2026-09-14")
		if err != nil {
			t.Fatal(err)
		}
		position, err := reader.Position(ctx, "2026-09-14")
		if err != nil {
			t.Fatal(err)
		}
		day, err := reader.HistoricalDay(ctx, "2026-09-14")
		if err != nil {
			t.Fatal(err)
		}
		return []view{
			{"/today", today.Position, today.UnknownFields},
			{"/position", position.Position, position.UnknownFields},
			{"/history/day position", day.Position.Position, day.Position.UnknownFields},
			{"/history/day today", day.Today.Position, day.Today.UnknownFields},
			{"/history/day session", day.Session.Position, day.Session.UnknownFields},
		}
	}
	// The fixture writer captures a snapshot one second before its row.
	captured := septemberAt(14, 9, 30).Add(-time.Second)
	num := func(value *float64) any {
		if value == nil {
			return nil
		}
		return *value
	}
	for _, now := range []time.Time{septemberAt(14, 13, 30), septemberAt(14, 13, 46), septemberAt(14, 14, 30)} {
		for _, v := range views(t, now) {
			if v.position.Contracts == nil || *v.position.Contracts != 1 {
				t.Fatalf("%s at %s: the held lot is not listed: %+v", v.name, now.Format(time.TimeOnly), v.position)
			}
			if v.position.UnrealizedPNLTWD != nil || v.position.Verified || !contains(v.unknown, "position.unrealized_mark") || !contains(v.unknown, "position.unrealized_pnl_twd") {
				t.Fatalf("%s at %s: a stale mark is shown: unrealized=%v verified=%v unknown=%v", v.name, now.Format(time.TimeOnly), num(v.position.UnrealizedPNLTWD), v.position.Verified, v.unknown)
			}
			if v.position.AsOf == nil || !v.position.AsOf.Equal(captured) {
				t.Fatalf("%s at %s: as_of %v, want the snapshot's capture time %s", v.name, now.Format(time.TimeOnly), v.position.AsOf, captured)
			}
		}
	}
	for _, v := range views(t, septemberAt(14, 9, 31)) {
		if v.position.UnrealizedPNLTWD == nil || *v.position.UnrealizedPNLTWD != 500 || !v.position.Verified || contains(v.unknown, "position.unrealized_mark") || v.position.AsOf == nil || !v.position.AsOf.Equal(captured) {
			t.Fatalf("%s: a fresh mark is withheld: unrealized=%v verified=%v as_of=%v unknown=%v", v.name, num(v.position.UnrealizedPNLTWD), v.position.Verified, v.position.AsOf, v.unknown)
		}
	}
}
