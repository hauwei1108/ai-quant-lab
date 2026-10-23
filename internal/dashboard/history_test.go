package dashboard

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func TestPerformanceCountsALossAfterKnownFees(t *testing.T) {
	trade := HistoricalTrade{Completeness: HistoryRecordComplete, RealizedPNLTWD: float64Ptr(30), FeeTWD: float64Ptr(80)}
	var metrics PerformanceMetrics
	knownPrefixMetrics(&metrics, nil, []HistoricalTrade{trade}, 0)
	if metrics.WinRate == nil || *metrics.WinRate != 0 || metrics.AverageLossTWD == nil || *metrics.AverageLossTWD != -50 {
		t.Fatalf("gross gain was counted as a win despite fees: %+v", metrics)
	}
}

func TestCompleteCashCountRequiresTheSameResolvedDailyOutcome(t *testing.T) {
	data := dashboardData{runtimeChainValid: true, tradingDate: "2026-09-08", agent: agentData{completed: true, dayResult: &dayResultEvidence{complete: true, fillCount: 0}}}
	data = withDayEvidence(data, nil, []operationEvent{{cycleID: "day", tradingDate: "2026-09-08", stage: "broker.final_reconcile", status: "failed", at: fixedNow()}})
	if data.completed() || explicitCompleteCash(data) {
		t.Fatal("cash counter/zero P&L ignored the unresolved daily failure")
	}
	if pnl := data.pnl(); pnl.todayRealized != nil || pnl.todayFees != nil {
		t.Fatal("daily P&L fabricated zero for an unresolved cash outcome")
	}
}

// TestHistoricalReadModelProjectsVerifiedRoundTrip: a legacy audited round
// trip stays listed as a verified trade and counted for its strategy, but
// without a 200k model ledger no day is performance: the day is unknown, the
// trade is excluded and counted, and no metric becomes zero.
func TestHistoricalReadModelProjectsVerifiedRoundTrip(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	insertRuntimeAuditRecords(t, runtimeDB, validAuditRecords(t))
	operationDB := t.TempDir() + "/operation.sqlite3"
	writeOperationFixture(t, operationDB, "paper")
	appendOperationEvents(t, operationDB, operationlog.Event{
		Mode: "paper", TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826",
		Component: "decision", Stage: "agent.decision", Status: "succeeded",
		OccurredAt: time.Date(2026, 8, 26, 8, 14, 0, 0, taipei),
		Details:    map[string]any{"strategy_id": "price-shock", "strategy_version": "1.0.0"},
	})

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, RepositoryRoot: calendarRoot(t), Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	trades, err := reader.HistoricalTrades(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	if trades.TotalRecords == nil || *trades.TotalRecords != 1 || len(trades.Trades) != 1 {
		t.Fatalf("trades=%+v", trades)
	}
	trade := trades.Trades[0]
	if !trade.Verified || trade.Completeness != HistoryRecordComplete || trade.Lifecycle != lifecycleClosed || valueOrEmpty(trade.FeeBasis) != feeBasisRecorded || trade.EntryPriceTWD == nil || *trade.EntryPriceTWD != 45_000 || trade.ExitPriceTWD == nil || *trade.ExitPriceTWD != 45_150 || trade.RealizedPNLTWD == nil || *trade.RealizedPNLTWD != 1_500 || trade.FeeTWD == nil || *trade.FeeTWD != 80 {
		t.Fatalf("trade=%+v", trade)
	}

	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	if performance.Mode != ModePaper || valueOrEmpty(performance.AvailableFrom) != "2026-08-26" || valueOrEmpty(performance.AvailableTo) != "2026-08-26" || performance.Integrity.Ledger != "unavailable" {
		t.Fatalf("performance meta=%+v", performance.HistoryMeta)
	}
	if performance.DataStatus != APIDataPartial || len(performance.Daily) != 1 || performance.Daily[0].DayEvidence != string(dayUnknown) || valueOrEmpty(performance.Daily[0].UnknownReason) != reasonLedgerUnavailable || performance.Daily[0].NetRealizedPNLTWD != nil {
		t.Fatalf("performance=%+v", performance)
	}
	if performance.Metrics.RealizedPNLTWD != nil || performance.Metrics.VerifiedTrades != nil || performance.Metrics.NonPortfolioTradesExcluded == nil || *performance.Metrics.NonPortfolioTradesExcluded != 1 {
		t.Fatalf("metrics=%+v", performance.Metrics)
	}

	strategies, err := reader.HistoricalStrategies(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	if len(strategies.Strategies) != 1 || strategies.Strategies[0].StrategyID != "price-shock" || strategies.Strategies[0].UsageCount == nil || *strategies.Strategies[0].UsageCount != 1 || strategies.Strategies[0].VerifiedTrades == nil || *strategies.Strategies[0].VerifiedTrades != 1 {
		t.Fatalf("strategies=%+v", strategies)
	}

	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if day.Mode != ModePaper || day.DataStatus != APIDataUnknown || day.Trades.TotalRecords == nil || *day.Trades.TotalRecords != 1 || day.Trades.Trades[0].Verified != true {
		t.Fatalf("day=%+v", day)
	}
}

// calendarRoot is a repository root holding only the 2026 TAIFEX calendar.
func calendarRoot(t *testing.T) string {
	t.Helper()
	root := t.TempDir()
	raw, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err = os.MkdirAll(filepath.Join(root, "rules", "calendars"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(root, "rules", "calendars", "taifex-2026.json"), raw, 0o644); err != nil {
		t.Fatal(err)
	}
	return root
}

// TestHistoricalAgentObservationRemainsPartial: an agent observation is a
// partial row dated by its Portfolio cycle id; one whose cycle cannot be
// dated is in no window and counted as undated.
func TestHistoricalAgentObservationRemainsPartial(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := t.TempDir() + "/operation.sqlite3"
	for _, cycle := range []string{"agent-paper-20260826", "agent-cycle"} {
		appendOperationEvents(t, operationDB,
			operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: cycle, Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 0, 0, 0, taipei), Details: map[string]any{"action": "enter", "side": "Buy", "strategy_id": "agent-strategy", "strategy_version": "1.0.0"}},
			operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: cycle, Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 1, 0, 0, taipei), Details: map[string]any{"client_order_id": cycle + "-entry", "side": "Buy", "quantity": 1}},
			operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: cycle, Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 2, 0, 0, taipei), Details: map[string]any{"state": "filled", "position": 1}},
		)
	}
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, RepositoryRoot: calendarRoot(t), Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	trades, err := reader.HistoricalTrades(context.Background(), HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-26", To: "2026-08-26"})
	if err != nil {
		t.Fatal(err)
	}
	if trades.TotalRecords == nil || *trades.TotalRecords != 1 || trades.PartialRecords == nil || *trades.PartialRecords != 1 || trades.Trades[0].Verified || trades.Trades[0].RealizedPNLTWD != nil || trades.Trades[0].Lifecycle != lifecycleObservation || trades.Trades[0].CycleID != "agent-paper-20260826" {
		t.Fatalf("trades=%+v", trades)
	}
	if trades.UndatedRecords == nil || *trades.UndatedRecords != 1 || !contains(trades.UnknownFields, "history.undated_records") {
		t.Fatalf("an undated observation must be counted: %+v", trades.UndatedRecords)
	}
	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-26", To: "2026-08-26"})
	if err != nil {
		t.Fatal(err)
	}
	if performance.DataStatus != APIDataPartial || performance.Metrics.RealizedPNLTWD != nil || performance.Metrics.VerifiedTrades != nil || performance.Metrics.NonPortfolioTradesExcluded == nil || *performance.Metrics.NonPortfolioTradesExcluded != 1 {
		t.Fatalf("performance=%+v", performance)
	}
}

// TestHistoricalRangeReportsMissingDates: the missing dates are the unknown
// trading days, not the days without evidence: a weekend is not listed, an
// idle flat day and a flat day without its marker are known, and a day with
// a Paper day session outside the ledger is unknown.
func TestHistoricalRangeReportsMissingDates(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.dayRound(14, 23000, 23050, true)
	f.w.snapshot("2026-09-17", septemberAt(17, 9, 0), 0)
	f.w.operation("2026-09-16", "paper-day-20260916", paperDaySessionStage, "succeeded", septemberAt(16, 9, 0), map[string]any{})
	f.dayRound(18, 23000, 23010, true)
	reader := f.reader(septemberAt(22, 9, 0), ModePaper)
	performance := performanceOf(t, reader, septemberRange(12, 18))
	if performance.DataStatus != APIDataPartial || len(performance.Daily) != 5 || len(performance.MissingDates) != 1 || performance.MissingDates[0] != "2026-09-16" {
		t.Fatalf("performance=%+v", performance)
	}
	points := classesByDate(t, performance)
	if points["2026-09-15"].DayEvidence != string(dayIdleFlat) || points["2026-09-16"].NetRealizedPNLTWD != nil || points["2026-09-17"].DayEvidence != string(dayProvenWithoutMarker) || !samePointer(points["2026-09-17"].NetRealizedPNLTWD, float64Ptr(0)) {
		t.Fatalf("points=%+v", performance.Daily)
	}
	trades := tradesOf(t, reader, septemberRange(12, 18))
	if len(trades.MissingDates) != 1 || trades.DataStatus != APIDataPartial {
		t.Fatalf("trades meta=%+v", trades.HistoryMeta)
	}
}

func TestHistoricalModeIsolation(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := t.TempDir() + "/operation.sqlite3"
	appendOperationEvents(t, operationDB,
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "paper-cycle", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 14, 0, 0, 0, taipei)},
		operationlog.Event{Mode: "live", TradingDate: "2026-08-27", CycleID: "live-cycle", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: time.Date(2026, 8, 27, 14, 0, 0, 0, taipei)},
	)
	paper, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer paper.Close()
	live, err := Open(context.Background(), Config{Mode: ModeLive, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer live.Close()
	paperPerformance, err := paper.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	livePerformance, err := live.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	paperMeta, liveMeta := paperPerformance.HistoryMeta, livePerformance.HistoryMeta
	if valueOrEmpty(paperMeta.AvailableFrom) != "2026-08-26" || valueOrEmpty(paperMeta.AvailableTo) != "2026-08-26" || valueOrEmpty(liveMeta.AvailableFrom) != "2026-08-27" || valueOrEmpty(liveMeta.AvailableTo) != "2026-08-27" || paperMeta.Mode != ModePaper || liveMeta.Mode != ModeLive {
		t.Fatalf("paper=%+v live=%+v", paperMeta, liveMeta)
	}
}

func TestHistoricalHTTPRoutesRemainGETOnly(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := t.TempDir() + "/operation.sqlite3"
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	server := httptest.NewServer(Handler(reader))
	defer server.Close()
	response, err := http.Get(server.URL + "/history/performance?range=custom&from=2026-08-26&to=2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusOK {
		response.Body.Close()
		t.Fatalf("status=%d", response.StatusCode)
	}
	response.Body.Close()
	request, err := http.NewRequest(http.MethodPost, server.URL+"/history/performance", nil)
	if err != nil {
		t.Fatal(err)
	}
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusMethodNotAllowed {
		response.Body.Close()
		t.Fatalf("post status=%d", response.StatusCode)
	}
	response.Body.Close()
	response, err = http.Get(server.URL + "/history/performance?range=custom&from=2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusBadRequest {
		response.Body.Close()
		t.Fatalf("invalid status=%d", response.StatusCode)
	}
	response.Body.Close()
}

// TestRemovedRoutesAreNotFound: the daily view routes that /history/day
// composes and the history date bounds route (issue #119), and the Operations
// route the Logs page replaced with /logs, are gone from the Handler and from
// the app's authenticated API.
func TestRemovedRoutesAreNotFound(t *testing.T) {
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: newCanonicalRuntimeDB(t), OperationLogDBPath: filepath.Join(t.TempDir(), "operation.sqlite3"), Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	app, err := NewApp(reader, testAppConfig(ModePaper, "http://paper.example.test"))
	if err != nil {
		t.Fatal(err)
	}
	session, err := app.(*dashboardApp).authenticator.createSession()
	if err != nil {
		t.Fatal(err)
	}
	handler := Handler(reader)
	for _, path := range []string{"/today", "/position", "/trades", "/pnl", "/timeline", "/system-status", "/history/bounds", "/history/operations"} {
		for _, target := range []string{path, path + "?trading_date=2026-08-26", path + "?range=all"} {
			if code, body := serveRecorded(handler, target); code != http.StatusNotFound || strings.TrimSpace(string(body)) != `{"error":"not_found"}` {
				t.Fatalf("Handler %s: %d %s", target, code, body)
			}
			request := httptest.NewRequest(http.MethodGet, "/api"+target, nil)
			request.AddCookie(&http.Cookie{Name: dashboardSessionCookie, Value: session})
			response := httptest.NewRecorder()
			app.ServeHTTP(response, request)
			if body := strings.TrimSpace(response.Body.String()); response.Code != http.StatusNotFound || body != `{"error":"not_found"}` {
				t.Fatalf("app /api%s: %d %s", target, response.Code, body)
			}
		}
	}
}

// TestDailyAcquisitionLoadsNoDayDetail: the daily acquisition (the Portfolio
// positions) reads day summaries only; asked for a detailed day, which no
// route does, it fails instead of projecting a day without its rows.
func TestDailyAcquisitionLoadsNoDayDetail(t *testing.T) {
	reader := openEquivalenceReader(t, historyEquivalenceStore(t, "full"), true)
	snapshot, release, err := reader.evidence(context.Background(), "2026-09-22")
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	if _, ok := snapshot.source.(dailySource); !ok {
		t.Fatalf("a dated acquisition is not the daily one: %T", snapshot.source)
	}
	if _, err = snapshot.detailForDate("2026-09-22"); !errors.Is(err, errNoDayDetail) {
		t.Fatalf("a detailed day from the daily acquisition: %v", err)
	}
}

// TestAppendOperationEventsWaitsForWriter: the test writer waits for another
// writer instead of failing with SQLITE_BUSY (issue #128 item 5). A second
// connection holds the write lock for 2 s, longer than the recorder's 1,000 ms
// busy timeout, while appendOperationEvents runs.
func TestAppendOperationEventsWaitsForWriter(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	appendOperationEvents(t, path)
	holder, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer holder.Close()
	connection, err := holder.Conn(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer connection.Close()
	if _, err = connection.ExecContext(context.Background(), "BEGIN IMMEDIATE"); err != nil {
		t.Fatal(err)
	}
	const hold = 2 * time.Second
	committed := make(chan error, 1)
	go func() {
		time.Sleep(hold)
		_, err := connection.ExecContext(context.Background(), "COMMIT")
		committed <- err
	}()
	started := time.Now()
	appendOperationEvents(t, path, operationlog.Event{Mode: "paper", TradingDate: "2026-09-22", CycleID: "agent-paper-20260922", Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "succeeded", OccurredAt: time.Date(2026, 9, 22, 9, 0, 0, 0, taipei)})
	if waited := time.Since(started); waited < hold/2 {
		t.Fatalf("the writer did not wait for the held lock: %v", waited)
	}
	if err = <-committed; err != nil {
		t.Fatal(err)
	}
	events, err := operationlog.Timeline(context.Background(), path, "paper", "2026-09-22")
	if err != nil || len(events) != 1 || events[0].Stage != "paper-portfolio.poll-risk" || len(events[0].EventID) != 32 {
		t.Fatalf("events=%+v err=%v", events, err)
	}
}

// appendOperationEvents appends events to the Operation Log at path as the
// recorder writes them: each event normalized and redacted by
// operationlog.Normalize (an event it rejects is skipped, as Record skips it),
// with writeLoop's columns and formats, in one transaction. The writer sets
// its busy timeout before its first statement, so it waits for the
// Dashboard's read connections and other writers; the recorder sets
// journal_mode first and only creates the schema of a new file, which no
// reader can hold yet.
func appendOperationEvents(t *testing.T, path string, events ...operationlog.Event) {
	t.Helper()
	if _, err := os.Stat(path); errors.Is(err, os.ErrNotExist) {
		recorder, err := operationlog.OpenSQLite(path)
		if err != nil {
			t.Fatal(err)
		}
		if err = recorder.Close(context.Background()); err != nil {
			t.Fatal(err)
		}
	} else if err != nil {
		t.Fatal(err)
	}
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	connection, err := db.Conn(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer connection.Close()
	if _, err = connection.ExecContext(context.Background(), "BEGIN IMMEDIATE"); err != nil {
		t.Fatal(err)
	}
	for _, event := range events {
		event, err := operationlog.Normalize(event)
		if err != nil {
			continue
		}
		details, err := json.Marshal(event.Details)
		if err != nil {
			t.Fatal(err)
		}
		var errorCode any
		if event.ErrorCode != "" {
			errorCode = event.ErrorCode
		}
		replay := 0
		if event.Replay {
			replay = 1
		}
		if _, err = connection.ExecContext(context.Background(), `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`,
			event.EventID, event.Mode, event.TradingDate, event.CycleID, event.Component, event.Stage, event.Status, errorCode, event.OccurredAt.Format(time.RFC3339), event.DurationMS, replay, string(details)); err != nil {
			t.Fatal(err)
		}
	}
	if _, err = connection.ExecContext(context.Background(), "COMMIT"); err != nil {
		t.Fatal(err)
	}
}
