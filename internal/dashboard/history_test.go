package dashboard

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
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

	bounds, err := reader.HistoryBounds(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if bounds.Mode != ModePaper || len(bounds.ObservedDates) != 1 || bounds.ObservedDates[0] != "2026-08-26" || bounds.AvailableFrom == nil || *bounds.AvailableFrom != "2026-08-26" || bounds.Integrity.Ledger != "unavailable" {
		t.Fatalf("bounds=%+v", bounds)
	}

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

func TestDailyAndHistoricalDayShareOneEvidenceProjection(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	insertRuntimeAuditRecords(t, runtimeDB, validAuditRecords(t))
	operationDB := t.TempDir() + "/operation.sqlite3"
	writeOperationFixture(t, operationDB, "paper")
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	today, err := reader.Today(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	position, err := reader.Position(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	pnl, err := reader.PNL(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	timeline, err := reader.Timeline(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	system, err := reader.SystemStatus(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	historical, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(today, historical.Today) || !reflect.DeepEqual(position, historical.Position) || !reflect.DeepEqual(pnl, historical.PNL) || !reflect.DeepEqual(timeline, historical.Timeline) || !reflect.DeepEqual(system, historical.System) {
		t.Fatalf("daily and historical views diverged: today=%+v historical=%+v", today, historical)
	}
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
	paperBounds, err := paper.HistoryBounds(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	liveBounds, err := live.HistoryBounds(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if len(paperBounds.ObservedDates) != 1 || paperBounds.ObservedDates[0] != "2026-08-26" || len(liveBounds.ObservedDates) != 1 || liveBounds.ObservedDates[0] != "2026-08-27" || paperBounds.Mode != ModePaper || liveBounds.Mode != ModeLive {
		t.Fatalf("paper=%+v live=%+v", paperBounds, liveBounds)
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

func appendOperationEvents(t *testing.T, path string, events ...operationlog.Event) {
	t.Helper()
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	for _, event := range events {
		recorder.Record(event)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
}
