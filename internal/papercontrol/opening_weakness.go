package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// D1 (research batch 8, strategies/library/tmf-day-session-opening-weakness-short)
// shorts one TMF contract in the day lane from the 09:01 minute when the prior
// complete TX day close is below its 20-session average and the TX 09:00
// close is below the 08:46 open. The Host reads the TX opening window through
// the Host Broker gateway (read-only Shioaji market data, no account query,
// no order effect), runs the frozen rule in the backtest Signal Runtime and,
// on a short answer, runs the same tracked open the other lanes use. Every
// failure before that open is D1's own cash day with a named reason; a late
// wake never opens.

const (
	openingWeaknessStrategyID = "tmf-day-session-opening-weakness-short"
	openingWeaknessConfig     = containerWorkspace + "/research/cycles/research-20261104-batch-8/d1-paper-signal-0.1.0.yaml"
	openingWeaknessThrough    = "09:00"
	openingWeaknessEvent      = "portfolio.opening_weakness_signal"
)

// openingWeaknessReadyReasons are the Runtime's bounded cash answers.
var openingWeaknessReadyReasons = []string{"trading_date_not_current_day_session", "outside_entry_minute", "expiry_unverified", "pending_order", "opening_weakness_held", "closed_today", "opposite_position_held", "entry_identity_used_this_cycle", "day_lane_full", "regime_unavailable", "regime_not_eligible"}

// openingWeaknessFlatReasons are the frozen rule's no-entry answers and its
// named missing-evidence answers, so a data outage is never a quiet market.
var openingWeaknessFlatReasons = []string{"prior_close_not_below_ma", "opening_not_weak", "previous_completed_session_missing", "lookback_history_insufficient", "signal_bar_missing", "signal_contract_changed", "market_closed"}

var openingWeaknessMonth = regexp.MustCompile(`^TMF([0-9]{6})$`)

func openingWeaknessWindowName(day string) string { return "tx-opening-window-" + day + ".json" }

// openingWindowCached says whether the stored artifact is a completed
// same-day TX opening window of the contract through 09:00. A failed CLI
// request also writes its output file, so existence alone is never evidence.
func openingWindowCached(path, day, code string) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return false
	}
	raw, err := readBounded(path, 1024*1024)
	if err != nil {
		return false
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return false
	}
	data := recoveryMap(value["data"])
	return value["tool"] == "market" && value["command"] == "opening-window" && value["status"] == "ok" && data["date"] == day && data["product"] == "TX" && data["contract"] == code && data["through"] == openingWeaknessThrough && data["session"] == "day" && data["source"] == "sinopac_shioaji" && data["source_environment"] == "production_market_data" && data["completed"] == true && data["read_only"] == true && data["account_queries"] == false && data["subscribe_trade"] == false && data["order_effect"] == "none"
}

// txContractForMonth picks the one explicit TX contract of a delivery month
// from the Market Tool's contract list.
func txContractForMonth(value recoveryObject, month string) (string, bool) {
	data := recoveryMap(value["data"])
	items, listed := data["contracts"].([]any)
	if value["status"] != "ok" || data["source"] != "sinopac_shioaji" || data["source_environment"] != "production_market_data" || data["product"] != "TX" || data["read_only"] != true || data["account_queries"] != false || data["order_effect"] != "none" || !listed {
		return "", false
	}
	found := []string{}
	for _, item := range items {
		contract := recoveryMap(item)
		code, delivery := recoveryString(contract, "code"), recoveryString(contract, "delivery_month")
		if !basisContractCode.MatchString(code) || !nightDelivery.MatchString(delivery) || contract["canonical_contract"] != "TXF"+delivery {
			return "", false
		}
		if delivery == month {
			found = append(found, code)
		}
	}
	if len(found) != 1 {
		return "", false
	}
	return found[0], true
}

// openingWeaknessInTime says whether the Host may still act for D1's entry:
// only inside its 09:01 minute.
func (c *Controller) openingWeaknessInTime(work paperday.PortfolioWork) bool {
	entry := paperday.OpeningWeaknessEntry.On(work.ScheduledAt.In(paperday.Taipei()), paperday.Taipei())
	now := c.now()
	return work.ScheduledAt.Equal(entry) && !now.Before(entry) && now.Before(entry.Add(time.Minute))
}

// txContracts returns the day's TX contract list, cached per date like the
// basis capture's.
func (c *Controller) txContracts(ctx context.Context, day string) (recoveryObject, string) {
	contractsHost := filepath.Join(c.paperRoot(), "workspace", "data", "market", "realtime", "tx-contracts-"+day+".json")
	contractsContainer := containerWorkspace + "/data/market/realtime/tx-contracts-" + day + ".json"
	if info, err := os.Lstat(contractsHost); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		result, err := c.paperExec(ctx, 30*time.Second, nil, "cat", contractsContainer)
		if err != nil || result.ExitCode != 0 {
			return nil, "opening_weakness_contracts_unavailable"
		}
		value, err := recoveryJSON(result.Stdout)
		if err != nil {
			return nil, "opening_weakness_contracts_invalid"
		}
		return value, ""
	}
	_, value, _, err := c.paperHostTool(ctx, "market", "contracts", "--product", "TX", "--context", nightMarketContext, "--format", "json", "--output", contractsContainer)
	if err != nil {
		_ = os.Remove(contractsHost)
		return nil, "opening_weakness_contracts_failed"
	}
	return value, ""
}

func (c *Controller) openOpeningWeakness(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "succeeded"}
	if work.Session != "day" {
		return step, fail("control_work_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	judgment := hostJudgment{tradingDate: work.TradingDate, strategyID: openingWeaknessStrategyID, lane: "day"}
	signalCash := func(reason string) (StepResult, error) {
		step.Status, step.Reason = "opening_weakness_cash", reason
		c.recovery.emit(openingWeaknessEvent, reason, 0, nil)
		judgment.reason = reason
		c.queueJudgment(judgment)
		return step, nil
	}
	if !c.openingWeaknessInTime(work) {
		return signalCash("outside_entry_minute")
	}
	day := work.TradingDate
	answer, err := c.recovery.runtime(ctx, "opening-weakness-ready", "--trading-date", day)
	if err != nil {
		return signalCash(safeReason(err, "opening_weakness_ready_failed"))
	}
	if answer["simulation"] != true || answer["live_effect"] != "none" || answer["broker_order_created"] != false || answer["transaction_authority"] != false || recoveryString(answer, "trading_date") != day || answer["strategy_id"] != openingWeaknessStrategyID {
		return signalCash("opening_weakness_ready_invalid")
	}
	if version := recoveryString(answer, "strategy_version"); recoveryID.MatchString(version) {
		judgment.version = version
	}
	if answer["status"] == "cash" {
		reason := recoveryString(answer, "reason")
		if !recoveryHas(openingWeaknessReadyReasons, reason) {
			reason = "opening_weakness_ready_invalid"
		}
		return signalCash(reason)
	}
	number, isNumber := answer["regime_confidence"].(json.Number)
	confidence, numberErr := number.Float64()
	version := recoveryString(answer, "strategy_version")
	contractID := recoveryString(answer, "contract_id")
	month := openingWeaknessMonth.FindStringSubmatch(contractID)
	if answer["status"] != "ready" || !isNumber || numberErr != nil || confidence < 0 || confidence > 1 || month == nil || !recoveryID.MatchString(version) || recoveryString(answer, "regime") == "" {
		return signalCash("opening_weakness_ready_invalid")
	}
	contracts, failure := c.txContracts(ctx, day)
	if failure != "" {
		return signalCash(failure)
	}
	code, ok := txContractForMonth(contracts, month[1])
	if !ok {
		return signalCash("opening_weakness_contracts_invalid")
	}
	windowHost := filepath.Join(c.paperRoot(), "workspace", "data", "market", "realtime", openingWeaknessWindowName(day))
	windowContainer := containerWorkspace + "/data/market/realtime/" + openingWeaknessWindowName(day)
	if !openingWindowCached(windowHost, day, code) {
		if info, err := os.Lstat(windowHost); err == nil && !info.Mode().IsRegular() {
			return signalCash("opening_window_path_invalid")
		}
		if err := os.Remove(windowHost); err != nil && !os.IsNotExist(err) {
			return signalCash("opening_window_path_invalid")
		}
		if _, failed, exit, err := c.paperHostTool(ctx, "market", "opening-window", "--product", "TX", "--contract", code, "--date", day, "--through", openingWeaknessThrough, "--context", nightMarketContext, "--format", "json", "--output", windowContainer); err != nil {
			// The control record keeps why the window was unavailable: on
			// 2026-11-12 the first live read failed and nothing said which
			// of the Tool's reasons it was.
			c.recovery.emit(openingWeaknessEvent+".window", openingWindowFailureCode(failed, err), exit, openingWindowFailureDetails(failed))
			// Only this request owns the newly written failure artifact.
			_ = os.Remove(windowHost)
			return signalCash("opening_window_unavailable")
		}
		if !openingWindowCached(windowHost, day, code) {
			_ = os.Remove(windowHost)
			return signalCash("opening_window_invalid")
		}
	}
	if !c.openingWeaknessInTime(work) {
		return signalCash("outside_entry_minute")
	}
	result, runErr := c.paperExec(ctx, 50*time.Second, nil, runtimeEntrypoint, "/opt/venv/bin/python", containerRepository+"/tools/backtest/bin/backtest.py", "signal", "--strategy", openingWeaknessStrategyID, "--version", version, "--data", "TMF", "--config", openingWeaknessConfig, "--as-of", day, "--allow-prospective-as-of", "--opening-window", windowContainer)
	if runErr != nil || result.ExitCode != 0 {
		return signalCash("opening_weakness_signal_failed")
	}
	_, value, err := toolEnvelope(result)
	data := recoveryMap(value["data"])
	signal := recoveryMap(data["signal"])
	if err != nil || value["status"] != "ok" || data["strategy_id"] != openingWeaknessStrategyID || data["strategy_version"] != version || signal["as_of"] != day || data["execution_authorized"] != false || data["risk_approved"] != false {
		return signalCash("opening_weakness_signal_invalid")
	}
	switch signal["raw_signal"] {
	case "flat":
		judgment.rawSignal, judgment.effectiveSignal = "flat", "flat"
		reason := recoveryString(signal, "decision_reason")
		if !recoveryHas(openingWeaknessFlatReasons, reason) {
			reason = "opening_weakness_signal_invalid"
		}
		return signalCash(reason)
	case "short":
		judgment.rawSignal, judgment.effectiveSignal = "short", "short"
	default:
		return signalCash("opening_weakness_signal_invalid")
	}
	if signal["decision_reason"] != "signal_short" || recoveryString(signal, "signal_contract") != "TXF"+month[1] {
		return signalCash("opening_weakness_signal_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	if !c.openingWeaknessInTime(work) {
		return signalCash("outside_entry_minute")
	}
	file := recoveryObject{"portfolio_signal_schema_version": 1, "observed_at": c.now().Format(time.RFC3339Nano), "simulation": true, "live_effect": "none", "side": "Sell"}
	for _, key := range multiDayReadyKeys {
		file[key] = answer[key]
	}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + day + "-opening-weakness.json"
	if err = c.publishSignal(c.recovery.containerPath(containerPath), file); err != nil {
		return signalCash(safeReason(err, "opening_weakness_signal_publish_failed"))
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	if !c.openingWeaknessInTime(work) {
		return signalCash("outside_entry_minute")
	}
	// From here the Runtime owns the outcome: it re-derives the minute, the
	// front contract and the short side, a Risk rejection is a recorded
	// terminal, and an unknown terminal keeps the command intent.
	opened, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(opened, "status"), entryRiskReason(opened, "signal_short")
	judgment.reason, judgment.entered = judgmentForOpen(opened, err)
	c.queueJudgment(judgment)
	return step, err
}

// closeOpeningWeakness retires D1's own lot at its frozen exit; the Runtime
// answers not_held without a Broker call when D1 holds nothing.
func (c *Controller) closeOpeningWeakness(ctx context.Context, work paperday.PortfolioWork) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Status: "succeeded", Session: work.Session, TradingDate: work.TradingDate}
	if work.Session != "day" || work.CloseReason != "strategy_exit" {
		return step, fail("control_work_invalid")
	}
	value, err := c.recovery.runtime(ctx, "close-opening-weakness", "--session", "day", "--trading-date", work.TradingDate)
	if err != nil {
		return step, err
	}
	if state := recoveryString(value, "status"); state != "" {
		step.Status = state
	}
	if strings.TrimSpace(recoveryString(value, "strategy_id")) != openingWeaknessStrategyID || value["simulation"] != true || value["live_effect"] != "none" {
		return step, fail("opening_weakness_close_invalid")
	}
	return step, nil
}

// openingWindowFailureCode names why `market opening-window` failed, from a
// fixed vocabulary only: the Tool's message and any other text never reach the
// control record.
func openingWindowFailureCode(envelope recoveryObject, err error) string {
	known := strings.Fields("opening_window_through_invalid opening_window_incomplete opening_window_value_invalid opening_window_ohlc_invalid opening_window_not_unique opening_window_bar_missing opening_window_date_not_current context_required invalid_context realtime_market_context_not_approved secret_unavailable sdk_unavailable market_data_service_error internal_error contract_not_found contract_delivery_month_invalid product_contracts_not_found session_kbars_invalid")
	if failure, ok := envelope["error"].(map[string]any); ok {
		if code, ok := failure["code"].(string); ok && recoveryHas(known, code) {
			return code
		}
		return "opening_window_tool_error_other"
	}
	return safeReason(err, "opening_window_tool_failed")
}

// A class name only: letters and underscores ending in Error, Exception or
// Timeout. Digits are refused so an identifier or a token can never pass.
var openingWindowExceptionName = regexp.MustCompile(`^_?[A-Za-z][A-Za-z_]{0,40}(Error|Exception|Timeout)$`)

// openingWindowFailureDetails keeps the step and the exception class the Tool
// reported for an unexpected failure. The step comes from a fixed list and the
// class name is a bare identifier, lowercased for the control record; the
// Tool's message never passes.
func openingWindowFailureDetails(envelope recoveryObject) map[string]any {
	failure, _ := envelope["error"].(map[string]any)
	details, _ := failure["details"].(map[string]any)
	out := map[string]any{}
	if stage, ok := details["failure_stage"].(string); ok && recoveryHas(strings.Fields("context session_login contract_lookup kbars_request contract_info window_build"), stage) {
		out["failure_stage"] = stage
	}
	if name, ok := details["exception_type"].(string); ok && openingWindowExceptionName.MatchString(name) {
		out["exception_type"] = strings.ToLower(strings.TrimPrefix(name, "_"))
	}
	if len(out) == 0 {
		return nil
	}
	return out
}
