package dashboard

import (
	"context"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func TestPerformanceCountsALossAfterKnownFees(t *testing.T) {
	trade := HistoricalTrade{Completeness: HistoryRecordComplete, RealizedPNLTWD: float64Ptr(30), FeeTWD: float64Ptr(80)}
	metrics := performanceMetrics(nil, []HistoricalTrade{trade}, 1, 0, 30, 80, true)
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

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	bounds, err := reader.HistoryBounds(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if bounds.Mode != ModePaper || len(bounds.ObservedDates) != 1 || bounds.ObservedDates[0] != "2026-08-26" || bounds.AvailableFrom == nil || *bounds.AvailableFrom != "2026-08-26" {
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
	if !trade.Verified || trade.Completeness != HistoryRecordComplete || trade.EntryPriceTWD == nil || *trade.EntryPriceTWD != 45_000 || trade.ExitPriceTWD == nil || *trade.ExitPriceTWD != 45_150 || trade.RealizedPNLTWD == nil || *trade.RealizedPNLTWD != 1_500 || trade.FeeTWD == nil || *trade.FeeTWD != 80 {
		t.Fatalf("trade=%+v", trade)
	}

	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	if performance.DataStatus != HistoryDataComplete || len(performance.Daily) != 1 || performance.Metrics.RealizedPNLTWD == nil || *performance.Metrics.RealizedPNLTWD != 1_500 || performance.Metrics.NetRealizedPNLTWD == nil || *performance.Metrics.NetRealizedPNLTWD != 1_420 || performance.Metrics.VerifiedTrades == nil || *performance.Metrics.VerifiedTrades != 1 || performance.Metrics.WinRate == nil || *performance.Metrics.WinRate != 1 {
		t.Fatalf("performance=%+v", performance)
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
	if day.Mode != ModePaper || day.DataStatus != HistoryDataComplete || day.Trades.TotalRecords == nil || *day.Trades.TotalRecords != 1 || day.Trades.Trades[0].Verified != true {
		t.Fatalf("day=%+v", day)
	}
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

func TestHistoricalAgentObservationRemainsPartial(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := t.TempDir() + "/operation.sqlite3"
	appendOperationEvents(t, operationDB,
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-cycle", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 0, 0, 0, taipei), Details: map[string]any{"action": "enter", "side": "Buy", "strategy_id": "agent-strategy", "strategy_version": "1.0.0"}},
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-cycle", Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 1, 0, 0, taipei), Details: map[string]any{"client_order_id": "agent-entry", "side": "Buy", "quantity": 1}},
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-cycle", Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 9, 2, 0, 0, taipei), Details: map[string]any{"state": "filled", "position": 1}},
	)
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	trades, err := reader.HistoricalTrades(context.Background(), HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-26", To: "2026-08-26"})
	if err != nil {
		t.Fatal(err)
	}
	if trades.TotalRecords == nil || *trades.TotalRecords != 1 || trades.PartialRecords == nil || *trades.PartialRecords != 1 || trades.Trades[0].Verified || trades.Trades[0].RealizedPNLTWD != nil {
		t.Fatalf("trades=%+v", trades)
	}
	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-26", To: "2026-08-26"})
	if err != nil {
		t.Fatal(err)
	}
	if performance.DataStatus != HistoryDataPartial || performance.Metrics.RealizedPNLTWD != nil || performance.Metrics.VerifiedTrades == nil || *performance.Metrics.VerifiedTrades != 0 || performance.Metrics.PartialRecords == nil || *performance.Metrics.PartialRecords != 1 {
		t.Fatalf("performance=%+v", performance)
	}
}

func TestHistoricalRangeReportsMissingDates(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := t.TempDir() + "/operation.sqlite3"
	appendOperationEvents(t, operationDB,
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "cash-26", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: time.Date(2026, 8, 26, 14, 0, 0, 0, taipei)},
		operationlog.Event{Mode: "paper", TradingDate: "2026-08-28", CycleID: "cash-28", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: time.Date(2026, 8, 28, 14, 0, 0, 0, taipei)},
	)
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeCustom, From: "2026-08-26", To: "2026-08-28"})
	if err != nil {
		t.Fatal(err)
	}
	if performance.DataStatus != HistoryDataPartial || len(performance.MissingDates) != 1 || performance.MissingDates[0] != "2026-08-27" || len(performance.Daily) != 3 || performance.Daily[1].RealizedPNLTWD != nil {
		t.Fatalf("performance=%+v", performance)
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
