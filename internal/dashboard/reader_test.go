package dashboard

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	_ "modernc.org/sqlite"
)

func TestDailyCompletionDoesNotHideRuntimeFailureOrSafetyOnlyResult(t *testing.T) {
	data := dashboardData{tradingDate: "2026-09-07", runtimeChainValid: true}
	data.agent.completed = true
	data.schedules = []scheduleRow{{cycleID: "day", scheduleID: "agent-paper-aws-runtime", state: "terminal", outcome: "failed_closed", transactionState: "unsafe_or_unknown"}}
	if data.completed() {
		t.Fatal("day-result completion hid a failed Runtime schedule")
	}
	data.agent.completed = false
	data.schedules = []scheduleRow{{cycleID: "day", scheduleID: "agent-paper-eod-safety", state: "terminal", outcome: "safe_cash", transactionState: "safe_cash"}}
	if data.completed() {
		t.Fatal("independent safety success was presented as a completed daily session")
	}
}

func TestCompletionRejectsPrimarySafetyPlaceholderAndUnresolvedCapture(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	data := withDayEvidence(dashboardData{tradingDate: "2026-09-08", runtimeChainValid: true,
		schedules: []scheduleRow{{cycleID: "day", scheduleID: "agent-paper-aws-runtime", state: "terminal", outcome: "safe_cash", transactionState: "safe_cash"}}},
		nil, []operationEvent{{cycleID: "day", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at}})
	if data.completed() {
		t.Fatal("failure-safety placeholder hid input failure")
	}
	data.agent.completed = true
	if data.completed() {
		t.Fatal("an earlier completed record hid a later unresolved failure")
	}
	data.agent.completed = false
	data = withDayEvidence(data, nil, nil)
	if data.completed() {
		t.Fatal("safe_cash placeholder alone claimed daily completion")
	}
}

func TestSuccessfulCaptureRetryResolvesItsEarlierSubstageFailure(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	data := withDayEvidence(dashboardData{tradingDate: "2026-09-08"}, nil, []operationEvent{
		{cycleID: "agent-paper-20260908", tradingDate: "2026-09-08", stage: "input.capture.market_evidence", status: "failed", at: at},
		{cycleID: "paper-day-20260908", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at},
		{cycleID: "agent-paper-20260908", tradingDate: "2026-09-08", stage: "input.capture.write", status: "succeeded", at: at.Add(time.Minute)},
		{cycleID: "paper-day-20260908", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "succeeded", at: at.Add(time.Minute)},
	})
	if data.executionFailure() != nil {
		t.Fatal("successful capture retry left an obsolete substage failure")
	}
}

func TestAdviceOnlyFailureDoesNotUndoACompletedFixedRuleSession(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	operations := []operationEvent{
		{cycleID: "day", tradingDate: "2026-09-08", stage: "agent.decision", status: "failed", at: at.Add(3 * time.Hour), details: map[string]any{"phase": "intraday"}},
		{cycleID: "day", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at.Add(3 * time.Hour)},
	}
	data := withDayEvidence(dashboardData{tradingDate: "2026-09-08", runtimeChainValid: true,
		decision: &DecisionSummary{Action: "enter", At: timePtr(at)},
		agent:    agentData{completed: true, advice: &AdviceSummary{Status: "unavailable", PositionEffect: "none", At: timePtr(at.Add(3*time.Hour + 5*time.Minute))}}},
		nil, operations)
	if !data.completed() {
		t.Fatal("unavailable advice was treated as failure of the completed fixed-rule session")
	}
	data = withDayEvidence(data, nil, append(operations, operationEvent{cycleID: "day", tradingDate: "2026-09-08", stage: "broker.final_reconcile", status: "failed", at: at.Add(6 * time.Hour)}))
	if data.completed() {
		t.Fatal("advice-only status hid a real safety failure")
	}
}

func TestCompletedTradeWithoutDailyResultIsFlatNotStrategyCash(t *testing.T) {
	data := dashboardData{position: positionEvidence{known: true, contracts: 0}, agent: agentData{hasObservedFill: true}}
	status, _ := data.todayStatus()
	if status == nil || string(*status) != "flat" {
		t.Fatal("a traded-and-closed day was called strategy cash")
	}
}

func TestSessionOrdersUseOnlyTheExitFillForAnExit(t *testing.T) {
	for _, withFill := range []bool{false, true} {
		details := map[string]any{"client_order_id": "exit", "state": "filled", "entry_price_twd": 45000.0}
		if withFill {
			details["exit_price_twd"] = 45100.0
		}
		data := withDayEvidence(dashboardData{}, nil, []operationEvent{{stage: "broker.exit_reconcile", status: "succeeded", details: details}})
		orders := data.sessionOrders()
		if len(orders) != 1 || orders[0].Effect != "exit" {
			t.Fatal("exit identity was not preserved")
		}
		if !withFill && orders[0].FillPriceTWD != nil || withFill && (orders[0].FillPriceTWD == nil || *orders[0].FillPriceTWD != 45100) {
			t.Fatal("exit price projection is incorrect")
		}
	}
}

func TestReaderDoesNotCallFailedCaptureAndSafetyCleanupACompletedDay(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	appendOperationEvents(t, operationDB,
		operationlog.Event{Mode: "paper", TradingDate: "2026-09-08", CycleID: "agent-paper-20260908", Component: "runtime", Stage: "paper-day.capture-input", Status: "failed", ErrorCode: "action_failed", OccurredAt: at},
		operationlog.Event{Mode: "paper", TradingDate: "2026-09-08", CycleID: "agent-paper-20260908", Component: "execution", Stage: "broker.final_reconcile", Status: "succeeded", OccurredAt: at.Add(20 * time.Minute), Details: map[string]any{"position": 0}},
		operationlog.Event{Mode: "paper", TradingDate: "2026-09-08", CycleID: "agent-paper-20260908", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: at.Add(20 * time.Minute)},
	)
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: func() time.Time { return at.Add(3 * time.Hour) }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-09-08")
	if err != nil {
		t.Fatal(err)
	}
	if day.Today.Status != nil && *day.Today.Status == StatusCompleted || day.Session.State != nil && *day.Session.State == SessionCompleted {
		t.Fatalf("failed capture followed by safe cleanup was presented as completed: today=%v session=%v", day.Today.Status, day.Session.State)
	}
	if day.Position.Position.Contracts == nil || *day.Position.Position.Contracts != 0 {
		t.Fatal("safe zero-position evidence was lost")
	}
	if day.Today.Execution.FailedStage == nil || !timelineHasStage(day.Timeline.Events, StagePreparation) {
		t.Fatal("input failure is not visible in summary and diagnostic timeline")
	}
	if day.EvidenceAsOf == nil || !day.EvidenceAsOf.Equal(*day.Today.EvidenceAsOf) {
		t.Fatal("top-level source observation time was lost")
	}
}

func TestAgentAdviceDoesNotReplaceTheExecutedPremarketDecision(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	events := []operationEvent{
		{cycleID: "day", stage: "agent.decision", status: "succeeded", at: at, details: map[string]any{"phase": "premarket", "action": "enter", "side": "Buy"}},
		{cycleID: "day", stage: "agent.decision", status: "succeeded", at: at.Add(3 * time.Hour), details: map[string]any{"phase": "intraday", "action": "flatten"}},
	}
	data := extractAgentData(context.Background(), nil, events, "2026-09-08")
	if data.decision == nil || data.decision.Action != "enter" {
		t.Fatalf("AI proposal changed executed decision: %+v", data.decision)
	}
	data.collectIntent(agentEvent{cycleID: "day", state: "intraday_advice_observed", at: at.Add(3 * time.Hour), details: map[string]any{"status": "observed", "action": "flatten", "position_effect": "none"}})
	if data.advice == nil || data.advice.Action == nil || *data.advice.Action != "flatten" || data.advice.PositionEffect != "none" || data.decision.Action != "enter" {
		t.Fatal("advice was not preserved separately")
	}
}

func TestLaterFillDetailsEnrichTheSameObservedTrade(t *testing.T) {
	data := extractAgentData(context.Background(), nil, nil, "2026-09-08")
	at := time.Date(2026, 9, 8, 8, 47, 0, 0, taipei)
	data.collectObservation(agentEvent{cycleID: "day", state: "agent_entry_fill_observed", at: at, source: "runtime_evidence", details: map[string]any{"client_order_id": "entry", "state": "filled"}})
	data.collectObservation(agentEvent{cycleID: "day", stage: "entry.result", status: "succeeded", at: at.Add(time.Second), source: "operation_log", details: map[string]any{"client_order_id": "entry", "state": "filled", "product": "TMF", "contract": "TMFR1", "quantity": 1, "entry_price_twd": 45000.0}})
	if len(data.trades) != 1 || data.trades[0].PriceTWD == nil || *data.trades[0].PriceTWD != 45000 || data.trades[0].Contract == nil || data.trades[0].Quantity == nil {
		t.Fatalf("lost or duplicated enrichment: %+v", data.trades)
	}
	data.addTrade(agentEvent{cycleID: "day", at: at.Add(time.Hour), details: map[string]any{"entry_price_twd": 45000.0}}, "exit", "exit", "Sell")
	if data.trades[1].PriceTWD != nil {
		t.Fatal("entry average was mislabeled as exit fill price")
	}
}

func TestReaderProjectsAuditDataThroughReadOnlyInterface(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	records := validAuditRecords(t)
	insertRuntimeAuditRecords(t, runtimeDB, records)
	operationDB := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	writeOperationFixture(t, operationDB, "paper")

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	today := day.Today
	// A verified round trip proves a flat trade, but this fixture has no
	// completed daily run record. Reconciliation alone must not invent one.
	if today.Mode != ModePaper || today.Status == nil || *today.Status != StatusFlat || today.Position.Contracts == nil || *today.Position.Contracts != 0 {
		t.Fatalf("today=%+v", today)
	}
	if today.Decision == nil || today.Decision.Rationale != "fixture rationale" {
		t.Fatalf("decision=%+v", today.Decision)
	}
	if today.System.Status != SystemNormal {
		t.Fatalf("system=%+v", today.System)
	}

	pnl := day.PNL
	if pnl.TodayRealizedPNLTWD == nil || *pnl.TodayRealizedPNLTWD != 1500 || pnl.CumulativePNLTWD == nil || *pnl.CumulativePNLTWD != 1420 {
		t.Fatalf("pnl=%+v", pnl)
	}

	// The audited entry and exit fills are one verified round trip.
	trades := day.Trades.Trades
	if len(trades) != 1 || !trades[0].Verified || trades[0].Lifecycle != lifecycleClosed || trades[0].EntryPriceTWD == nil || *trades[0].EntryPriceTWD != 45_000 || trades[0].ExitPriceTWD == nil || *trades[0].ExitPriceTWD != 45_150 {
		t.Fatalf("trades=%+v", trades)
	}

	timeline := day.Timeline
	if len(timeline.Events) == 0 || !timelineHasStage(timeline.Events, StageDecision) || !timelineHasStage(timeline.Events, StageGapCheck) || !timelineHasStage(timeline.Events, StageEOD) || !timelineHasStage(timeline.Events, StageReconcile) {
		t.Fatalf("timeline=%+v", timeline)
	}
	if day.Session.State == nil || *day.Session.State != SessionFlat {
		t.Fatalf("completed session=%+v", day.Session)
	}

	if _, err = reader.db.ExecContext(context.Background(), "CREATE TABLE dashboard_write_probe(value TEXT)"); err == nil {
		t.Fatal("dashboard reader unexpectedly accepted a write")
	}
}

func TestReaderKeepsAgentPaperPnlAndExecutionFieldsUnknown(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	recorder, err := operationlog.OpenSQLite(operationDB)
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 8, 26, 9, 0, 0, 0, taipei)
	for _, event := range []operationlog.Event{
		{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: at, Details: map[string]any{"action": "enter", "side": "Buy"}},
		{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "market", Stage: "market.opening_observation", Status: "succeeded", OccurredAt: at.Add(time.Minute), Details: map[string]any{"contract": "TMFR1"}},
		{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "execution", Stage: "broker.snapshot.entry", Status: "succeeded", OccurredAt: at.Add(2 * time.Minute), Details: map[string]any{"position": 1}},
		{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "execution", Stage: "broker.position_poll", Status: "succeeded", OccurredAt: at.Add(3 * time.Minute), Details: map[string]any{"position": 1}},
	} {
		recorder.Record(event)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	position := day.Position
	if position.Position.Contracts == nil || *position.Position.Contracts != 1 || position.Position.Direction == nil || *position.Position.Direction != "long" || position.Position.EntryPriceTWD != nil || position.Position.CurrentPriceTWD != nil || position.Position.UnrealizedPNLTWD != nil || position.Position.StopPriceTWD != nil {
		t.Fatalf("position=%+v", position)
	}
	if !contains(position.UnknownFields, "position.entry_price_twd") || !contains(position.UnknownFields, "position.stop_price_twd") {
		t.Fatalf("unknown fields=%v", position.UnknownFields)
	}
	if pnl := day.PNL; pnl.TodayRealizedPNLTWD != nil || pnl.CumulativePNLTWD != nil {
		t.Fatalf("Agent Paper P&L should remain unknown: %+v", pnl)
	}
	if status := day.System; status.Status != SystemWarning {
		t.Fatalf("status=%+v", status)
	}
}

func TestReaderUsesDelayedBrokerProfitLossObservationForItsTradingDate(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	reportedAt := time.Date(2026, 9, 24, 7, 25, 0, 0, taipei)
	insertRuntimeEvent(t, runtimeDB, runtimeEvent{
		eventID:   "paper-profit-loss-20260923",
		eventType: "paper.agent_session.state",
		releaseID: "daily-release",
		cycleID:   "agent-paper-20260923",
		payload: string(encodeJSONWithoutHTML(map[string]any{
			"agent_paper_state_schema_version": 1,
			"state":                            "broker_profit_loss_observed",
			"details": map[string]any{
				"trading_date":          "2026-09-23",
				"records":               []any{},
				"fills":                 []any{},
				"round_trip":            nil,
				"ambiguous_cycle_tags":  false,
				"ledger_available":      true,
				"ledger_dates_observed": []any{},
				"source_operation":      "list_profit_loss_and_list_trades",
				"simulation":            true,
				"production_accessed":   false,
				"read_only":             true,
				"strategy_attribution":  "not_inferred",
			},
		})),
		createdAt: reportedAt,
	})

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, Now: func() time.Time { return reportedAt }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-09-23")
	if err != nil {
		t.Fatal(err)
	}
	pnl := day.PNL
	if pnl.TodayRealizedPNLTWD == nil || *pnl.TodayRealizedPNLTWD != 0 || pnl.TodayFeesTWD == nil || *pnl.TodayFeesTWD != 0 || pnl.CumulativeRealizedPNLTWD == nil || *pnl.CumulativeRealizedPNLTWD != 0 || pnl.CumulativeFeesTWD == nil || *pnl.CumulativeFeesTWD != 0 || pnl.EvidenceStatus != "observed" || pnl.Source != "broker_profit_loss_report" {
		t.Fatalf("verified empty broker ledger must be known zero: %+v", pnl)
	}
	if pnl.EvidenceAsOf == nil || !pnl.EvidenceAsOf.Equal(reportedAt) {
		t.Fatalf("delayed report receipt time missing from evidence freshness: %+v", pnl.EvidenceAsOf)
	}
	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil {
		t.Fatal(err)
	}
	if valueOrEmpty(performance.AvailableFrom) != "2026-09-23" || valueOrEmpty(performance.AvailableTo) != "2026-09-23" {
		t.Fatalf("delayed report was attributed to the observation time instead of its trading date: %v to %v", valueOrEmpty(performance.AvailableFrom), valueOrEmpty(performance.AvailableTo))
	}
}

func TestReaderUsesOnlyCompleteBrokerRoundTripForStrategyPerformance(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	reportedAt := time.Date(2026, 9, 24, 7, 25, 0, 0, taipei)
	insertRuntimeEvent(t, runtimeDB, runtimeEvent{
		eventID: "paper-profit-loss-round-trip", eventType: "paper.agent_session.state", releaseID: "daily-release", cycleID: "agent-paper-20260923",
		payload: string(encodeJSONWithoutHTML(map[string]any{
			"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed",
			"details": map[string]any{
				"trading_date": "2026-09-23", "ledger_available": true, "ambiguous_cycle_tags": false,
				"fills": []map[string]any{{"effect": "entry"}, {"effect": "exit"}}, "records": []map[string]any{{"code": "TMFR1"}},
				"round_trip":       map[string]any{"gross_pnl_twd": 1000.0, "fees_twd": 20.0, "tax_twd": 10.0, "net_pnl_twd": 970.0},
				"source_operation": "list_profit_loss_and_list_trades", "simulation": true, "production_accessed": false, "read_only": true, "strategy_attribution": "not_inferred",
			},
		})), createdAt: reportedAt,
	})
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: calendarRoot(t), Now: func() time.Time { return reportedAt }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-09-23")
	if pnl := day.PNL; err != nil || pnl.TodayRealizedPNLTWD == nil || *pnl.TodayRealizedPNLTWD != 1000 || pnl.TodayFeesTWD == nil || *pnl.TodayFeesTWD != 30 {
		t.Fatalf("pnl=%+v err=%v", pnl, err)
	}
	// Performance counts only the 200k model ledger: a broker report without
	// it never becomes a performance day.
	performance, err := reader.HistoricalPerformance(context.Background(), HistoryRequest{Range: HistoryRangeAll})
	if err != nil || performance.Metrics.RealizedPNLTWD != nil || performance.Observations.KnownPNLDays != 0 || len(performance.Daily) != 1 || performance.Daily[0].DayEvidence != string(dayUnknown) || performance.DataStatus != APIDataPartial {
		t.Fatalf("performance=%+v err=%v", performance, err)
	}
}

func TestReaderDoesNotTurnAmbiguousBrokerReportIntoProfit(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	reportedAt := time.Date(2026, 9, 24, 7, 25, 0, 0, taipei)
	insertRuntimeEvent(t, runtimeDB, runtimeEvent{
		eventID: "paper-profit-loss-ambiguous", eventType: "paper.agent_session.state", releaseID: "daily-release", cycleID: "agent-paper-20260923",
		payload: string(encodeJSONWithoutHTML(map[string]any{
			"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed",
			"details": map[string]any{
				"trading_date": "2026-09-23", "ledger_available": true, "ambiguous_cycle_tags": true,
				"fills": []map[string]any{{"effect": "entry"}, {"effect": "exit"}}, "records": []map[string]any{{"code": "TMFR1"}},
				"round_trip":       map[string]any{"gross_pnl_twd": 1000.0, "fees_twd": 20.0, "tax_twd": 10.0, "net_pnl_twd": 970.0},
				"source_operation": "list_profit_loss_and_list_trades", "simulation": true, "production_accessed": false, "read_only": true, "strategy_attribution": "not_inferred",
			},
		})), createdAt: reportedAt,
	})
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, Now: func() time.Time { return reportedAt }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-09-23")
	if pnl := day.PNL; err != nil || pnl.TodayRealizedPNLTWD != nil || pnl.TodayFeesTWD != nil || pnl.EvidenceStatus != "partial" {
		t.Fatalf("ambiguous report became authoritative P&L: %+v err=%v", pnl, err)
	}
}

func TestReaderExposesDailySelectorSeparateFromExecutionDecision(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	selectorRaw, err := os.ReadFile(filepath.Join("..", "..", "workspace", "automation", "selector", "paper-selector-2.0.0.json"))
	if err != nil {
		t.Fatal(err)
	}
	selectorDigest := sha256.Sum256(selectorRaw)
	selectorSHA := hex.EncodeToString(selectorDigest[:])
	proposal := encodeJSONWithoutHTML(map[string]any{
		"daily_proposal_schema_version": 1,
		"trading_date":                  "2026-09-23",
		"phase":                         "premarket",
		"action":                        "select",
		"strategy_id":                   "tmf-sector-relative-sideway-reversal-provisional",
		"strategy_version":              "0.1.1",
		"rationale":                     "Sideway and Normal matched the frozen candidate.",
		"input_sha256":                  strings.Repeat("a", 64),
		"regime": map[string]any{
			"schema_version": 1, "regime_id": "tmf-daily-tx-source-two-dimensional", "as_of": "2026-09-23",
			"product": "TMF", "session": "day", "direction": "Sideway", "volatility": "Normal", "confidence": 0.8,
			"final_decider": "Market Agent", "evidence": []map[string]any{{"type": "market_root", "path": "workspace/data/market/finmind/TaiwanFuturesDaily/TX", "sha256": strings.Repeat("b", 64)}},
		},
	})
	input := encodeJSONWithoutHTML(map[string]any{
		"agent_paper_input_schema_version": 3, "trading_date": "2026-09-23", "phase": "premarket",
		"issued_at": "2026-09-23T08:14:00+08:00", "expires_at": "2026-09-23T08:35:00+08:00",
		"operational_release_id": "daily-release", "exact_image_digest": "example/runtime@sha256:" + strings.Repeat("c", 64),
		"task_context_sha256": strings.Repeat("d", 64), "strategy": map[string]any{},
		"candidates": []map[string]any{
			{"strategy": map[string]any{"strategy_id": "tmf-foreign-options-agreement-only", "strategy_version": "0.1.0", "stage": "experimental_paper"}, "eligible": true},
			{"strategy": map[string]any{"strategy_id": "tmf-sector-relative-sideway-reversal-provisional", "strategy_version": "0.1.1", "stage": "provisional_paper"}, "eligible": true},
		},
		"selection": map[string]any{"mode": "ai"}, "selector_sha256": selectorSHA,
		"market_roots": []map[string]any{}, "market_bundle_sha256": strings.Repeat("e", 64),
		"paper_position":     map[string]any{"verified": true, "as_of": "2026-09-23T08:14:00+08:00", "contracts": 0, "daily_realized_pnl_twd": 0, "daily_unrealized_pnl_twd": 0, "identifiers_redacted": true},
		"new_risk_permitted": true, "simulation": true, "live_effect": "none",
	})
	insertRuntimeEvent(t, runtimeDB, runtimeEvent{
		eventID: "paper-decision-20260923", eventType: "paper.daily_decision.accepted", releaseID: "daily-release",
		cycleID: "agent-paper-20260923", scheduleID: "paper-decision-2026-09-23-premarket",
		payload:   string(encodeJSONWithoutHTML(map[string]any{"decision_bytes": []byte(`{"agent_paper_decision_schema_version":2,"trading_date":"2026-09-23","phase":"premarket","action":"cash","rationale":"selected strategy had no eligible signal"}`), "input_bytes": input, "proposal_bytes": proposal})),
		createdAt: time.Date(2026, 9, 23, 8, 20, 0, 0, taipei),
	})
	proposalDigest := sha256.Sum256(proposal)
	directionMatch, volatilityMatch := true, true
	insertRuntimeEvent(t, runtimeDB, runtimeEvent{
		eventID: "paper-regime-audit-20260923", eventType: "paper.regime_shadow.observed", releaseID: "daily-release",
		cycleID: "agent-paper-20260923", scheduleID: "paper-regime-shadow-2026-09-23",
		payload: string(encodeJSONWithoutHTML(map[string]any{
			"proposal_sha256": hex.EncodeToString(proposalDigest[:]),
			"observation": map[string]any{
				"regime_shadow_observation_schema_version": 1, "status": "observed", "trading_date": "2026-09-23",
				"source_product": "TX", "source_as_of": "2026-09-22", "spec_id": "tmf-daily-tx-source-two-dimensional", "spec_version": "2.1.0",
				"spec_sha256": strings.Repeat("f", 64), "direction": "Sideway", "volatility": "Normal", "evidence_sha256": strings.Repeat("b", 64),
				"active_regime_observed": true, "active_direction": "Sideway", "active_volatility": "Normal",
				"direction_match": directionMatch, "volatility_match": volatilityMatch, "selector_effect": "none", "paper_effect": "none", "live_effect": "none",
			},
		})), createdAt: time.Date(2026, 9, 23, 8, 21, 0, 0, taipei),
	})

	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: filepath.Join("..", ".."), Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	day, err := reader.HistoricalDay(context.Background(), "2026-09-23")
	if err != nil {
		t.Fatal(err)
	}
	raw := string(encodeJSONWithoutHTML(day.Today))
	for _, expected := range []string{`"selection"`, `"selector_version":"2.0.0"`, `"proposal_action":"select"`, `"direction":"Sideway"`, `"volatility":"Normal"`, `"candidate_strategy_id":"tmf-sector-relative-sideway-reversal-provisional"`, `"spec_version":"2.1.0"`, `"direction_match":true`} {
		if !strings.Contains(raw, expected) {
			t.Fatalf("daily selector summary missing %s: %s", expected, raw)
		}
	}
	original := map[string]bool{}
	for _, event := range day.Timeline.Events {
		original[event.OriginalStage] = true
	}
	if !original["paper.daily_decision.accepted"] || !original["market.regime-audit"] {
		t.Fatalf("selector or Regime audit missing from operations timeline: %+v", day.Timeline.Events)
	}
}

func TestHistoricalDayProjectsVerifiedActiveTradingSession(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	operationDB := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	recorder, err := operationlog.OpenSQLite(operationDB)
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 9, 3, 8, 47, 0, 0, taipei)
	for _, event := range []operationlog.Event{
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: at.Add(-28 * time.Minute), Details: map[string]any{"action": "enter", "side": "Sell", "strategy_id": "tmf-foreign-options-agreement-only", "strategy_version": "0.1.0", "rationale": "verified short signal"}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "runtime", Stage: "runtime.session_schedule", Status: "succeeded", OccurredAt: at.Add(-12 * time.Minute), Details: map[string]any{"entry_window_at": "2026-09-03T08:47:00+08:00", "intraday_review_at": "2026-09-03T11:20:00+08:00", "eod_flat_at": "2026-09-03T13:45:00+08:00", "maximum_contracts": 1, "maximum_planned_loss_twd": 4000}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "market", Stage: "market.opening_observation", Status: "succeeded", OccurredAt: at.Add(-time.Minute), Details: map[string]any{"contract": "TMF202609"}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "execution", Stage: "risk.evaluate", Status: "succeeded", OccurredAt: at, Details: map[string]any{"stop_price_twd": 22707, "planned_loss_twd": 4000}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: at, Details: map[string]any{"client_order_id": "agent-paper-20260903-entry", "side": "Sell", "quantity": 1, "position_effect": "Open", "price_type": "LMT", "limit_price_twd": 22315}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: at.Add(time.Second), Details: map[string]any{"client_order_id": "agent-paper-20260903-entry", "state": "filled", "filled": true, "position": -1, "verified": true, "product": "TMF", "contract": "TMF202609", "entry_price_twd": 22315, "mark_price_twd": 22315, "unrealized_pnl_twd": 0, "stop_price_twd": 22707, "as_of": "2026-09-03T08:47:01+08:00"}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "execution", Stage: "broker.position_poll", Status: "succeeded", OccurredAt: at.Add(time.Hour), Details: map[string]any{"position": -1, "verified": true, "product": "TMF", "contract": "TMF202609", "entry_price_twd": 22315, "mark_price_twd": 22210, "unrealized_pnl_twd": 1050, "daily_realized_pnl_twd": -80, "stop_price_twd": 22707, "as_of": "2026-09-03T09:47:00+08:00"}},
		{Mode: "paper", TradingDate: "2026-09-03", CycleID: "agent-paper-20260903", Component: "execution", Stage: "risk.protective_stop_check", Status: "succeeded", OccurredAt: at.Add(time.Hour), Details: map[string]any{"position": -1, "verified": true, "loss_exceeded": false, "threshold_twd": 3920, "product": "TMF", "contract": "TMF202609", "entry_price_twd": 22315, "mark_price_twd": 22210, "unrealized_pnl_twd": 1050, "stop_price_twd": 22707, "as_of": "2026-09-03T09:47:00+08:00"}},
	} {
		recorder.Record(event)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	// Read a minute after the 09:47 poll, within the mark's freshness.
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, RepositoryRoot: root, Now: func() time.Time { return at.Add(time.Hour + time.Minute) }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	day, err := reader.HistoricalDay(context.Background(), "2026-09-03")
	if err != nil {
		t.Fatal(err)
	}
	session := day.Session
	if session.State == nil || *session.State != SessionHolding || session.Strategy == nil || session.Strategy.ID != "tmf-foreign-options-agreement-only" {
		t.Fatalf("session=%+v", session)
	}
	if session.Position.Contracts == nil || *session.Position.Contracts != -1 || session.Position.EntryPriceTWD == nil || *session.Position.EntryPriceTWD != 22315 || session.Position.CurrentPriceTWD == nil || *session.Position.CurrentPriceTWD != 22210 || session.Position.UnrealizedPNLTWD == nil || *session.Position.UnrealizedPNLTWD != 1050 || session.Position.StopPriceTWD == nil || *session.Position.StopPriceTWD != 22707 {
		t.Fatalf("position=%+v", session.Position)
	}
	if session.TodayRealizedPNLTWD == nil || *session.TodayRealizedPNLTWD != -80 || session.DistanceToStopPoints == nil || *session.DistanceToStopPoints != 497 || session.Risk.Status != "normal" || len(session.Orders) != 1 || session.Orders[0].Status != "filled" || session.Orders[0].FillPriceTWD == nil || len(session.PriceSeries) != 2 || session.EODFlatAt == nil {
		t.Fatalf("active session detail=%+v", session)
	}
	if session.Position.MarkReason != nil || session.Position.MarkCapturedAt == nil || !session.Position.MarkCapturedAt.Equal(at.Add(time.Hour)) || valueOrEmpty(session.Position.MarkBasis) != markBasisObservation {
		t.Fatalf("observation mark=%+v", session.Position)
	}
	// An hour later the 09:47 poll is no current mark: its unrealized P&L,
	// price and distance to the stop are withheld.
	stale, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, RepositoryRoot: root, Now: func() time.Time { return at.Add(2 * time.Hour) }})
	if err != nil {
		t.Fatal(err)
	}
	defer stale.Close()
	day, err = stale.HistoricalDay(context.Background(), "2026-09-03")
	if err != nil {
		t.Fatal(err)
	}
	if position := day.Session.Position; position.Contracts == nil || *position.Contracts != -1 || position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(markReasonStale) || day.Session.DistanceToStopPoints != nil {
		t.Fatalf("stale observation=%+v distance=%v", position, day.Session.DistanceToStopPoints)
	}
}

// TestNonPortfolioPositionWithholdsStaleMark: a position outside the
// Portfolio ledger (an Agent or Trial broker poll, a runtime Agent state, a
// legacy audit cycle) is priced by its own observation time under the
// Portfolio mark rule: a fresh observation is shown with its time; a stale,
// future or uncovered one withholds its unrealized P&L, its mark price and so
// the distance to the stop, and the day's P&L names the withheld mark. An
// observation that prices nothing is no mark and names no time. A flat
// observation is unaffected.
func TestNonPortfolioPositionWithholdsStaleMark(t *testing.T) {
	const cycle = "agent-paper-20260914"
	observedAt := septemberAt(14, 9, 30)
	poll := func(t *testing.T, position int, asOf time.Time) *ledgerFixture {
		f := newLedgerFixture(t)
		f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "broker.position_poll", Status: "succeeded", OccurredAt: observedAt,
			Details: map[string]any{"position": position, "verified": true, "product": "TMF", "contract": "TMF202610", "entry_price_twd": 22950, "mark_price_twd": 23000, "unrealized_pnl_twd": 500 * position, "daily_realized_pnl_twd": 0, "stop_price_twd": 22900, "as_of": asOf.Format(time.RFC3339)}})
		return f
	}
	dayOf := func(t *testing.T, reader *Reader, date string) HistoricalDayResponse {
		t.Helper()
		day, err := reader.HistoricalDay(context.Background(), date)
		if err != nil {
			t.Fatal(err)
		}
		return day
	}
	// The poll's daily realized P&L leaves the day partial; without realized
	// evidence it stays unavailable. Neither is a verified net.
	// captured nil: no observation prices the position, so no mark is named.
	withheld := func(t *testing.T, name string, day HistoricalDayResponse, reason markReason, captured *time.Time, pnlStatus string) {
		t.Helper()
		for view, position := range map[string]PositionView{"today": day.Today.Position, "position": day.Position.Position, "session": day.Session.Position} {
			if position.Contracts == nil || *position.Contracts == 0 || position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(reason) {
				t.Fatalf("%s %s: a stale observation is shown: %+v reason %q", name, view, position, valueOrEmpty(position.MarkReason))
			}
			if captured == nil && (position.MarkCapturedAt != nil || position.MarkBasis != nil) {
				t.Fatalf("%s %s: mark %v %q, want none", name, view, position.MarkCapturedAt, valueOrEmpty(position.MarkBasis))
			}
			if captured != nil && (position.MarkCapturedAt == nil || !position.MarkCapturedAt.Equal(*captured) || valueOrEmpty(position.MarkBasis) != markBasisObservation) {
				t.Fatalf("%s %s: mark %v %q, want the observation at %s", name, view, position.MarkCapturedAt, valueOrEmpty(position.MarkBasis), captured)
			}
		}
		if day.Session.DistanceToStopPoints != nil || !contains(day.Position.UnknownFields, "position.unrealized_mark") {
			t.Fatalf("%s: distance %v unknown %v", name, day.Session.DistanceToStopPoints, day.Position.UnknownFields)
		}
		if pnl := day.PNL; pnl.CurrentUnrealizedPNLTWD != nil || pnl.TodayNetPNLTWD != nil || pnl.EvidenceStatus != pnlStatus || !contains(pnl.UnknownFields, "pnl.unrealized_mark") {
			t.Fatalf("%s: pnl %+v", name, pnl)
		}
	}
	t.Run("fresh", func(t *testing.T) {
		day := dayOf(t, poll(t, 1, observedAt).reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14")
		position := day.Session.Position
		if position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 500 || position.CurrentPriceTWD == nil || *position.CurrentPriceTWD != 23000 || !position.Verified || position.MarkReason != nil {
			t.Fatalf("a fresh observation is withheld: %+v", position)
		}
		if position.MarkCapturedAt == nil || !position.MarkCapturedAt.Equal(observedAt) || valueOrEmpty(position.MarkBasis) != markBasisObservation || day.Session.DistanceToStopPoints == nil || *day.Session.DistanceToStopPoints != 100 {
			t.Fatalf("fresh mark %v %q distance %v", position.MarkCapturedAt, valueOrEmpty(position.MarkBasis), day.Session.DistanceToStopPoints)
		}
	})
	t.Run("stale", func(t *testing.T) {
		withheld(t, "stale", dayOf(t, poll(t, 1, observedAt).reader(septemberAt(14, 13, 30), ModePaper), "2026-09-14"), markReasonStale, &observedAt, "partial")
	})
	t.Run("after_now", func(t *testing.T) {
		ahead := septemberAt(14, 9, 35)
		withheld(t, "after now", dayOf(t, poll(t, 1, ahead).reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14"), markReasonAfterNow, &ahead, "partial")
	})
	t.Run("past_day_capture_after_now", func(t *testing.T) {
		// Read for 09-14 on 09-15, an observation stamped 09-16 (a clock ahead
		// of the reader's) is no mark of 09-14's close.
		ahead := septemberAt(16, 9, 0)
		withheld(t, "past day after now", dayOf(t, poll(t, 1, ahead).reader(septemberAt(15, 10, 0), ModePaper), "2026-09-14"), markReasonAfterNow, &ahead, "partial")
	})
	t.Run("past_day_next_cycle", func(t *testing.T) {
		// 15:30 on 09-14 is in the night session of 09-15's cycle: the market
		// has moved on from 09-14's close.
		night := septemberAt(14, 15, 30)
		withheld(t, "past day next cycle", dayOf(t, poll(t, 1, night).reader(septemberAt(15, 10, 0), ModePaper), "2026-09-14"), markReasonCloseNotCovered, &night, "partial")
	})
	t.Run("past_day_close", func(t *testing.T) {
		closing := septemberAt(14, 13, 44)
		position := dayOf(t, poll(t, 1, closing).reader(septemberAt(15, 10, 0), ModePaper), "2026-09-14").Session.Position
		if position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 500 || !position.Verified || position.MarkReason != nil || position.MarkCapturedAt == nil || !position.MarkCapturedAt.Equal(closing) {
			t.Fatalf("a past day's close mark is withheld: %+v reason %q", position, valueOrEmpty(position.MarkReason))
		}
	})
	exitIntent := func(at time.Time) operationlog.Event {
		return operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "order.exit_intent", Status: "succeeded", OccurredAt: at,
			Details: map[string]any{"client_order_id": cycle + "-exit", "reason": "signal_exit", "side": "Sell", "quantity": 1, "position_effect": "Close", "price_type": "MKT"}}
	}
	t.Run("pending_exit", func(t *testing.T) {
		// A fresh poll while the cycle's exit order has no terminal state: the
		// position may be changing.
		f := poll(t, 1, observedAt)
		f.w.operationEvent(exitIntent(observedAt.Add(10 * time.Second)))
		withheld(t, "pending exit", dayOf(t, f.reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14"), markReasonPending, &observedAt, "partial")
	})
	t.Run("pending_exit_in_the_journal", func(t *testing.T) {
		f := poll(t, 1, observedAt)
		f.w.agentState(cycle, "agent_exit_submitted", map[string]any{"client_order_id": cycle + "-exit", "reason": "signal_exit", "submission_result": "pending_reconciliation"}, observedAt.Add(10*time.Second))
		withheld(t, "pending exit in the journal", dayOf(t, f.reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14"), markReasonPending, &observedAt, "partial")
	})
	t.Run("pending_exit_of_unknown_result", func(t *testing.T) {
		// A reconcile that names the order still submitted is no terminal.
		f := poll(t, 1, observedAt)
		f.w.operationEvent(exitIntent(septemberAt(14, 9, 29)))
		f.w.agentState(cycle, "agent_exit_reconciled", map[string]any{"client_order_id": cycle + "-exit", "state": "submitted"}, septemberAt(14, 9, 29).Add(10*time.Second))
		withheld(t, "pending exit of unknown result", dayOf(t, f.reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14"), markReasonPending, &observedAt, "partial")
	})
	t.Run("entry_terminal", func(t *testing.T) {
		// The entry's intent, then its fill, or its working order cancelled:
		// no order is open, so the fresh poll is shown.
		for name, terminal := range map[string]func(f *ledgerFixture){
			"reconciled_filled": func(f *ledgerFixture) {
				f.w.agentState(cycle, "agent_entry_reconciled", map[string]any{"client_order_id": cycle + "-entry", "state": "filled"}, septemberAt(14, 9, 1))
			},
			"fill_observed": func(f *ledgerFixture) {
				f.w.agentState(cycle, "agent_entry_reconciled", map[string]any{"client_order_id": cycle + "-entry", "state": "submitted"}, septemberAt(14, 9, 1))
				f.w.agentState(cycle, "agent_entry_fill_observed", map[string]any{"client_order_id": cycle + "-entry", "state": "filled"}, septemberAt(14, 9, 20))
			},
			"result_filled": func(f *ledgerFixture) {
				f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: septemberAt(14, 9, 1), Details: map[string]any{"client_order_id": cycle + "-entry", "state": "filled", "filled": true}})
			},
		} {
			f := poll(t, 1, observedAt)
			f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: septemberAt(14, 9, 0),
				Details: map[string]any{"client_order_id": cycle + "-entry", "side": "Buy", "quantity": 1, "position_effect": "Open", "price_type": "LMT", "limit_price_twd": 22950}})
			terminal(f)
			position := dayOf(t, f.reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14").Session.Position
			if position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 500 || !position.Verified || position.MarkReason != nil {
				t.Fatalf("%s: a terminal entry withholds the fresh poll: %+v reason %q", name, position, valueOrEmpty(position.MarkReason))
			}
		}
	})
	t.Run("runtime_agent_state", func(t *testing.T) {
		f := newLedgerFixture(t)
		f.w.agentState(cycle, "premarket_decision_accepted", map[string]any{"action": "enter", "side": "Buy", "strategy_id": "tmf-agent-trend", "strategy_version": "1.0.0"}, septemberAt(14, 8, 28))
		f.w.agentState(cycle, "agent_entry_reconciled", map[string]any{"client_order_id": cycle + "-entry", "state": "filled", "contract": "TMF202610", "entry_price_twd": 22950.0, "mark_price_twd": 23000.0, "unrealized_pnl_twd": 500.0, "stop_price_twd": 22900.0, "as_of": observedAt.Format(time.RFC3339)}, observedAt)
		withheld(t, "runtime agent state", dayOf(t, f.reader(septemberAt(14, 13, 30), ModePaper), "2026-09-14"), markReasonStale, &observedAt, "unavailable")
	})
	t.Run("priced_nothing", func(t *testing.T) {
		// A fresh poll without a mark price or unrealized P&L is no mark.
		f := newLedgerFixture(t)
		f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "broker.position_poll", Status: "succeeded", OccurredAt: observedAt,
			Details: map[string]any{"position": 1, "verified": true, "product": "TMF", "contract": "TMF202610", "entry_price_twd": 22950, "daily_realized_pnl_twd": 0, "stop_price_twd": 22900, "as_of": observedAt.Format(time.RFC3339)}})
		withheld(t, "priced nothing", dayOf(t, f.reader(septemberAt(14, 9, 31), ModePaper), "2026-09-14"), markReasonNoSnapshot, nil, "partial")
	})
	t.Run("audit_snapshot_before_entry", func(t *testing.T) {
		// The legacy audit cycle has filled its entry at 09:02 with no snapshot
		// after it: read a minute later, the fill time is no mark.
		runtimeDB := newCanonicalRuntimeDB(t)
		insertRuntimeAuditRecords(t, runtimeDB, validAuditRecords(t)[:2])
		root, err := filepath.Abs("../..")
		if err != nil {
			t.Fatal(err)
		}
		reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: root, Now: func() time.Time { return time.Date(2026, 8, 26, 9, 3, 0, 0, taipei) }})
		if err != nil {
			t.Fatal(err)
		}
		defer reader.Close()
		position := dayOf(t, reader, "2026-08-26").Today.Position
		if position.Contracts == nil || *position.Contracts != 1 || position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(markReasonNoSnapshot) || position.MarkCapturedAt != nil || position.MarkBasis != nil {
			t.Fatalf("an unpriced audit position: %+v reason %q", position, valueOrEmpty(position.MarkReason))
		}
	})
	t.Run("audit_carried_to_a_later_date", func(t *testing.T) {
		// The legacy audit cycle of 2026-08-26 holds a lot priced at 09:03;
		// read for 08-27 on 08-28, it does not cover 08-27's close.
		runtimeDB := newCanonicalRuntimeDB(t)
		insertRuntimeAuditRecords(t, runtimeDB, validAuditRecords(t)[:3])
		root, err := filepath.Abs("../..")
		if err != nil {
			t.Fatal(err)
		}
		reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: root, Now: func() time.Time { return time.Date(2026, 8, 28, 10, 0, 0, 0, taipei) }})
		if err != nil {
			t.Fatal(err)
		}
		defer reader.Close()
		position := dayOf(t, reader, "2026-08-27").Today.Position
		if position.Contracts == nil || *position.Contracts != 1 || position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(markReasonCloseNotCovered) || valueOrEmpty(position.MarkBasis) != markBasisObservation {
			t.Fatalf("a carried audit position: %+v reason %q", position, valueOrEmpty(position.MarkReason))
		}
	})
	t.Run("flat", func(t *testing.T) {
		// A flat observation is unaffected, also once the cycle's working
		// entry was settled by a reconciled end-of-day safety run.
		entry := func(f *ledgerFixture) *ledgerFixture {
			f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: cycle, Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: septemberAt(14, 9, 0),
				Details: map[string]any{"client_order_id": cycle + "-entry", "side": "Buy", "quantity": 1, "position_effect": "Open", "price_type": "LMT", "limit_price_twd": 22950}})
			f.w.agentState(cycle, "agent_entry_reconciled", map[string]any{"client_order_id": cycle + "-entry", "state": "submitted"}, septemberAt(14, 9, 1))
			return f
		}
		position := dayOf(t, poll(t, 0, observedAt).reader(septemberAt(14, 13, 30), ModePaper), "2026-09-14").Position.Position
		if position.Contracts == nil || *position.Contracts != 0 || position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 0 || !position.Verified || position.MarkReason != nil || position.MarkCapturedAt != nil || position.MarkBasis != nil {
			t.Fatalf("a flat observation changed: %+v reason %q", position, valueOrEmpty(position.MarkReason))
		}
		// The safety run's own flat row is the day's last observation; with the
		// entry still open it would be withheld as pending_order.
		settled := entry(poll(t, 0, observedAt))
		settled.w.agentState(cycle, "agent_end_of_day_safety_completed", map[string]any{"was_open": false, "flattened": false, "reconciled": true}, septemberAt(14, 13, 46))
		position = dayOf(t, settled.reader(septemberAt(15, 10, 0), ModePaper), "2026-09-14").Position.Position
		if position.Contracts == nil || *position.Contracts != 0 || !position.Verified || position.MarkReason != nil || position.AsOf == nil || !position.AsOf.Equal(septemberAt(14, 13, 46)) {
			t.Fatalf("flat after a reconciled end-of-day safety run: %+v reason %q", position, valueOrEmpty(position.MarkReason))
		}
		// A flat poll while the entry (or an exit) is still working proves no
		// flat book: the order may have filled since, as a pending order on a
		// flat Portfolio book is unknown.
		exit := poll(t, 0, observedAt)
		exit.w.operationEvent(exitIntent(observedAt.Add(10 * time.Second)))
		for name, f := range map[string]*ledgerFixture{"working entry": entry(poll(t, 0, observedAt)), "open exit": exit} {
			day := dayOf(t, f.reader(septemberAt(14, 13, 30), ModePaper), "2026-09-14")
			for view, position := range map[string]PositionView{"today": day.Today.Position, "position": day.Position.Position, "session": day.Session.Position} {
				if position.Contracts == nil || *position.Contracts != 0 || position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(markReasonPending) || position.MarkCapturedAt != nil || position.MarkBasis != nil {
					t.Fatalf("%s %s: a flat poll with a working order is shown: %+v reason %q", name, view, position, valueOrEmpty(position.MarkReason))
				}
			}
			if !contains(day.Position.UnknownFields, "position.unrealized_mark") {
				t.Fatalf("%s: unknown %v", name, day.Position.UnknownFields)
			}
			if pnl := day.PNL; pnl.CurrentUnrealizedPNLTWD != nil || pnl.TodayNetPNLTWD != nil || !contains(pnl.UnknownFields, "pnl.unrealized_mark") {
				t.Fatalf("%s: pnl %+v", name, pnl)
			}
		}
	})
}

func TestIntradayStateKeepsTheSelectedStrategyIdentity(t *testing.T) {
	data := agentData{entrySide: map[string]string{}, exitSide: map[string]string{}, quantity: map[string]int{}, entryOrder: map[string]string{}, exitOrder: map[string]string{}, contract: map[string]string{}}
	at := time.Date(2026, 9, 3, 8, 19, 0, 0, taipei)
	data.collectIntent(agentEvent{cycleID: "agent-paper-20260903", stage: "agent.decision", at: at, source: "operation_log", details: map[string]any{"action": "enter", "side": "Sell", "strategy_id": "tmf-foreign-options-agreement-only", "strategy_version": "0.1.0", "rationale": "short signal"}})
	data.collectIntent(agentEvent{cycleID: "agent-paper-20260903", state: "intraday_decision_applied", at: at.Add(3 * time.Hour), source: "runtime_evidence", details: map[string]any{"action": "hold"}})

	if data.decision == nil || data.decision.Action != "hold" || data.decision.Side != "Sell" || data.decision.StrategyID != "tmf-foreign-options-agreement-only" || data.decision.StrategyVersion != "0.1.0" || data.decision.Rationale != "short signal" {
		t.Fatalf("intraday decision lost strategy context: %+v", data.decision)
	}
}

func TestReaderShowsVerifiedActiveAuditPosition(t *testing.T) {
	runtimeDB := newCanonicalRuntimeDB(t)
	records := validAuditRecords(t)
	insertRuntimeAuditRecords(t, runtimeDB, records[:3])
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	// Read a minute after the audit's 09:03 snapshot, within the mark's
	// freshness.
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: root, Now: func() time.Time { return time.Date(2026, 8, 26, 9, 4, 0, 0, taipei) }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if day.Today.Status == nil || *day.Today.Status != StatusHolding {
		t.Fatalf("status=%v", day.Today.Status)
	}
	position := day.Today.Position
	if position.Product == nil || *position.Product != "TMF" || position.Direction == nil || *position.Direction != "long" || position.Contracts == nil || *position.Contracts != 1 || position.EntryPriceTWD == nil || *position.EntryPriceTWD != 45_000 || position.CurrentPriceTWD == nil || *position.CurrentPriceTWD != 45_100 || position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 1_000 || position.StopPriceTWD != nil {
		t.Fatalf("position=%+v", position)
	}
	if pnl := day.PNL; pnl.CumulativePNLTWD == nil || *pnl.CumulativePNLTWD != 960 {
		t.Fatalf("pnl=%+v", pnl)
	}
	// At 14:00 the audit's 09:03 mark does not cover the closed session: the
	// position's unrealized P&L is withheld, and the day's verified realized
	// P&L is no verified net.
	closed, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, RepositoryRoot: root, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer closed.Close()
	day, err = closed.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if position := day.Today.Position; position.UnrealizedPNLTWD != nil || position.CurrentPriceTWD != nil || position.Verified || valueOrEmpty(position.MarkReason) != string(markReasonCloseNotCovered) {
		t.Fatalf("closed-session audit position=%+v", position)
	}
	if pnl := day.PNL; pnl.CumulativePNLTWD != nil || pnl.EvidenceStatus != "partial" || pnl.EvidenceMessage != "本日已實現已核對，但部位的未實現損益無法確認" || !contains(pnl.UnknownFields, "pnl.unrealized_mark") {
		t.Fatalf("closed-session pnl=%+v", pnl)
	}
}

func TestHandlerIsGETOnlyAndDoesNotAcceptModeOverride(t *testing.T) {
	query := &fakeQuery{}
	server := httptest.NewServer(Handler(query))
	defer server.Close()

	response, err := http.Get(server.URL + "/history/day?trading_date=2026-08-26&mode=live")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status=%d", response.StatusCode)
	}
	var day HistoricalDayResponse
	if err = json.NewDecoder(response.Body).Decode(&day); err != nil || day.Mode != ModePaper || query.dayCalls != 1 {
		t.Fatalf("mode=%q calls=%d err=%v", day.Mode, query.dayCalls, err)
	}

	request, err := http.NewRequest(http.MethodPost, server.URL+"/history/day", strings.NewReader("{}"))
	if err != nil {
		t.Fatal(err)
	}
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusMethodNotAllowed || query.dayCalls != 1 {
		t.Fatalf("status=%d calls=%d", response.StatusCode, query.dayCalls)
	}
}

func TestOpenDoesNotCreateMissingRuntimeDatabase(t *testing.T) {
	path := filepath.Join(t.TempDir(), "missing", "runtime.sqlite3")
	if _, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: path}); !errors.Is(err, ErrDatabaseUnavailable) {
		t.Fatalf("err=%v, want ErrDatabaseUnavailable", err)
	}
	if _, err := os.Stat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("dashboard created a missing database: %v", err)
	}
}

// fakeQuery is a DashboardReadModel with fixed empty responses; dayCalls
// counts HistoricalDay calls.
type fakeQuery struct{ dayCalls int }

func (*fakeQuery) HistoricalPerformance(context.Context, HistoryRequest) (HistoricalPerformanceResponse, error) {
	return HistoricalPerformanceResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: APIDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Daily: []PerformancePoint{}}, nil
}
func (*fakeQuery) HistoricalTrades(context.Context, HistoryRequest) (HistoricalTradesResponse, error) {
	return HistoricalTradesResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: APIDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Trades: []HistoricalTrade{}}, nil
}
func (*fakeQuery) HistoricalStrategies(context.Context, HistoryRequest) (HistoricalStrategiesResponse, error) {
	return HistoricalStrategiesResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: APIDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Strategies: []StrategyPerformance{}}, nil
}
func (q *fakeQuery) HistoricalDay(_ context.Context, date string) (HistoricalDayResponse, error) {
	q.dayCalls++
	value := StatusCash
	meta := ResponseMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, TradingDate: date, UnknownFields: []string{}}
	return HistoricalDayResponse{ResponseMeta: meta, DataStatus: APIDataEmpty, Today: TodayResponse{ResponseMeta: meta, Status: &value, StatusSource: "test", Position: PositionView{Source: "test"}, System: SystemStatusView{Status: SystemNormal, Reasons: []string{}}}}, nil
}

func newCanonicalRuntimeDB(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	return path
}

func insertRuntimeAuditRecords(t *testing.T, path string, records []paperbroker.TMFAuditRecord) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	previous := ""
	for index, record := range records {
		payload := tmfAuditPayload{SchemaVersion: 1, Identity: record.CycleID + "|" + record.CurrentSHA256, Record: record}
		raw := string(encodeJSONWithoutHTML(payload))
		event := runtimeEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("tmf-event-%d", index+1), eventType: "tmf.audit", cycleID: record.CycleID, payload: raw, previousEventHash: previous, createdRaw: record.EventAt}
		event.eventHash = eventDigest(event, previous)
		_, err = db.Exec(`INSERT INTO runtime_events(event_sequence,event_id,event_type,cycle_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?)`, event.sequence, event.eventID, event.eventType, event.cycleID, event.payload, nullableString(event.previousEventHash), event.eventHash, event.createdRaw)
		if err != nil {
			t.Fatal(err)
		}
		previous = event.eventHash
	}
}

func insertRuntimeEvent(t *testing.T, path string, event runtimeEvent) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var sequence int64
	var previous sql.NullString
	err = db.QueryRow(`SELECT event_sequence,event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1`).Scan(&sequence, &previous)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		t.Fatal(err)
	}
	event.sequence = sequence + 1
	event.previousEventHash = previous.String
	event.createdRaw = event.createdAt.Format(time.RFC3339Nano)
	event.eventHash = eventDigest(event, event.previousEventHash)
	_, err = db.Exec(`INSERT INTO runtime_events(event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)`, event.sequence, event.eventID, event.eventType, nullableString(event.releaseID), nullableString(event.cycleID), nullableString(event.scheduleID), event.payload, nullableString(event.previousEventHash), event.eventHash, event.createdRaw)
	if err != nil {
		t.Fatal(err)
	}
}

func writeOperationFixture(t *testing.T, path, mode string) {
	t.Helper()
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 8, 26, 8, 15, 0, 0, taipei)
	events := []operationlog.Event{
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: at, Details: map[string]any{"action": "enter", "side": "Buy", "rationale": "fixture rationale"}},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "strategy", Stage: "strategy.opening_gap_guard", Status: "succeeded", OccurredAt: at.Add(time.Minute)},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "risk", Stage: "risk.evaluate", Status: "succeeded", OccurredAt: at.Add(2 * time.Minute)},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "execution", Stage: "order.intent", Status: "succeeded", OccurredAt: at.Add(3 * time.Minute), Details: map[string]any{"client_order_id": "entry", "side": "Buy", "quantity": 1}},
		// The executor's filled entry.result names its order (agent_executor.go), which ends it.
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: at.Add(4 * time.Minute), Details: map[string]any{"client_order_id": "entry", "state": "filled", "position": 1}},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "execution", Stage: "broker.exit_submit", Status: "succeeded", OccurredAt: at.Add(5 * time.Minute), Details: map[string]any{"state": "filled"}},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "runtime", Stage: "paper-day.eod-safety", Status: "succeeded", OccurredAt: at.Add(6 * time.Minute)},
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "execution", Stage: "broker.final_reconcile", Status: "succeeded", OccurredAt: at.Add(7 * time.Minute), Details: map[string]any{"position": 0}},
	}
	for _, event := range events {
		recorder.Record(event)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
}

func validAuditRecords(t *testing.T) []paperbroker.TMFAuditRecord {
	t.Helper()
	at := time.Date(2026, 8, 26, 9, 0, 0, 0, taipei)
	evidence, err := paperrisk.NewEvidenceIdentity("risk_decision", "sqlite://risk/fixture", strings.Repeat("a", 64))
	if err != nil {
		t.Fatal(err)
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: "tmf-paper-day", Mode: "paper", Product: "TMF", StrategyID: "price-shock", StrategyVersion: "1.0.0", StrategyStatus: "experimental_paper"}
	risk, err := paperrisk.EvaluateTMFPolicy13(context.Background(), paperrisk.TMFPolicy13Request{
		Context: identity, Proposal: identity,
		Snapshot:    paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: 200_000, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000},
		Order:       paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSideBuy, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: 4_000, EntryPriceTWD: 45_000, ProtectiveStopTWD: 44_608, PointValueTWD: 10, CostsTWD: 80, EstimatedMarginTWD: 31_800},
		EvaluatedAt: at, Evidence: evidence,
	})
	if err != nil || !risk.Allowed() {
		t.Fatalf("risk=%+v err=%v", risk, err)
	}
	ledger := paperbroker.NewLocalLedger()
	_, err = ledger.SubmitTMF(context.Background(), paperbroker.TMFSubmitRequest{CommandID: "fixture-entry", CycleID: "paper-cycle-20260826", Session: paperbroker.TMFSessionDay, Side: paperbroker.TMFBuy, Quantity: 1, LimitPrice: 45_000, ProtectiveStopTWD: 44_608, EstimatedMarginTWD: 31_800, RiskAuthorization: risk, EventAt: at})
	if err != nil {
		t.Fatal(err)
	}
	orderID := "tmf-fixture-entry"
	_, err = ledger.SettleTMF(context.Background(), paperbroker.TMFSettleRequest{OrderID: orderID, RequestedQuantity: 1, Market: paperbroker.TMFMarketSummary{EvidenceID: "market-fill", Contract: "TMFR1", Session: paperbroker.TMFSessionDay, ObservedAt: at.Add(time.Minute), Low: 44_900, High: 45_050, Close: 45_000, Completed: true}, EventAt: at.Add(2 * time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ledger.SnapshotTMF(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: "paper-cycle-20260826", Market: paperbroker.TMFMarketSummary{EvidenceID: "market-mark", Contract: "TMFR1", Session: paperbroker.TMFSessionDay, ObservedAt: at.Add(3 * time.Minute), Low: 45_000, High: 45_100, Close: 45_100, Completed: true}, EventAt: at.Add(4 * time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ledger.MonitorTMFStop(context.Background(), paperbroker.TMFStopRequest{OrderID: orderID, Market: paperbroker.TMFMarketSummary{EvidenceID: "market-stop", Contract: "TMFR1", Session: paperbroker.TMFSessionDay, ObservedAt: at.Add(time.Hour), Low: 45_050, High: 45_200, Close: 45_100, Completed: true}, EventAt: at.Add(time.Hour + time.Minute)})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ledger.ForceFlatTMF(context.Background(), paperbroker.TMFForceFlatRequest{CommandID: "fixture-exit", OrderID: orderID, Market: paperbroker.TMFMarketSummary{EvidenceID: "market-stop", Contract: "TMFR1", Session: paperbroker.TMFSessionDay, ObservedAt: time.Date(2026, 8, 26, 13, 45, 0, 0, taipei), Low: 45_100, High: 45_200, Close: 45_150, Completed: true}, EventAt: time.Date(2026, 8, 26, 13, 45, 0, 0, taipei)})
	if err != nil {
		t.Fatal(err)
	}
	_, err = ledger.SnapshotTMF(context.Background(), paperbroker.TMFSnapshotRequest{CycleID: "paper-cycle-20260826", Market: paperbroker.TMFMarketSummary{EvidenceID: "market-final", Contract: "TMFR1", Session: paperbroker.TMFSessionDay, ObservedAt: time.Date(2026, 8, 26, 13, 45, 30, 0, taipei), Low: 45_100, High: 45_200, Close: 45_150, Completed: true}, EventAt: time.Date(2026, 8, 26, 13, 46, 0, 0, taipei)})
	if err != nil {
		t.Fatal(err)
	}
	events := ledger.TMFAuditEvents()
	records := make([]paperbroker.TMFAuditRecord, 0, len(events))
	for _, event := range events {
		records = append(records, event.Record())
	}
	return records
}

func fixedNow() time.Time { return time.Date(2026, 8, 26, 14, 0, 0, 0, taipei) }

func timelineHasStage(events []TimelineEvent, stage TimelineStage) bool {
	for _, event := range events {
		if event.Stage == stage {
			return true
		}
	}
	return false
}

func contains(values []string, target string) bool {
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}

var _ DashboardReadModel = (*Reader)(nil)
var _ DashboardReadModel = (*fakeQuery)(nil)
