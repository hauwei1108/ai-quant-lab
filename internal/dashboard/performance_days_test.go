package dashboard

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// ledgerFixture is a Runtime store whose Portfolio ledger rows come from the
// production writer, chained like the store's own rows, with an Operation
// Log beside it.
type ledgerFixture struct {
	t                         *testing.T
	w                         *equivalenceWriter
	root                      string
	runtimePath, operationLog string
}

func newLedgerFixture(t *testing.T) *ledgerFixture {
	t.Helper()
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	return &ledgerFixture{t: t, w: newEquivalenceWriter(t, root), root: root, runtimePath: newCanonicalRuntimeDB(t), operationLog: filepath.Join(t.TempDir(), "operation-log.sqlite3")}
}

// reader writes the queued rows and opens a Reader at now.
func (f *ledgerFixture) reader(now time.Time, mode Mode) *Reader {
	f.t.Helper()
	f.w.write(f.runtimePath, f.operationLog)
	f.w.flushed()
	reader, err := Open(context.Background(), Config{Mode: mode, RuntimeDBPath: f.runtimePath, OperationLogDBPath: f.operationLog, RepositoryRoot: f.root, Now: func() time.Time { return now }})
	if err != nil {
		f.t.Fatal(err)
	}
	f.t.Cleanup(func() { reader.Close() })
	return reader
}

func septemberAt(day, hour, minute int) time.Time { return equivalenceAt(day, hour, minute) }

// dayRound writes a day-lane round trip on date (a September trading day)
// and, when marked, its end-of-day marker.
func (f *ledgerFixture) dayRound(day int, entry, exit float64, marked bool) {
	date := septemberAt(day, 0, 0).Format(time.DateOnly)
	lot := f.w.open(date, multidaypaper.DayLane, multidaypaper.Long, entry, septemberAt(day, 9, 0))
	f.w.close(date, lot, exit, septemberAt(day, 13, 40))
	if marked {
		f.w.completed(date, septemberAt(day, 13, 46))
	}
}

func classesByDate(t *testing.T, performance HistoricalPerformanceResponse) map[string]PerformancePoint {
	t.Helper()
	result := map[string]PerformancePoint{}
	for _, point := range performance.Daily {
		result[point.TradingDate] = point
	}
	return result
}

func performanceOf(t *testing.T, reader *Reader, request HistoryRequest) HistoricalPerformanceResponse {
	t.Helper()
	value, err := reader.HistoricalPerformance(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	return value
}

func septemberRange(from, to int) HistoryRequest {
	return HistoryRequest{Range: HistoryRangeCustom, From: septemberAt(from, 0, 0).Format(time.DateOnly), To: septemberAt(to, 0, 0).Format(time.DateOnly)}
}

// TestPerformanceDayClassesFollowOwnerRules covers every day class on one
// history: pre-ledger days with and without evidence, closed, idle_flat,
// proven_without_marker, day_not_closed (a pending order at the end of the
// day), the cascade after it, in_progress and future.
func TestPerformanceDayClassesFollowOwnerRules(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.agentState("agent-paper-20260910", "agent_entry_reconciled", map[string]any{"client_order_id": "legacy-entry", "state": "filled", "side": "Buy"}, septemberAt(10, 9, 0))
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.dayRound(14, 23000, 23050, true)
	// 09-15: no rows at all (idle_flat).
	// 09-16: rows, flat at the end, no marker (proven_without_marker).
	f.dayRound(16, 23000, 22980, false)
	// 09-17: a day open intent still pending at the end (day_not_closed).
	f.w.rows(f.w.ledger.intentOpen(fixtureCycle("2026-09-17"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23000}, septemberAt(17, 13, 30))...)
	f.w.rows(f.w.ledger.cancel(fixtureCycle("2026-09-18"), septemberAt(18, 8, 50), false))
	// 09-18: closed after the cascade started.
	f.dayRound(18, 23000, 23100, true)
	// 09-21: the current cycle day, in progress.
	f.w.snapshot("2026-09-21", septemberAt(21, 9, 0), 0)
	reader := f.reader(septemberAt(21, 10, 0), ModePaper)
	performance := performanceOf(t, reader, septemberRange(9, 23))
	points := classesByDate(t, performance)
	want := map[string]struct {
		evidence dayEvidence
		reason   string
		status   APIDataStatus
		net      *float64
		cum      *float64
	}{
		"2026-09-09": {dayPreLedger, "", APIDataEmpty, nil, nil},
		"2026-09-10": {dayPreLedger, "", APIDataUnavailable, nil, nil},
		"2026-09-11": {dayPreLedger, "", APIDataEmpty, nil, nil},
		"2026-09-14": {dayClosed, "", APIDataComplete, float64Ptr(340), float64Ptr(340)},
		"2026-09-15": {dayIdleFlat, "", APIDataComplete, float64Ptr(0), float64Ptr(340)},
		"2026-09-16": {dayProvenWithoutMarker, "", APIDataComplete, float64Ptr(-360), float64Ptr(-20)},
		"2026-09-17": {dayUnknown, reasonDayNotClosed, APIDataUnknown, nil, nil},
		"2026-09-18": {dayClosed, "", APIDataPartial, float64Ptr(840), nil},
		"2026-09-21": {dayInProgress, "", APIDataPartial, nil, nil},
		"2026-09-22": {dayFuture, "", APIDataEmpty, nil, nil},
		"2026-09-23": {dayFuture, "", APIDataEmpty, nil, nil},
	}
	if len(points) != len(want) {
		t.Fatalf("listed %d trading days, want %d: %+v", len(points), len(want), performance.Daily)
	}
	for date, expected := range want {
		point := points[date]
		if point.DayEvidence != string(expected.evidence) || valueOrEmpty(point.UnknownReason) != expected.reason || point.DataStatus != expected.status || !samePointer(point.NetRealizedPNLTWD, expected.net) || !samePointer(point.CumulativeNetRealizedPNLTWD, expected.cum) {
			t.Fatalf("%s: %+v (net %v cum %v), want %+v", date, point, deref(point.NetRealizedPNLTWD), deref(point.CumulativeNetRealizedPNLTWD), expected)
		}
	}
	metrics := performance.Metrics
	if performance.DataStatus != APIDataPartial || len(performance.MissingDates) != 1 || performance.MissingDates[0] != "2026-09-17" {
		t.Fatalf("status %s missing %v", performance.DataStatus, performance.MissingDates)
	}
	if valueOrEmpty(metrics.KnownThroughTradingDate) != "2026-09-16" || valueOrEmpty(metrics.FirstUnknownTradingDate) != "2026-09-17" || metrics.NetRealizedPNLTWD == nil || *metrics.NetRealizedPNLTWD != -20 || metrics.VerifiedTrades == nil || *metrics.VerifiedTrades != 2 {
		t.Fatalf("metrics=%+v", metrics)
	}
	if metrics.PreLedgerTradesExcluded == nil || *metrics.PreLedgerTradesExcluded != 1 || !contains(performance.UnknownFields, "performance.pre_ledger_trades_excluded") {
		t.Fatalf("the legacy trade before the ledger was not reported as excluded: %+v %v", metrics, performance.UnknownFields)
	}
	// A window after the unknown day starts its own walk.
	later := performanceOf(t, reader, septemberRange(18, 21))
	if point := classesByDate(t, later)["2026-09-18"]; point.DataStatus != APIDataComplete || !samePointer(point.CumulativeNetRealizedPNLTWD, float64Ptr(840)) || later.DataStatus != APIDataComplete {
		t.Fatalf("later window %+v status %s", point, later.DataStatus)
	}
	// Only pre-ledger days, without trades: empty, not partial.
	if before := performanceOf(t, reader, septemberRange(7, 9)); before.DataStatus != APIDataEmpty || before.Metrics.KnownThroughTradingDate != nil {
		t.Fatalf("pre-ledger window status %s", before.DataStatus)
	}
}

func samePointer(left, right *float64) bool {
	if left == nil || right == nil {
		return left == nil && right == nil
	}
	return *left == *right
}

func deref(value *float64) any {
	if value == nil {
		return nil
	}
	return *value
}

// TestPerformanceOwnerConditionsEachFailAlone: a day without the closing
// marker is UNKNOWN as soon as one Owner condition fails.
func TestPerformanceOwnerConditionsEachFailAlone(t *testing.T) {
	base := func(f *ledgerFixture) {
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		f.dayRound(14, 23000, 23050, true)
	}
	cases := map[string]struct {
		build   func(*ledgerFixture)
		now     time.Time
		day     string
		want    dayEvidence
		reason  string
		session bool
		// raw is an Operation Log row written as is, which classify rejects.
		raw string
	}{
		"all_hold": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayIdleFlat},
		"day_lot_at_end": {build: func(f *ledgerFixture) {
			lot := f.w.open("2026-09-15", multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(15, 9, 0))
			f.w.close("2026-09-16", lot, 23010, septemberAt(16, 9, 0))
			f.w.completed("2026-09-16", septemberAt(16, 13, 46))
		}, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonDayNotClosed},
		"no_later_cycle":  {build: func(*ledgerFixture) {}, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonDayNotClosed},
		"before_deadline": {build: func(f *ledgerFixture) { f.w.snapshot("2026-09-16", septemberAt(15, 15, 30), 0) }, now: septemberAt(15, 14, 30), day: "2026-09-15", want: dayInProgress},
		"day_session_row": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading, session: true},
		"agent_fill": {build: func(f *ledgerFixture) {
			f.dayRound(16, 23000, 23010, true)
			f.w.agentState("agent-paper-20260915", "agent_entry_reconciled", map[string]any{"client_order_id": "trial-entry", "state": "filled", "side": "Buy"}, septemberAt(15, 9, 0))
		}, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading},
		// A session row whose details or time cannot be read still shows a
		// Paper day session ran.
		"malformed_session_details": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','2026-09-15','paper-day-20260915','runtime','paper-day.session','succeeded','2026-09-15T09:00:00+08:00',0,0,'{')`},
		"malformed_session_time": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','2026-09-15','paper-day-20260915','runtime','paper-day.session','succeeded','yesterday',0,0,'{}')`},
		// A session row whose trading_date cannot be read counts for the
		// cycle day of its occurred_at; one that cannot be placed at all
		// leaves every day unknown.
		"unparsable_session_date": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','not-a-date','paper-day-20260915','runtime','paper-day.session','succeeded','2026-09-15T08:50:00+08:00',0,0,'{}')`},
		"session_date_with_space": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','2026-09-15 ','paper-day-20260915','runtime','paper-day.session','succeeded','2026-09-16T08:50:00+08:00',0,0,'{}')`},
		"unplaceable_session": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayUnknown, reason: reasonNonPortfolioTrading,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','2026-13-01','paper-day-x','runtime','paper-day.session','succeeded','yesterday',0,0,'{}')`},
		"unparsable_session_date_on_another_day": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayIdleFlat,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-session','paper','not-a-date','paper-day-20260916','runtime','paper-day.session','succeeded','2026-09-16T08:50:00+08:00',0,0,'{}')`},
		// A malformed row of another stage is no session evidence.
		"malformed_other_row": {build: func(f *ledgerFixture) { f.dayRound(16, 23000, 23010, true) }, now: septemberAt(17, 9, 0), day: "2026-09-15", want: dayIdleFlat,
			raw: `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('bad-tick','paper','2026-09-15','agent-paper-20260915','runtime','paper-portfolio.poll-risk','succeeded','2026-09-15T09:00:00+08:00',0,0,'{')`},
	}
	for name, test := range cases {
		t.Run(name, func(t *testing.T) {
			f := newLedgerFixture(t)
			base(f)
			test.build(f)
			if test.session {
				f.w.operation("2026-09-15", "paper-day-20260915", paperDaySessionStage, "succeeded", septemberAt(15, 9, 0), map[string]any{})
			}
			if test.raw != "" {
				f.w.write(f.runtimePath, f.operationLog)
				f.w.flushed()
				execOperationLog(t, f.operationLog, test.raw)
			}
			reader := f.reader(test.now, ModePaper)
			point := classesByDate(t, performanceOf(t, reader, septemberRange(14, 15)))[test.day]
			if point.DayEvidence != string(test.want) || valueOrEmpty(point.UnknownReason) != test.reason {
				t.Fatalf("%s: %s %s", test.day, point.DayEvidence, valueOrEmpty(point.UnknownReason))
			}
			// The day route reads the date's rows itself (dailySource).
			day, err := reader.HistoricalDay(context.Background(), test.day)
			if err != nil {
				t.Fatal(err)
			}
			if want := pointDataStatus(dayClass{evidence: test.want, reason: test.reason}, false); day.DataStatus != want || day.DataMessage != dayMessage(dayClass{evidence: test.want, reason: test.reason}) {
				t.Fatalf("%s day route: %s %q, want %s", test.day, day.DataStatus, day.DataMessage, want)
			}
		})
	}
}

// TestPerformanceTrialContextBlocksIdleDay: an active Trial context for the
// day keeps it unknown; an expired one does not, and an undecodable file
// blocks only the current cycle day.
func TestPerformanceTrialContextBlocksIdleDay(t *testing.T) {
	for name, test := range map[string]struct {
		content string
		want    dayEvidence
	}{
		"active":      {`{"trial_date":"2026-09-15","expires_at":"2026-09-30T00:00:00+08:00"}`, dayUnknown},
		"expired":     {`{"trial_date":"2026-09-15","expires_at":"2026-09-15T14:00:00+08:00"}`, dayIdleFlat},
		"other_day":   {`{"trial_date":"2026-09-16","expires_at":"2026-09-30T00:00:00+08:00"}`, dayIdleFlat},
		"undecodable": {`{`, dayIdleFlat},
	} {
		t.Run(name, func(t *testing.T) {
			f := newLedgerFixture(t)
			f.w.initial("2026-09-14", septemberAt(14, 8, 40))
			f.dayRound(14, 23000, 23050, true)
			f.dayRound(16, 23000, 23010, true)
			reader := f.reader(septemberAt(17, 9, 0), ModePaper)
			if err := os.WriteFile(filepath.Join(filepath.Dir(f.runtimePath), trialContextName), []byte(test.content), 0o600); err != nil {
				t.Fatal(err)
			}
			point := classesByDate(t, performanceOf(t, reader, septemberRange(14, 15)))["2026-09-15"]
			if point.DayEvidence != string(test.want) {
				t.Fatalf("%s: %s", name, point.DayEvidence)
			}
		})
	}
	state := trialContextState{present: true, undecodable: true}
	if !state.activeOn("2026-09-17", "2026-09-17", septemberAt(17, 9, 0)) || state.activeOn("2026-09-15", "2026-09-17", septemberAt(17, 9, 0)) {
		t.Fatal("an undecodable Trial context must block only the current cycle day")
	}
}

// TestPerformanceWithoutTrustedLedger: no ledger, Live and an untrusted first
// row never become zero or flat.
func TestPerformanceWithoutTrustedLedger(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.agentState("agent-paper-20260915", "agent_waiting_entry", map[string]any{}, septemberAt(15, 9, 0))
	reader := f.reader(septemberAt(17, 9, 0), ModePaper)
	performance := performanceOf(t, reader, septemberRange(14, 16))
	for _, point := range performance.Daily {
		if point.DayEvidence != string(dayUnknown) || valueOrEmpty(point.UnknownReason) != reasonLedgerUnavailable || point.NetRealizedPNLTWD != nil {
			t.Fatalf("no ledger: %+v", point)
		}
	}
	if performance.DataStatus != APIDataPartial || performance.Metrics.NetRealizedPNLTWD != nil || performance.Integrity.Ledger != "unavailable" {
		t.Fatalf("no ledger: %s %+v %+v", performance.DataStatus, performance.Metrics, performance.Integrity)
	}
	live := f.reader(septemberAt(17, 9, 0), ModeLive)
	performance = performanceOf(t, live, septemberRange(14, 16))
	if performance.DataStatus != APIDataUnavailable || performance.Metrics.NonPortfolioTradesExcluded != nil || len(performance.MissingDates) != 0 {
		t.Fatalf("live: %s %+v", performance.DataStatus, performance.Metrics)
	}
	for _, point := range performance.Daily {
		if point.DataStatus != APIDataUnavailable || valueOrEmpty(point.UnknownReason) != reasonModeHasNoLedger {
			t.Fatalf("live point %+v", point)
		}
	}
	untrusted := newLedgerFixture(t)
	untrusted.w.initial("2026-09-14", septemberAt(14, 8, 40))
	untrusted.dayRound(14, 23000, 23050, true)
	untrusted.w.forgeLedgerRow(septemberAt(14, 8, 40), eventForge{brokenHash: true})
	reader = untrusted.reader(septemberAt(17, 9, 0), ModePaper)
	performance = performanceOf(t, reader, septemberRange(14, 16))
	for _, point := range performance.Daily {
		if point.DayEvidence != string(dayUnknown) || valueOrEmpty(point.UnknownReason) != reasonLedgerUntrusted {
			t.Fatalf("untrusted: %+v", point)
		}
	}
	if performance.Integrity.Ledger != "untrusted" || performance.Integrity.UntrustedFromSequence == nil {
		t.Fatalf("untrusted integrity %+v", performance.Integrity)
	}
}

// TestPerformanceListsCalendarYearsOnly: at 2026-12-31 15:30 the cycle day is
// in 2027, which no calendar resolves, so the server default is the civil
// date and says so; in 2027 every weekday is unknown (calendar_unavailable).
func TestPerformanceListsCalendarYearsOnly(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.dayRound(14, 23000, 23050, true)
	reader := f.reader(time.Date(2026, 12, 31, 15, 30, 0, 0, taipei), ModePaper)
	positions, err := reader.PortfolioPositions(context.Background())
	if err != nil || !contains(positions.UnknownFields, "trading_date.calendar_unavailable") {
		t.Fatalf("positions %+v %v", positions.APIMeta, err)
	}
	if day, err := reader.HistoricalDay(context.Background(), ""); err != nil || day.TradingDate != "2026-12-31" {
		t.Fatalf("day %+v %v", day.ResponseMeta, err)
	}
	if !contains(performanceOf(t, reader, HistoryRequest{Range: HistoryRange7D}).UnknownFields, "trading_date.calendar_unavailable") {
		t.Fatal("a named range anchored without a calendar must say so")
	}
	if !mustTrading(t, reader, "2026-12-31") {
		t.Fatal("2026-12-31 is a trading day")
	}
	reader = f.reader(time.Date(2027, 1, 5, 10, 0, 0, 0, taipei), ModePaper)
	performance := performanceOf(t, reader, HistoryRequest{Range: HistoryRangeCustom, From: "2026-12-30", To: "2027-01-06"})
	points := classesByDate(t, performance)
	if len(points) != 6 {
		t.Fatalf("days %+v", performance.Daily)
	}
	for _, date := range []string{"2027-01-01", "2027-01-04", "2027-01-05"} {
		if point := points[date]; point.DayEvidence != string(dayUnknown) || valueOrEmpty(point.UnknownReason) != reasonCalendarUnavailable {
			t.Fatalf("%s: %+v", date, point)
		}
	}
	if point := points["2027-01-06"]; point.DayEvidence != string(dayFuture) {
		t.Fatalf("2027-01-06: %+v", point)
	}
}

func mustTrading(t *testing.T, reader *Reader, date string) bool {
	t.Helper()
	open, err := reader.calendars.isTradingDate(date)
	if err != nil {
		t.Fatal(err)
	}
	return open
}

// TestPerformanceExcludesNonPortfolioTrades: an audited trade on a ledger
// day is excluded from performance, counted, and makes the response partial.
func TestPerformanceExcludesNonPortfolioTrades(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-08-25", time.Date(2026, 8, 25, 8, 40, 0, 0, taipei))
	insertRuntimeAuditRecords(t, f.runtimePath, validAuditRecords(t))
	reader := f.reader(time.Date(2026, 8, 28, 9, 0, 0, 0, taipei), ModePaper)
	performance := performanceOf(t, reader, HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-25", To: "2026-08-27"})
	if performance.Metrics.NonPortfolioTradesExcluded == nil || *performance.Metrics.NonPortfolioTradesExcluded != 1 || performance.DataStatus != APIDataPartial || !contains(performance.UnknownFields, "performance.non_portfolio_trades_excluded") {
		t.Fatalf("metrics %+v status %s unknown %v", performance.Metrics, performance.DataStatus, performance.UnknownFields)
	}
	if point := classesByDate(t, performance)["2026-08-26"]; point.DayEvidence != string(dayUnknown) {
		t.Fatalf("a day with an audited trade became %s", point.DayEvidence)
	}
}

// TestIdleDayWhileHoldingMultiDayLot: Owner condition 1 checks only the day
// lane, so a day without rows while a multi-day lot is held is idle_flat; its
// message must not claim the book had no position.
func TestIdleDayWhileHoldingMultiDayLot(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	lot := f.w.open("2026-09-14", multidaypaper.MultiDayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	f.w.completed("2026-09-14", septemberAt(14, 13, 46))
	// 09-15: no rows while the lot is held.
	f.w.close("2026-09-16", lot, 23010, septemberAt(16, 9, 0))
	f.w.completed("2026-09-16", septemberAt(16, 13, 46))
	reader := f.reader(septemberAt(17, 9, 0), ModePaper)
	point := classesByDate(t, performanceOf(t, reader, septemberRange(14, 16)))["2026-09-15"]
	if point.DayEvidence != string(dayIdleFlat) || !samePointer(point.NetRealizedPNLTWD, float64Ptr(0)) {
		t.Fatalf("09-15: %+v", point)
	}
	day, err := reader.HistoricalDay(context.Background(), "2026-09-15")
	if err != nil {
		t.Fatal(err)
	}
	for _, message := range []string{day.DataMessage, dayMessage(dayClass{evidence: dayIdleFlat}), dayMessage(dayClass{evidence: dayProvenWithoutMarker})} {
		if strings.Contains(message, "沒有部位") || strings.Contains(message, "空手") || !strings.Contains(message, "日內部位") {
			t.Fatalf("the message claims more than the day lane: %q", message)
		}
	}
}
