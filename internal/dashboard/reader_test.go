package dashboard

import (
	"context"
	"database/sql"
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
	data := dashboardData{tradingDate: "2026-09-08", runtimeChainValid: true,
		schedules:       []scheduleRow{{cycleID: "day", scheduleID: "agent-paper-aws-runtime", state: "terminal", outcome: "safe_cash", transactionState: "safe_cash"}},
		operationEvents: []operationEvent{{cycleID: "day", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at}}}
	if data.completed() {
		t.Fatal("failure-safety placeholder hid input failure")
	}
	data.agent.completed = true
	if data.completed() {
		t.Fatal("an earlier completed record hid a later unresolved failure")
	}
	data.agent.completed = false
	data.operationEvents = nil
	if data.completed() {
		t.Fatal("safe_cash placeholder alone claimed daily completion")
	}
}

func TestSuccessfulCaptureRetryResolvesItsEarlierSubstageFailure(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	data := dashboardData{tradingDate: "2026-09-08", operationEvents: []operationEvent{
		{cycleID: "agent-paper-20260908", tradingDate: "2026-09-08", stage: "input.capture.market_evidence", status: "failed", at: at},
		{cycleID: "paper-day-20260908", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at},
		{cycleID: "agent-paper-20260908", tradingDate: "2026-09-08", stage: "input.capture.write", status: "succeeded", at: at.Add(time.Minute)},
		{cycleID: "paper-day-20260908", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "succeeded", at: at.Add(time.Minute)},
	}}
	if data.executionFailure() != nil {
		t.Fatal("successful capture retry left an obsolete substage failure")
	}
}

func TestAdviceOnlyFailureDoesNotUndoACompletedFixedRuleSession(t *testing.T) {
	at := time.Date(2026, 9, 8, 8, 15, 0, 0, taipei)
	data := dashboardData{tradingDate: "2026-09-08", runtimeChainValid: true,
		decision: &DecisionSummary{Action: "enter", At: timePtr(at)},
		agent:    agentData{completed: true, advice: &AdviceSummary{Status: "unavailable", PositionEffect: "none", At: timePtr(at.Add(3*time.Hour + 5*time.Minute))}},
		operationEvents: []operationEvent{
			{cycleID: "day", tradingDate: "2026-09-08", stage: "agent.decision", status: "failed", at: at.Add(3 * time.Hour), details: map[string]any{"phase": "intraday"}},
			{cycleID: "day", tradingDate: "2026-09-08", stage: "paper-day.capture-input", status: "failed", at: at.Add(3 * time.Hour)},
		}}
	if !data.completed() {
		t.Fatal("unavailable advice was treated as failure of the completed fixed-rule session")
	}
	data.operationEvents = append(data.operationEvents, operationEvent{cycleID: "day", tradingDate: "2026-09-08", stage: "broker.final_reconcile", status: "failed", at: at.Add(6 * time.Hour)})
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
		data := dashboardData{operationEvents: []operationEvent{{stage: "broker.exit_reconcile", status: "succeeded", details: details}}}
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
	data := extractAgentData(nil, events, "2026-09-08")
	if data.decision == nil || data.decision.Action != "enter" {
		t.Fatalf("AI proposal changed executed decision: %+v", data.decision)
	}
	data.collectIntent(agentEvent{cycleID: "day", state: "intraday_advice_observed", at: at.Add(3 * time.Hour), details: map[string]any{"status": "observed", "action": "flatten", "position_effect": "none"}})
	if data.advice == nil || data.advice.Action == nil || *data.advice.Action != "flatten" || data.advice.PositionEffect != "none" || data.decision.Action != "enter" {
		t.Fatal("advice was not preserved separately")
	}
}

func TestLaterFillDetailsEnrichTheSameObservedTrade(t *testing.T) {
	data := extractAgentData(nil, nil, "2026-09-08")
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

	today, err := reader.Today(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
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

	pnl, err := reader.PNL(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if pnl.TodayRealizedPNLTWD == nil || *pnl.TodayRealizedPNLTWD != 1500 || pnl.CumulativePNLTWD == nil || *pnl.CumulativePNLTWD != 1420 {
		t.Fatalf("pnl=%+v", pnl)
	}

	trades, err := reader.Trades(context.Background(), "2026-08-26", 20)
	if err != nil || len(trades.Trades) != 2 || trades.TotalTrades != 2 {
		t.Fatalf("trades=%+v err=%v", trades, err)
	}
	if trades.Trades[0].Effect != "exit" || trades.Trades[1].Effect != "entry" || trades.Trades[0].PriceTWD == nil {
		t.Fatalf("trades=%+v", trades.Trades)
	}

	timeline, err := reader.Timeline(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if len(timeline.Events) == 0 || !timelineHasStage(timeline.Events, StageDecision) || !timelineHasStage(timeline.Events, StageGapCheck) || !timelineHasStage(timeline.Events, StageEOD) || !timelineHasStage(timeline.Events, StageReconcile) {
		t.Fatalf("timeline=%+v", timeline)
	}
	day, err := reader.HistoricalDay(context.Background(), "2026-08-26")
	if err != nil || day.Session.State == nil || *day.Session.State != SessionFlat {
		t.Fatalf("completed session=%+v err=%v", day.Session, err)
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
	position, err := reader.Position(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if position.Position.Contracts == nil || *position.Position.Contracts != 1 || position.Position.Direction == nil || *position.Position.Direction != "long" || position.Position.EntryPriceTWD != nil || position.Position.CurrentPriceTWD != nil || position.Position.UnrealizedPNLTWD != nil || position.Position.StopPriceTWD != nil {
		t.Fatalf("position=%+v", position)
	}
	if !contains(position.UnknownFields, "position.entry_price_twd") || !contains(position.UnknownFields, "position.stop_price_twd") {
		t.Fatalf("unknown fields=%v", position.UnknownFields)
	}
	pnl, err := reader.PNL(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if pnl.TodayRealizedPNLTWD != nil || pnl.CumulativePNLTWD != nil {
		t.Fatalf("Agent Paper P&L should remain unknown: %+v", pnl)
	}
	if status, err := reader.SystemStatus(context.Background(), "2026-08-26"); err != nil || status.Status != SystemWarning {
		t.Fatalf("status=%+v err=%v", status, err)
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
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, OperationLogDBPath: operationDB, Now: func() time.Time { return at.Add(2 * time.Hour) }})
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
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: runtimeDB, Now: fixedNow})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()

	today, err := reader.Today(context.Background(), "2026-08-26")
	if err != nil {
		t.Fatal(err)
	}
	if today.Status == nil || *today.Status != StatusHolding {
		t.Fatalf("status=%v", today.Status)
	}
	position := today.Position
	if position.Product == nil || *position.Product != "TMF" || position.Direction == nil || *position.Direction != "long" || position.Contracts == nil || *position.Contracts != 1 || position.EntryPriceTWD == nil || *position.EntryPriceTWD != 45_000 || position.CurrentPriceTWD == nil || *position.CurrentPriceTWD != 45_100 || position.UnrealizedPNLTWD == nil || *position.UnrealizedPNLTWD != 1_000 || position.StopPriceTWD != nil {
		t.Fatalf("position=%+v", position)
	}
	pnl, err := reader.PNL(context.Background(), "2026-08-26")
	if err != nil || pnl.CumulativePNLTWD == nil || *pnl.CumulativePNLTWD != 960 {
		t.Fatalf("pnl=%+v err=%v", pnl, err)
	}
}

func TestHandlerIsGETOnlyAndDoesNotAcceptModeOverride(t *testing.T) {
	query := &fakeQuery{}
	server := httptest.NewServer(Handler(query))
	defer server.Close()

	response, err := http.Get(server.URL + "/today?trading_date=2026-08-26&mode=live")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("status=%d", response.StatusCode)
	}
	if query.todayCalls != 1 {
		t.Fatalf("unexpected query calls=%d", query.todayCalls)
	}

	request, err := http.NewRequest(http.MethodPost, server.URL+"/today", strings.NewReader("{}"))
	if err != nil {
		t.Fatal(err)
	}
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusMethodNotAllowed || query.todayCalls != 1 {
		t.Fatalf("status=%d calls=%d", response.StatusCode, query.todayCalls)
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

type fakeQuery struct{ todayCalls int }

func (q *fakeQuery) Today(_ context.Context, date string) (TodayResponse, error) {
	q.todayCalls++
	value := StatusCash
	return TodayResponse{ResponseMeta: ResponseMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, TradingDate: date, UnknownFields: []string{}}, Status: &value, StatusSource: "test", Position: PositionView{Source: "test"}, System: SystemStatusView{Status: SystemNormal, Reasons: []string{}}}, nil
}
func (*fakeQuery) Position(context.Context, string) (PositionResponse, error) {
	return PositionResponse{}, nil
}
func (*fakeQuery) Trades(context.Context, string, int) (TradesResponse, error) {
	return TradesResponse{}, nil
}
func (*fakeQuery) PNL(context.Context, string) (PNLResponse, error) { return PNLResponse{}, nil }
func (*fakeQuery) Timeline(context.Context, string) (TimelineResponse, error) {
	return TimelineResponse{}, nil
}
func (*fakeQuery) SystemStatus(context.Context, string) (SystemStatusResponse, error) {
	return SystemStatusResponse{}, nil
}
func (*fakeQuery) HistoryBounds(context.Context) (HistoryBoundsResponse, error) {
	return HistoryBoundsResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, Range: HistoryRangeAll, MissingDates: []string{}, UnknownFields: []string{}}, ObservedDates: []string{}, EvidenceSources: []string{}}, nil
}
func (*fakeQuery) HistoricalPerformance(context.Context, HistoryRequest) (HistoricalPerformanceResponse, error) {
	return HistoricalPerformanceResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: HistoryDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Daily: []PerformancePoint{}}, nil
}
func (*fakeQuery) HistoricalTrades(context.Context, HistoryRequest) (HistoricalTradesResponse, error) {
	return HistoricalTradesResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: HistoryDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Trades: []HistoricalTrade{}}, nil
}
func (*fakeQuery) HistoricalStrategies(context.Context, HistoryRequest) (HistoricalStrategiesResponse, error) {
	return HistoricalStrategiesResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: HistoryDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Strategies: []StrategyPerformance{}}, nil
}
func (*fakeQuery) HistoricalOperations(context.Context, HistoryRequest) (HistoricalOperationsResponse, error) {
	return HistoricalOperationsResponse{HistoryMeta: HistoryMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, DataStatus: HistoryDataEmpty, MissingDates: []string{}, UnknownFields: []string{}}, Events: []HistoricalOperation{}}, nil
}
func (*fakeQuery) HistoricalDay(_ context.Context, date string) (HistoricalDayResponse, error) {
	value := StatusCash
	meta := ResponseMeta{SchemaVersion: SchemaVersion, Mode: ModePaper, TradingDate: date, UnknownFields: []string{}}
	return HistoricalDayResponse{ResponseMeta: meta, DataStatus: HistoryDataEmpty, Today: TodayResponse{ResponseMeta: meta, Status: &value, StatusSource: "test", Position: PositionView{Source: "test"}, System: SystemStatusView{Status: SystemNormal, Reasons: []string{}}}}, nil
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
		{Mode: mode, TradingDate: "2026-08-26", CycleID: "paper-cycle-20260826", Component: "execution", Stage: "entry.result", Status: "succeeded", OccurredAt: at.Add(4 * time.Minute), Details: map[string]any{"state": "filled", "position": 1}},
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

var _ Query = (*Reader)(nil)
var _ DashboardReadModel = (*Reader)(nil)
var _ DashboardReadModel = (*fakeQuery)(nil)
