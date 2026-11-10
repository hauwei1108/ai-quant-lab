package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func (c *Controller) runWork(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Status: "succeeded", Session: work.Session, TradingDate: work.TradingDate}
	if work.Session != "day" && work.Session != "night" || !recoveryDate.MatchString(work.TradingDate) {
		return step, fail("control_work_invalid")
	}
	args := []string{"--session", work.Session, "--trading-date", work.TradingDate}
	switch work.Kind {
	case "open":
		if err := c.openGuard(ctx, work, b); err != nil {
			return step, err
		}
		if work.Session == "night" {
			return c.openNight(ctx, work, b)
		}
		_, err := c.runtime(ctx, "paper-day", "ensure-decision", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", "/var/lib/aiql/agent-paper-runtime-context.json")
		if err != nil {
			return step, err
		}
		if err := c.openGuard(ctx, work, b); err != nil {
			return step, err
		}
		value, err := c.openRuntime(ctx, work.DeadlineAt, "open-daily", "--selection-context", "/var/lib/aiql/agent-paper-runtime-context.json", "--trading-date", work.TradingDate)
		step.Status = recoveryString(value, "status")
		step.Reason = entryRiskReason(value, "")
		for _, judgment := range legJudgments(work.TradingDate, value, err) {
			c.queueJudgment(judgment)
		}
		return step, err
	case paperday.MultiDayOpenKind:
		return c.openMultiDay(ctx, work, b)
	case paperday.ChannelBreakoutOpenKind:
		return c.openMultiDayRule(ctx, work, b, channelBreakoutRule)
	case paperday.BasisDeviationOpenKind:
		return c.openMultiDayRule(ctx, work, b, basisDeviationRule)
	case paperday.BasisEvidenceKind:
		return c.captureBasisEvidence(ctx, work), nil
	case paperday.OpeningWeaknessOpenKind:
		return c.openOpeningWeakness(ctx, work, b)
	case paperday.OpeningWeaknessCloseKind:
		return c.closeOpeningWeakness(ctx, work)
	case "poll-risk":
		_, err := c.recovery.runtime(ctx, "poll-risk", args...)
		return step, err
	case "close":
		if work.CloseReason != "session_end" && work.CloseReason != "safety_flatten" {
			return step, fail("control_close_reason_invalid")
		}
		_, err := c.recovery.runtime(ctx, "close-day", append(args, "--close-reason", work.CloseReason)...)
		return step, err
	case "finalize":
		value, err := c.recovery.runtime(ctx, "close-session", args...)
		if err != nil {
			return step, err
		}
		if work.Session == "night" {
			if value["status"] != "session_closed" || value["day_lane_flat"] != true || value["pending_order"] != false {
				return step, fail("session_terminal_invalid")
			}
			raw := recoveryCanonical(value)
			observationCtx, cancel := context.WithTimeout(ctx, 10*time.Second)
			_, observationErr := c.recovery.runtime(observationCtx, "observe-night-session", "--trading-date", work.TradingDate, "--result-sha256", recoveryHash(bytes.TrimSpace(raw)))
			cancel()
			if observationErr != nil {
				step.Status, step.Reason = "session_closed_observation_pending", safeReason(observationErr, "night_observation_failed")
			}
		}
		if err = c.cleanSession(work.TradingDate, work.Session); err != nil {
			step.Reason = "transient_cleanup_failed"
			c.recovery.emit("portfolio.cleanup", "transient_cleanup_failed", 1, nil)
		}
		return step, nil
	default:
		return step, fail("control_work_invalid")
	}
}

func (c *Controller) expectedFlags(b Binding) []string {
	return []string{"--release-id", b.ReleaseID, "--context-sha256", b.ContextSHA256, "--program-sha256", b.ProgramSHA256, "--image-digest", b.ImageDigest}
}

func lastObject(raw []byte) []byte {
	raw = bytes.TrimSpace(raw)
	if i := bytes.LastIndexByte(raw, '\n'); i >= 0 {
		raw = bytes.TrimSpace(raw[i+1:])
	}
	return raw
}

func (c *Controller) nightInputCash(ctx context.Context, work paperday.PortfolioWork, b Binding, stage, code string) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "input_unavailable_cash", Reason: code}
	if _, err := c.recovery.InputCash(ctx, work.TradingDate); err != nil {
		return step, err
	}
	args := append(c.expectedFlags(b), "--trading-date", work.TradingDate, "--session", "night", "--failure-stage", stage, "--error-code", code)
	if _, err := c.control(ctx, "record-night-input-cash", nil, args...); err != nil {
		return step, err
	}
	return step, nil
}

func (c *Controller) openNight(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: "night", TradingDate: work.TradingDate, Status: "succeeded"}
	if _, err := c.recovery.runtime(ctx, "reconcile", "--session", "night", "--trading-date", work.TradingDate); err != nil {
		return step, err
	}
	signalDate := work.ScheduledAt.In(paperday.Taipei()).Format(time.DateOnly)
	produced, err := c.capability(ctx, "night-signal", 8*time.Minute, signalDate, work.TradingDate)
	if err != nil {
		stage, code := "night_signal", "tool_failed"
		var detail struct {
			Error struct{ Stage, Code string } `json:"error"`
		}
		if DecodeLastObject(produced.Stdout, &detail) == nil {
			if recoveryHas([]string{"night_instrument", "night_contracts", "night_session_evidence", "night_signal", "night_validation"}, detail.Error.Stage) {
				stage = detail.Error.Stage
			}
			if recoveryHas([]string{"tool_failed", "tool_timeout", "tool_unavailable", "invalid_response", "data_unavailable", "operational_session_evidence_invalid", "operational_session_evidence_incomplete", "operational_session_evidence_hash_mismatch", "operational_session_evidence_aggregate_mismatch"}, detail.Error.Code) {
				code = detail.Error.Code
			}
		}
		return c.nightInputCash(ctx, work, b, stage, code)
	}
	raw := lastObject(produced.Stdout)
	identity := agentpaper.NightSignalBinding{StrategyID: "tmf-day-price-shock-night-reversal", StrategyVersion: "0.2.0", SignalDate: signalDate}
	evidence, err := agentpaper.NewNightSignalEvidence(raw, identity)
	if err != nil {
		return c.nightInputCash(ctx, work, b, "night_validation", "invalid_response")
	}
	summary, err := evidence.Observation(identity)
	if err != nil || summary.OHLCComplete == nil || summary.Category == "unknown" {
		return c.nightInputCash(ctx, work, b, "night_validation", "invalid_response")
	}
	args := append(c.expectedFlags(b), "--trading-date", work.TradingDate, "--session", "night", "--signal-date", signalDate, "--strategy-id", identity.StrategyID, "--strategy-version", identity.StrategyVersion)
	if _, err = c.control(ctx, "record-night-signal", raw, args...); err != nil {
		return step, err
	}
	if summary.RawSignal == "flat" {
		step.Status, step.Reason = summary.Category, summary.DecisionReason
		return step, nil
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	var value struct {
		Data struct {
			Signal struct {
				Near string `json:"signal_near_contract"`
			} `json:"signal"`
		} `json:"data"`
	}
	if json.Unmarshal(raw, &value) != nil || !regexp.MustCompile(`^[0-9]{6}$`).MatchString(value.Data.Signal.Near) {
		return step, fail("night_contract_invalid")
	}
	side := "Buy"
	if summary.RawSignal == "short" {
		side = "Sell"
	}
	signal := recoveryObject{"portfolio_signal_schema_version": 1, "strategy_id": identity.StrategyID, "strategy_version": identity.StrategyVersion, "trading_date": work.TradingDate, "contract_id": "TMF" + value.Data.Signal.Near, "side": side, "observed_at": c.now().Format(time.RFC3339Nano), "regime": "Bull", "regime_confidence": 1.0, "simulation": true, "live_effect": "none"}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + work.TradingDate + "-night.json"
	hostPath := c.recovery.containerPath(containerPath)
	if err = c.publishSignal(hostPath, signal); err != nil {
		return step, err
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	// The existing Runtime rechecks quote/contract, pending intent, Risk and
	// immutable order identity. The signal observation above grants no order.
	result, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(result, "status"), entryRiskReason(result, summary.DecisionReason)
	return step, err
}

// multiDaySignalKeys is the exact shape the Runtime's month-end signal answer
// must have before the Host freezes it into a Portfolio signal file.
var multiDaySignalKeys = []string{"strategy_id", "strategy_version", "trading_date", "contract_id", "side", "regime", "regime_confidence"}

// openMultiDay runs the multi-day lane's month-end entry. The Runtime derives
// the signal from the exchange calendar, the product's expiry rule and the
// accepted premarket Regime (no price data); the Host only freezes that answer
// into a signal file and runs the same tracked open the night lane uses. Any
// failure before the tracked open is this lane's own cash day: it is recorded
// on the step and never stops the day lane's entry that follows in the tick.
func (c *Controller) openMultiDay(ctx context.Context, work paperday.PortfolioWork, b Binding) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "succeeded"}
	if work.Session != "day" {
		return step, fail("control_work_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	judgment := hostJudgment{tradingDate: work.TradingDate, strategyID: "tmf-turn-of-month-long", lane: "multi_day"}
	signalCash := func(reason string) (StepResult, error) {
		step.Status, step.Reason = "multi_day_signal_cash", reason
		c.recovery.emit("portfolio.multi_day_signal", reason, 0, nil)
		judgment.reason = reason
		c.queueJudgment(judgment)
		return step, nil
	}
	answer, err := c.recovery.runtime(ctx, "month-end-signal", "--trading-date", work.TradingDate)
	if err != nil {
		return signalCash(safeReason(err, "month_end_signal_failed"))
	}
	if answer["simulation"] != true || answer["live_effect"] != "none" || answer["broker_order_created"] != false || answer["transaction_authority"] != false || recoveryString(answer, "trading_date") != work.TradingDate {
		return signalCash("month_end_signal_invalid")
	}
	if version := recoveryString(answer, "strategy_version"); recoveryID.MatchString(version) {
		judgment.version = version
	}
	if answer["status"] == "cash" {
		reason := recoveryString(answer, "reason")
		if reason == "not_last_trading_date_of_month" {
			judgment.rawSignal, judgment.effectiveSignal = "flat", "flat"
		}
		if !recoveryHas([]string{"trading_date_not_current_day_session", "not_last_trading_date_of_month", "expiry_unverified", "expiry_too_close", "pending_order", "multi_day_lane_occupied", "multi_day_lane_full", "exit_identity_used_this_cycle", "regime_unavailable", "regime_not_eligible"}, reason) {
			reason = "month_end_signal_invalid"
		}
		return signalCash(reason)
	}
	number, isNumber := answer["regime_confidence"].(json.Number)
	confidence, numberErr := number.Float64()
	if answer["status"] != "signal" || !isNumber || numberErr != nil || confidence < 0 || confidence > 1 || answer["side"] != "Buy" || !regexp.MustCompile(`^TMF[0-9]{6}$`).MatchString(recoveryString(answer, "contract_id")) || !recoveryID.MatchString(recoveryString(answer, "strategy_id")) || !recoveryID.MatchString(recoveryString(answer, "strategy_version")) || recoveryString(answer, "regime") == "" {
		return signalCash("month_end_signal_invalid")
	}
	signal := recoveryObject{"portfolio_signal_schema_version": 1, "observed_at": c.now().Format(time.RFC3339Nano), "simulation": true, "live_effect": "none"}
	for _, key := range multiDaySignalKeys {
		signal[key] = answer[key]
	}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + work.TradingDate + "-multi-day.json"
	if err = c.publishSignal(c.recovery.containerPath(containerPath), signal); err != nil {
		return signalCash(safeReason(err, "multi_day_signal_publish_failed"))
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	// From here the Runtime owns the outcome: a Risk rejection is a recorded
	// terminal, an unknown terminal keeps the command intent and blocks every
	// later open in this tick, exactly as for the night lane.
	judgment.rawSignal, judgment.effectiveSignal = "long", "long"
	result, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(result, "status"), entryRiskReason(result, "")
	judgment.reason, judgment.entered = judgmentForOpen(result, err)
	c.queueJudgment(judgment)
	return step, err
}

// multiDayRule is one frozen multi-day research rule the Host runs in the day
// entry minute: the Runtime readiness action, the backtest Signal Runtime
// config, the signal file it publishes and the bounded names of its cash
// reasons. The rules differ only in these facts.
type multiDayRule struct {
	strategyID, readyAction, config, signalSuffix, event, reasonPrefix, flatReason string
	// basisContract requires the signal's basis contract to be the Runtime's
	// front month, the study's basis_contract_mismatch skip.
	basisContract bool
}

// T1's and B1's frozen research rules and their Paper signal configs, run by
// the same backtest Signal Runtime the night lane uses.
var (
	channelBreakoutRule = multiDayRule{strategyID: "tmf-channel-breakout-long", readyAction: "channel-breakout-ready", config: containerWorkspace + "/research/cycles/research-20261101-batch-7/t1-paper-signal-0.1.0.yaml", signalSuffix: "channel-breakout", event: "portfolio.channel_breakout_signal", reasonPrefix: "channel_breakout", flatReason: "no_breakout"}
	basisDeviationRule  = multiDayRule{strategyID: "tmf-basis-deviation-long", readyAction: "basis-deviation-ready", config: containerWorkspace + "/research/cycles/research-20261101-batch-6/b1-paper-signal-0.1.0.yaml", signalSuffix: "basis-deviation", event: "portfolio.basis_deviation_signal", reasonPrefix: "basis_deviation", flatReason: "deviation_not_extreme", basisContract: true}
)

// multiDayFlatEvidenceReasons are the Signal Runtime's bounded flat answers
// for missing or insufficient evidence, carried as the cash reason.
var multiDayFlatEvidenceReasons = []string{"previous_completed_session_missing", "lookback_history_insufficient", "basis_input_missing", "basis_contract_mismatch"}

// multiDayReadyKeys is the exact shape of the Runtime's readiness answer the
// Host carries into a Portfolio signal file.
var multiDayReadyKeys = []string{"strategy_id", "strategy_version", "trading_date", "contract_id", "regime", "regime_confidence"}

// openMultiDayRule runs one frozen rule's multi-day entry. The Runtime first
// answers every condition it derives itself (current day session, front
// contract and expiry, the strategy's own lot, the lane's room, a pending
// order, the accepted premarket Regime); only then does the Host run the
// frozen rule on completed sessions. A long answer becomes a signal file for
// the same tracked open the other lanes use, and the Runtime re-derives the
// side, contract and holding clock again before any Broker or Risk call.
// Every failure before the tracked open is this strategy's own cash day.
func (c *Controller) openMultiDayRule(ctx context.Context, work paperday.PortfolioWork, b Binding, rule multiDayRule) (StepResult, error) {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "succeeded"}
	if work.Session != "day" {
		return step, fail("control_work_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	judgment := hostJudgment{tradingDate: work.TradingDate, strategyID: rule.strategyID, lane: "multi_day"}
	signalCash := func(reason string) (StepResult, error) {
		step.Status, step.Reason = "multi_day_signal_cash", reason
		c.recovery.emit(rule.event, reason, 0, nil)
		judgment.reason = reason
		c.queueJudgment(judgment)
		return step, nil
	}
	answer, err := c.recovery.runtime(ctx, rule.readyAction, "--trading-date", work.TradingDate)
	if err != nil {
		return signalCash(safeReason(err, rule.reasonPrefix+"_ready_failed"))
	}
	if answer["simulation"] != true || answer["live_effect"] != "none" || answer["broker_order_created"] != false || answer["transaction_authority"] != false || recoveryString(answer, "trading_date") != work.TradingDate || answer["strategy_id"] != rule.strategyID {
		return signalCash(rule.reasonPrefix + "_ready_invalid")
	}
	if version := recoveryString(answer, "strategy_version"); recoveryID.MatchString(version) {
		judgment.version = version
	}
	if answer["status"] == "cash" {
		reason := recoveryString(answer, "reason")
		if !recoveryHas([]string{"trading_date_not_current_day_session", "expiry_unverified", "expiry_too_close", "pending_order", "multi_day_lane_occupied", "multi_day_lane_full", "exit_identity_used_this_cycle", "regime_unavailable", "regime_not_eligible"}, reason) {
			reason = rule.reasonPrefix + "_ready_invalid"
		}
		return signalCash(reason)
	}
	number, isNumber := answer["regime_confidence"].(json.Number)
	confidence, numberErr := number.Float64()
	version := recoveryString(answer, "strategy_version")
	contractID := recoveryString(answer, "contract_id")
	if answer["status"] != "ready" || !isNumber || numberErr != nil || confidence < 0 || confidence > 1 || !regexp.MustCompile(`^TMF[0-9]{6}$`).MatchString(contractID) || !recoveryID.MatchString(version) || recoveryString(answer, "regime") == "" {
		return signalCash(rule.reasonPrefix + "_ready_invalid")
	}
	result, runErr := c.paperExec(ctx, 170*time.Second, nil, runtimeEntrypoint, "/opt/venv/bin/python", containerRepository+"/tools/backtest/bin/backtest.py", "signal", "--strategy", rule.strategyID, "--version", version, "--data", "TMF", "--config", rule.config, "--as-of", work.TradingDate, "--allow-prospective-as-of")
	if runErr != nil || result.ExitCode != 0 {
		return signalCash(rule.reasonPrefix + "_signal_failed")
	}
	_, value, err := toolEnvelope(result)
	data := recoveryMap(value["data"])
	signal := recoveryMap(data["signal"])
	if err != nil || value["status"] != "ok" || data["strategy_id"] != rule.strategyID || data["strategy_version"] != version || signal["as_of"] != work.TradingDate || data["execution_authorized"] != false || data["risk_approved"] != false {
		return signalCash(rule.reasonPrefix + "_signal_invalid")
	}
	switch signal["raw_signal"] {
	case "flat":
		// The frozen rule's own no-entry reason, or missing evidence named
		// as such, so a data outage is never recorded as a quiet market.
		judgment.rawSignal, judgment.effectiveSignal = "flat", "flat"
		reason := recoveryString(signal, "decision_reason")
		if reason != rule.flatReason && !recoveryHas(multiDayFlatEvidenceReasons, reason) {
			reason = rule.reasonPrefix + "_signal_invalid"
		}
		return signalCash(reason)
	case "long":
		judgment.rawSignal, judgment.effectiveSignal = "long", "long"
	default:
		return signalCash(rule.reasonPrefix + "_signal_invalid")
	}
	if rule.basisContract && "TMF"+recoveryString(signal, "basis_futures_contract") != contractID {
		return signalCash("basis_contract_mismatch")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	file := recoveryObject{"portfolio_signal_schema_version": 1, "observed_at": c.now().Format(time.RFC3339Nano), "simulation": true, "live_effect": "none", "side": "Buy"}
	for _, key := range multiDayReadyKeys {
		file[key] = answer[key]
	}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + work.TradingDate + "-" + rule.signalSuffix + ".json"
	if err = c.publishSignal(c.recovery.containerPath(containerPath), file); err != nil {
		return signalCash(safeReason(err, rule.reasonPrefix+"_signal_publish_failed"))
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	// From here the Runtime owns the outcome, exactly as for the month-end
	// entry: a Risk rejection is a recorded terminal, an unknown terminal
	// keeps the command intent and blocks every later open in this tick.
	opened, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(opened, "status"), entryRiskReason(opened, "")
	judgment.reason, judgment.entered = judgmentForOpen(opened, err)
	c.queueJudgment(judgment)
	return step, err
}

func entryRiskReason(result recoveryObject, fallback string) string {
	if result["status"] == "rejected" && result["risk_allowed"] == false && opsruntime.ValidPortfolioRiskRejection(recoveryString(result, "risk_reason_code"), recoveryString(result, "risk_state")) {
		return recoveryString(result, "risk_reason_code")
	}
	if legs, ok := result["legs"].([]any); ok && (result["status"] == "rejected" || result["status"] == "not_opened") {
		for _, raw := range legs {
			leg := recoveryMap(raw)
			if leg["state"] == "rejected" && opsruntime.ValidPortfolioRiskRejection(recoveryString(leg, "risk_reason_code"), recoveryString(leg, "risk_state")) {
				return recoveryString(leg, "risk_reason_code")
			}
		}
	}
	return fallback
}

func (c *Controller) openGuard(ctx context.Context, work paperday.PortfolioWork, binding Binding) error {
	if ctx.Err() != nil {
		return fail("open_cancelled")
	}
	if work.Kind != "open" && work.Kind != paperday.MultiDayOpenKind && work.Kind != paperday.ChannelBreakoutOpenKind && work.Kind != paperday.BasisDeviationOpenKind && work.Kind != paperday.OpeningWeaknessOpenKind || work.ScheduledAt.IsZero() || work.DeadlineAt.IsZero() || !work.DeadlineAt.Equal(work.ScheduledAt.Add(paperday.PortfolioTickTimeout)) || c.now().Before(work.ScheduledAt) || !c.now().Before(work.DeadlineAt) {
		return fail("open_deadline_expired")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	if recoveryExists(c.recovery.evidenceInvalidPath()) {
		return fail("runtime_evidence_invalid")
	}
	plan, err := c.plan(ctx)
	if err != nil {
		return err
	}
	if plan.Binding != binding {
		return fail("portfolio_binding_changed")
	}
	if hash, err := recoveryDigest(c.recovery.contextPath); err != nil || hash != binding.ContextSHA256 {
		return fail("portfolio_context_changed")
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	if !c.now().Before(work.DeadlineAt) {
		return fail("open_deadline_expired")
	}
	return nil
}

func (c *Controller) publishSignal(path string, value recoveryObject) error {
	if info, err := os.Lstat(path); err == nil {
		if !info.Mode().IsRegular() {
			return fail("night_signal_path_invalid")
		}
		raw, err := recoveryRead(path, 32*1024)
		if err != nil {
			return err
		}
		existing, err := recoveryJSON(raw)
		if err != nil {
			return err
		}
		// Repeated wake-ups retain the original timestamp and bytes. They may
		// reuse an identical signal but cannot revise its frozen identity.
		delete(existing, "observed_at")
		expected := recoveryClone(value)
		delete(expected, "observed_at")
		if !recoveryEqual(existing, expected) {
			return fail("night_signal_conflict")
		}
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0770); err != nil {
		return fail("night_signal_path_invalid")
	}
	if c.cfg.ShareFile != nil {
		if err := c.cfg.ShareFile(filepath.Dir(path)); err != nil {
			return fail("night_signal_path_invalid")
		}
	}
	file, err := os.CreateTemp(filepath.Dir(path), ".night-signal-*")
	if err != nil {
		return fail("night_signal_conflict")
	}
	temporary := file.Name()
	defer os.Remove(temporary)
	_, writeErr := file.Write(recoveryCanonical(value))
	syncErr := file.Sync()
	closeErr := file.Close()
	if writeErr != nil || syncErr != nil || closeErr != nil {
		return fail("night_signal_write_failed")
	}
	if c.cfg.ShareFile != nil {
		if err = c.cfg.ShareFile(temporary); err != nil {
			return fail("night_signal_write_failed")
		}
	}
	if err = os.Chmod(temporary, 0440); err != nil {
		return fail("night_signal_write_failed")
	}
	// Atomic no-replace publication: a crash cannot expose partial canonical
	// bytes or overwrite an earlier signal frozen by another invocation.
	if err = os.Link(temporary, path); err != nil {
		return fail("night_signal_conflict")
	}
	return nil
}

func recoveryClone(value recoveryObject) recoveryObject {
	out := recoveryObject{}
	for key, item := range value {
		out[key] = item
	}
	return out
}
