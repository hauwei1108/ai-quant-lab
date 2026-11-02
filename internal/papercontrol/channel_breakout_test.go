package papercontrol

import (
	"encoding/json"
	"os"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// channelBreakoutCashAnswer is the Runtime's readiness answer on a day T1
// may not enter; fixtures that do not exercise T1 return it.
func channelBreakoutCashAnswer(tradingDate string) map[string]any {
	return multiDayRuleCashAnswer(channelBreakoutRule, tradingDate)
}

func multiDayRuleCashAnswer(rule multiDayRule, tradingDate string) map[string]any {
	return map[string]any{"status": "cash", "reason": "regime_unavailable", "strategy_id": rule.strategyID, "strategy_version": "0.1.0", "trading_date": tradingDate, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
}

// multiDayRuleReadyFixture answers every multi-day rule's readiness action
// with that rule's cash answer; ok is false for any other command.
func multiDayRuleReadyFixture(action, tradingDate string) (map[string]any, bool) {
	for _, rule := range []multiDayRule{channelBreakoutRule, basisDeviationRule} {
		if action == rule.readyAction {
			return multiDayRuleCashAnswer(rule, tradingDate), true
		}
	}
	return nil, false
}

// channelFixture drives one 08:47 tick on 2026-11-27, an ordinary trading
// date: T1's entry runs, then the day lane's. Every Runtime and Signal
// Runtime answer is a fixture at the command boundary.
type channelFixture struct {
	*monthEndFixture
	rule                   multiDayRule
	ready                  map[string]any
	signal                 map[string]any
	signalExit             int
	readyCalls, signalRuns int
	channelOpens           int
	channelPublished       map[string]any
	signalArgs             []string
}

func newChannelFixture(t *testing.T) *channelFixture {
	t.Helper()
	return newMultiDayRuleFixture(t, channelBreakoutRule)
}

// newMultiDayRuleFixture drives the same tick with the given rule ready and
// every other multi-day rule answering cash.
func newMultiDayRuleFixture(t *testing.T, rule multiDayRule) *channelFixture {
	t.Helper()
	p := &channelFixture{monthEndFixture: newMonthEndFixture(t), rule: rule}
	p.f.now = time.Date(2026, 11, 27, 8, 47, 0, 0, paperday.Taipei())
	p.ready = map[string]any{"status": "ready", "strategy_id": rule.strategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "contract_id": "TMF202612", "regime": "Bear", "regime_confidence": 0.75, "trading_days_to_expiry": 13, "maximum_holding_trading_days": 11, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	p.signal = map[string]any{"as_of": "2026-11-27", "raw_signal": "long", "decision_reason": "signal_long", "signal_date": "2026-11-26"}
	base := p.f.override
	p.f.override = func(command Command) (CommandResult, bool) {
		if slices.Contains(command.Args, containerRepository+"/tools/backtest/bin/backtest.py") {
			p.signalRuns++
			p.signalArgs = command.Args
			if p.signalExit != 0 {
				return CommandResult{ExitCode: p.signalExit, Stderr: []byte("PRIVATE_SECRET")}, true
			}
			return recoveryTestObject(map[string]any{"schema_version": "1", "tool": "backtest", "command": "signal", "status": "ok", "data": map[string]any{"strategy_id": p.rule.strategyID, "strategy_version": "0.1.0", "signal": p.signal, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false}}), true
		}
		switch action := decisionCommand(command.Args, "paper-portfolio"); action {
		case p.rule.readyAction:
			p.readyCalls++
			if decisionArg(command.Args, "--trading-date") != "2026-11-27" {
				p.t.Fatal("readiness asked for the wrong date", command.Args)
			}
			return recoveryTestObject(p.ready), true
		case "open":
			path := p.c.recovery.containerPath(decisionArg(command.Args, "--portfolio-signal"))
			if !strings.HasSuffix(path, "2026-11-27-"+p.rule.signalSuffix+".json") {
				return base(command)
			}
			p.channelOpens++
			if p.dayOpens != 0 {
				p.t.Fatal("multi-day entry ran after the day lane")
			}
			raw, err := os.ReadFile(path)
			if err != nil || json.Unmarshal(raw, &p.channelPublished) != nil {
				p.t.Fatal("published multi-day signal unreadable")
			}
			return recoveryTestObject(map[string]any{"status": "filled", "day_lane_flat": true, "multi_day_held": true, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}), true
		default:
			if answer, ok := multiDayRuleReadyFixture(action, decisionArg(command.Args, "--trading-date")); ok {
				return recoveryTestObject(answer), true
			}
		}
		return base(command)
	}
	return p
}

func TestChannelBreakoutTickRunsTheFrozenRuleOnlyAfterTheRuntimeIsReady(t *testing.T) {
	p := newChannelFixture(t)
	out, err := p.tick()
	if err != nil || len(out.Steps) != 3 || out.Steps[0].Kind != paperday.ChannelBreakoutOpenKind || out.Steps[0].Status != "filled" || out.Steps[1].Kind != paperday.BasisDeviationOpenKind || out.Steps[1].Status != "multi_day_signal_cash" || out.Steps[2].Kind != "open" || out.Steps[2].Status != "opened" {
		t.Fatalf("out=%+v err=%v", out, err)
	}
	if p.readyCalls != 1 || p.signalRuns != 1 || p.channelOpens != 1 || p.dayOpens != 1 || p.signalCalls != 0 {
		t.Fatalf("ready=%d signal=%d open=%d day=%d month=%d", p.readyCalls, p.signalRuns, p.channelOpens, p.dayOpens, p.signalCalls)
	}
	for _, want := range []string{"signal", "--strategy", channelBreakoutRule.strategyID, "--version", "0.1.0", "--data", "TMF", "--config", channelBreakoutRule.config, "--as-of", "2026-11-27", "--allow-prospective-as-of"} {
		if !slices.Contains(p.signalArgs, want) {
			t.Fatalf("signal run lacks %s: %v", want, p.signalArgs)
		}
	}
	// The signal file carries the Runtime's own contract and Regime, a fixed
	// long side and the Host's observation time; nothing from the tool.
	for key, want := range map[string]any{"portfolio_signal_schema_version": 1.0, "strategy_id": channelBreakoutRule.strategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "contract_id": "TMF202612", "side": "Buy", "regime": "Bear", "regime_confidence": 0.75, "simulation": true, "live_effect": "none"} {
		if p.channelPublished[key] != want {
			t.Fatalf("signal[%s]=%v want %v", key, p.channelPublished[key], want)
		}
	}
	if len(p.channelPublished) != 11 || p.channelPublished["observed_at"] == nil {
		t.Fatalf("signal shape changed: %v", p.channelPublished)
	}
}

func TestChannelBreakoutCashOrFailureIsThisStrategysOwnCashDay(t *testing.T) {
	for _, scenario := range []string{"multi_day_lane_full", "expiry_too_close", "exit_identity_used_this_cycle", "unknown_reason", "invalid_ready", "no_breakout", "previous_completed_session_missing", "flat_unknown_reason", "signal_failed", "signal_invalid", "other_strategy"} {
		t.Run(scenario, func(t *testing.T) {
			p := newChannelFixture(t)
			want, runs := scenario, 1
			switch scenario {
			case "multi_day_lane_full", "expiry_too_close", "exit_identity_used_this_cycle":
				p.ready = map[string]any{"status": "cash", "reason": scenario, "strategy_id": channelBreakoutRule.strategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				runs = 0
			case "unknown_reason":
				p.ready = map[string]any{"status": "cash", "reason": "PRIVATE_SECRET", "strategy_id": channelBreakoutRule.strategyID, "trading_date": "2026-11-27", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				want, runs = "channel_breakout_ready_invalid", 0
			case "invalid_ready":
				p.ready["transaction_authority"] = true
				want, runs = "channel_breakout_ready_invalid", 0
			case "other_strategy":
				p.ready["strategy_id"] = "tmf-turn-of-month-long"
				want, runs = "channel_breakout_ready_invalid", 0
			case "no_breakout":
				p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "no_breakout"
			case "previous_completed_session_missing":
				p.signal["raw_signal"], p.signal["decision_reason"] = "flat", scenario
			case "flat_unknown_reason":
				p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "PRIVATE_SECRET"
				want = "channel_breakout_signal_invalid"
			case "signal_failed":
				p.signalExit = 1
				want = "channel_breakout_signal_failed"
			case "signal_invalid":
				p.signal["raw_signal"] = "short"
				want = "channel_breakout_signal_invalid"
			}
			out, err := p.tick()
			if err != nil || len(out.Steps) != 3 || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[0].Reason != want || out.Steps[1].Kind != paperday.BasisDeviationOpenKind || out.Steps[2].Kind != "open" || out.Steps[2].Status != "opened" {
				t.Fatalf("out=%+v err=%v", out, err)
			}
			if p.signalRuns != runs || p.channelOpens != 0 || p.dayOpens != 1 || p.channelPublished != nil {
				t.Fatalf("cash answer reached the open: runs=%d opens=%d", p.signalRuns, p.channelOpens)
			}
		})
	}
}

func TestBasisDeviationTickRunsB1AfterT1AndPublishesItsOwnSignal(t *testing.T) {
	p := newMultiDayRuleFixture(t, basisDeviationRule)
	p.signal = map[string]any{"as_of": "2026-11-27", "raw_signal": "long", "decision_reason": "basis_deviation_extreme", "signal_date": "2026-11-26", "basis_futures_contract": "202612"}
	out, err := p.tick()
	if err != nil || len(out.Steps) != 3 || out.Steps[0].Kind != paperday.ChannelBreakoutOpenKind || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[1].Kind != paperday.BasisDeviationOpenKind || out.Steps[1].Status != "filled" || out.Steps[2].Kind != "open" || out.Steps[2].Status != "opened" {
		t.Fatalf("out=%+v err=%v", out, err)
	}
	if p.readyCalls != 1 || p.signalRuns != 1 || p.channelOpens != 1 || p.dayOpens != 1 {
		t.Fatalf("ready=%d signal=%d open=%d day=%d", p.readyCalls, p.signalRuns, p.channelOpens, p.dayOpens)
	}
	for _, want := range []string{"--strategy", basisDeviationRule.strategyID, "--config", basisDeviationRule.config, "--as-of", "2026-11-27"} {
		if !slices.Contains(p.signalArgs, want) {
			t.Fatalf("signal run lacks %s: %v", want, p.signalArgs)
		}
	}
	if p.channelPublished["strategy_id"] != basisDeviationRule.strategyID || p.channelPublished["contract_id"] != "TMF202612" || p.channelPublished["side"] != "Buy" || len(p.channelPublished) != 11 {
		t.Fatalf("B1 signal file: %v", p.channelPublished)
	}
}

func TestBasisDeviationCashIsB1sOwnCashDay(t *testing.T) {
	for _, scenario := range []string{"deviation_not_extreme", "basis_input_missing", "lookback_history_insufficient", "basis_contract_mismatch", "missing_basis_contract", "expiry_too_close"} {
		t.Run(scenario, func(t *testing.T) {
			p := newMultiDayRuleFixture(t, basisDeviationRule)
			p.signal = map[string]any{"as_of": "2026-11-27", "raw_signal": "long", "decision_reason": "basis_deviation_extreme", "signal_date": "2026-11-26", "basis_futures_contract": "202612"}
			want, runs := scenario, 1
			switch scenario {
			case "deviation_not_extreme", "basis_input_missing", "lookback_history_insufficient":
				p.signal["raw_signal"], p.signal["decision_reason"] = "flat", scenario
			case "basis_contract_mismatch":
				p.signal["basis_futures_contract"] = "202701"
			case "missing_basis_contract":
				delete(p.signal, "basis_futures_contract")
				want = "basis_contract_mismatch"
			case "expiry_too_close":
				p.ready = map[string]any{"status": "cash", "reason": scenario, "strategy_id": basisDeviationRule.strategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				runs = 0
			}
			out, err := p.tick()
			if err != nil || len(out.Steps) != 3 || out.Steps[1].Kind != paperday.BasisDeviationOpenKind || out.Steps[1].Status != "multi_day_signal_cash" || out.Steps[1].Reason != want || out.Steps[2].Status != "opened" {
				t.Fatalf("out=%+v err=%v", out, err)
			}
			if p.signalRuns != runs || p.channelOpens != 0 || p.dayOpens != 1 || p.channelPublished != nil {
				t.Fatalf("cash answer reached the open: runs=%d opens=%d", p.signalRuns, p.channelOpens)
			}
		})
	}
}
