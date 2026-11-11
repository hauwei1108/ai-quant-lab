package papercontrol

import (
	"context"
	"encoding/json"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// The multi-day lane's entries are data (plan B2): the Runtime lists the
// active program's multi-day strategies and answers each one's readiness from
// its Context (entry kind, frozen Signal Runtime config, generator rule); the
// Host runs the same loop for every one of them and never names a strategy.
// Each strategy's entry is its own cash day when it fails before the tracked
// open; an unknown open terminal stops the tick like any unknown order.

// multiDayEntries are the entry kinds the Runtime answers for and the Host
// can run: a month-end generator's "signal" is the whole entry; a
// signal_runtime "ready" still needs the frozen rule the Host runs with the
// Context's config.
var multiDayEntries = []string{"month_end_generator", "signal_runtime"}

// multiDayReadyCashReasons are the Runtime's bounded cash answers.
var multiDayReadyCashReasons = []string{"trading_date_not_current_day_session", "not_last_trading_date_of_month", "expiry_unverified", "expiry_too_close", "pending_order", "multi_day_lane_occupied", "multi_day_lane_full", "exit_identity_used_this_cycle", "regime_unavailable", "regime_not_eligible"}

// multiDayFlatEvidenceReasons are the Signal Runtime's bounded flat answers
// for missing or insufficient evidence, carried as the cash reason.
var multiDayFlatEvidenceReasons = []string{"previous_completed_session_missing", "lookback_history_insufficient", "basis_input_missing", "basis_contract_mismatch"}

// multiDayReadyKeys is the exact shape of the Runtime's readiness answer the
// Host carries into a Portfolio signal file.
var multiDayReadyKeys = []string{"strategy_id", "strategy_version", "trading_date", "contract_id", "regime", "regime_confidence"}

// multiDaySignalConfig is a frozen Signal Runtime config path inside the
// repository: relative, one of the paths a Context may bind, and no segment
// that is a dot step (every segment starts with a letter, digit, "_" or "-").
var multiDaySignalConfig = regexp.MustCompile(`^(workspace|rules|strategies/library)(/[A-Za-z0-9_-][A-Za-z0-9._-]*)+\.(yaml|yml|json)$`)

var multiDayContract = regexp.MustCompile(`^TMF[0-9]{6}$`)

// multiDayStrategy is one listed strategy of the lane, in the Owner's
// declared order.
type multiDayStrategy struct {
	id, version, entry string
}

// multiDayStrategyEvent is the control event stage of one strategy's entry,
// strategy.<id>.signal, or the lane's shared stage when the id is too long
// for a stage token.
func multiDayStrategyEvent(strategyID string) string {
	if stage := "strategy." + strategyID + ".signal"; controlToken.MatchString(stage) {
		return stage
	}
	return "portfolio.multi_day_signal"
}

// openMultiDayLane runs every multi-day lane strategy's entry in the day entry
// minute, in roster order, before the day lots are judged against the lane.
// The Runtime names the strategies; a listing the Host cannot trust is the
// whole lane's cash day with one step and no judgment, because no strategy
// can be named for one.
func (c *Controller) openMultiDayLane(ctx context.Context, work paperday.PortfolioWork, b Binding) ([]StepResult, error) {
	lane := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "succeeded"}
	if work.Session != "day" {
		return []StepResult{lane}, fail("control_work_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return []StepResult{lane}, err
	}
	laneCash := func(reason string) ([]StepResult, error) {
		lane.Status, lane.Reason = "multi_day_signal_cash", reason
		c.recovery.emit("portfolio.multi_day_strategies", reason, 0, nil)
		return []StepResult{lane}, nil
	}
	listed, err := c.recovery.runtime(ctx, "multi-day-strategies", "--trading-date", work.TradingDate)
	if err != nil {
		return laneCash(safeReason(err, "multi_day_strategies_failed"))
	}
	strategies, ok := multiDayStrategies(listed)
	if !ok {
		return laneCash("multi_day_strategies_invalid")
	}
	steps := []StepResult{}
	for _, strategy := range strategies {
		step, err := c.openMultiDayStrategy(ctx, work, b, strategy)
		steps = append(steps, step)
		if err != nil {
			return steps, err
		}
	}
	return steps, nil
}

// multiDayStrategies reads the Runtime's listing: observed, simulated, no
// order and no authority, every strategy with a bounded id, version and a
// known entry kind, no id twice.
func multiDayStrategies(listed recoveryObject) ([]multiDayStrategy, bool) {
	if listed["status"] != "observed" || listed["simulation"] != true || listed["live_effect"] != "none" || listed["broker_order_created"] != false || listed["transaction_authority"] != false {
		return nil, false
	}
	items, ok := listed["strategies"].([]any)
	if !ok {
		return nil, false
	}
	seen := map[string]bool{}
	strategies := []multiDayStrategy{}
	for _, raw := range items {
		item := recoveryMap(raw)
		strategy := multiDayStrategy{id: recoveryString(item, "strategy_id"), version: recoveryString(item, "strategy_version"), entry: recoveryString(item, "entry")}
		if !recoveryID.MatchString(strategy.id) || !recoveryID.MatchString(strategy.version) || !recoveryHas(multiDayEntries, strategy.entry) || seen[strategy.id] {
			return nil, false
		}
		seen[strategy.id] = true
		strategies = append(strategies, strategy)
	}
	return strategies, true
}

// openMultiDayStrategy runs one strategy's entry. The Runtime first answers
// every condition it derives itself (current day session, the month end for
// a month-end generator, front contract and expiry under the Context's
// expiry rule, the strategy's own lot, the lane's room, a pending order, the
// accepted premarket Regime); for a signal_runtime strategy the Host then
// runs the frozen rule on completed sessions with the Context's config. A
// long answer becomes a signal file for the same tracked open the other
// lanes use, and the Runtime re-derives the side, contract and holding clock
// again before any Broker or Risk call. Every failure before the tracked
// open is this strategy's own cash day, recorded as its judgment.
func (c *Controller) openMultiDayStrategy(ctx context.Context, work paperday.PortfolioWork, b Binding, strategy multiDayStrategy) (StepResult, error) {
	step := StepResult{Kind: work.Kind, StrategyID: strategy.id, Session: work.Session, TradingDate: work.TradingDate, Status: "succeeded"}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	judgment := hostJudgment{tradingDate: work.TradingDate, strategyID: strategy.id, version: strategy.version, lane: "multi_day"}
	signalCash := func(reason string) (StepResult, error) {
		step.Status, step.Reason = "multi_day_signal_cash", reason
		c.recovery.emit(multiDayStrategyEvent(strategy.id), reason, 0, map[string]any{"strategy_id": strategy.id, "entry": strategy.entry})
		judgment.reason = reason
		c.queueJudgment(judgment)
		return step, nil
	}
	answer, err := c.recovery.runtime(ctx, "strategy-ready", "--strategy-id", strategy.id, "--trading-date", work.TradingDate)
	if err != nil {
		return signalCash(safeReason(err, "strategy_ready_failed"))
	}
	if answer["simulation"] != true || answer["live_effect"] != "none" || answer["broker_order_created"] != false || answer["transaction_authority"] != false || recoveryString(answer, "trading_date") != work.TradingDate || answer["strategy_id"] != strategy.id || answer["strategy_version"] != strategy.version || answer["entry"] != strategy.entry {
		// The answer must be about the listed strategy, version and entry
		// kind, so a signal file can never open another Context of the id.
		return signalCash("strategy_ready_invalid")
	}
	if answer["status"] == "cash" {
		reason := recoveryString(answer, "reason")
		if reason == "not_last_trading_date_of_month" {
			// The month-end generator's own no-entry day, the rule itself
			// saying flat, not an entry condition failing.
			judgment.rawSignal, judgment.effectiveSignal = "flat", "flat"
		}
		if !recoveryHas(multiDayReadyCashReasons, reason) {
			reason = "strategy_ready_invalid"
		}
		return signalCash(reason)
	}
	number, isNumber := answer["regime_confidence"].(json.Number)
	confidence, numberErr := number.Float64()
	version := recoveryString(answer, "strategy_version")
	contractID := recoveryString(answer, "contract_id")
	if !isNumber || numberErr != nil || confidence < 0 || confidence > 1 || !multiDayContract.MatchString(contractID) || !recoveryID.MatchString(version) || recoveryString(answer, "regime") == "" {
		return signalCash("strategy_ready_invalid")
	}
	switch strategy.entry {
	case "month_end_generator":
		if answer["status"] != "signal" || answer["side"] != "Buy" {
			return signalCash("strategy_ready_invalid")
		}
	case "signal_runtime":
		if answer["status"] != "ready" {
			return signalCash("strategy_ready_invalid")
		}
		if reason, long := c.runMultiDaySignal(ctx, work, strategy, version, answer); !long {
			if reason != "signal_runtime_failed" && reason != "signal_runtime_invalid" {
				judgment.rawSignal, judgment.effectiveSignal = "flat", "flat"
			}
			return signalCash(reason)
		}
	default:
		return signalCash("strategy_ready_invalid")
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	file := recoveryObject{"portfolio_signal_schema_version": 1, "observed_at": c.now().Format(time.RFC3339Nano), "simulation": true, "live_effect": "none", "side": "Buy"}
	for _, key := range multiDayReadyKeys {
		file[key] = answer[key]
	}
	containerPath := "/opt/aiql/workspace/automation/portfolio-signals/" + work.TradingDate + "-" + strategy.id + ".json"
	if err = c.publishSignal(c.recovery.containerPath(containerPath), file); err != nil {
		return signalCash(safeReason(err, "signal_publish_failed"))
	}
	if err := c.openGuard(ctx, work, b); err != nil {
		return step, err
	}
	// From here the Runtime owns the outcome: a Risk rejection is a recorded
	// terminal, an unknown terminal keeps the command intent and blocks every
	// later open in this tick, exactly as for the night lane.
	judgment.rawSignal, judgment.effectiveSignal = "long", "long"
	opened, err := c.openRuntime(ctx, work.DeadlineAt, "open", "--portfolio-signal", containerPath)
	step.Status, step.Reason = recoveryString(opened, "status"), entryRiskReason(opened, "")
	judgment.reason, judgment.entered = judgmentForOpen(opened, err)
	c.queueJudgment(judgment)
	return step, err
}

// runMultiDaySignal runs a signal_runtime strategy's frozen rule with the
// config the Runtime's answer names, on completed sessions only. It returns
// long, or the bounded cash reason: the rule's own flat reason, missing
// evidence named as such (so a data outage is never recorded as a quiet
// market), or the tool failing or answering outside its contract.
func (c *Controller) runMultiDaySignal(ctx context.Context, work paperday.PortfolioWork, strategy multiDayStrategy, version string, answer recoveryObject) (string, bool) {
	config, flatReason, contractCheck := recoveryString(answer, "signal_config"), recoveryString(answer, "flat_reason"), recoveryString(answer, "contract_check")
	if !multiDaySignalConfig.MatchString(config) || !publicCodePattern.MatchString(flatReason) || contractCheck != "" && contractCheck != "basis_front_month" {
		return "strategy_ready_invalid", false
	}
	result, runErr := c.paperExec(ctx, 170*time.Second, nil, runtimeEntrypoint, "/opt/venv/bin/python", containerRepository+"/tools/backtest/bin/backtest.py", "signal", "--strategy", strategy.id, "--version", version, "--data", "TMF", "--config", containerRepository+"/"+config, "--as-of", work.TradingDate, "--allow-prospective-as-of")
	if runErr != nil || result.ExitCode != 0 {
		return "signal_runtime_failed", false
	}
	_, value, err := toolEnvelope(result)
	data := recoveryMap(value["data"])
	signal := recoveryMap(data["signal"])
	if err != nil || value["status"] != "ok" || data["strategy_id"] != strategy.id || data["strategy_version"] != version || signal["as_of"] != work.TradingDate || data["execution_authorized"] != false || data["risk_approved"] != false {
		return "signal_runtime_invalid", false
	}
	switch signal["raw_signal"] {
	case "flat":
		reason := recoveryString(signal, "decision_reason")
		if reason != flatReason && !recoveryHas(multiDayFlatEvidenceReasons, reason) {
			return "signal_runtime_invalid", false
		}
		return reason, false
	case "long":
	default:
		return "signal_runtime_invalid", false
	}
	if contractCheck == "basis_front_month" && "TMF"+recoveryString(signal, "basis_futures_contract") != recoveryString(answer, "contract_id") {
		return "basis_contract_mismatch", false
	}
	return "", true
}
