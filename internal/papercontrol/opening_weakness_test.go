package papercontrol

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// openingFixture drives the 09:01 tick on 2026-11-27, an ordinary trading
// date: the minute's poll runs first, then D1's own entry. The Runtime, the Host
// Broker gateway's read-only market data and the Signal Runtime are fixtures
// at the command boundary.
type openingFixture struct {
	*monthEndFixture
	ready, signal                     map[string]any
	windowExit, signalExit            int
	lateAfter                         string
	readyCalls, windowCalls           int
	signalRuns, d1Opens, polls        int
	closes                            int
	closeAnswer                       map[string]any
	published                         map[string]any
	signalArgs, windowArgs, callOrder []string
}

func openingTXContracts() recoveryObject {
	return basisContractsEnvelope(basisTX("TXFL6", "202612", "2026/12/16"), basisTX("TXFA7", "202701", "2027/01/20"))
}

func openingWindowEnvelope(day, code string) recoveryObject {
	return recoveryObject{"tool": "market", "command": "opening-window", "status": "ok", "data": recoveryObject{"date": day, "product": "TX", "contract": code, "through": "09:00", "session": "day", "source": "sinopac_shioaji", "source_environment": "production_market_data", "completed": true, "read_only": true, "account_queries": false, "subscribe_trade": false, "order_effect": "none"}}
}

func newOpeningFixture(t *testing.T) *openingFixture {
	t.Helper()
	p := &openingFixture{monthEndFixture: newMonthEndFixture(t)}
	p.f.now = time.Date(2026, 11, 27, 9, 1, 2, 0, paperday.Taipei())
	p.ready = map[string]any{"status": "ready", "strategy_id": openingWeaknessStrategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "contract_id": "TMF202612", "regime": "Bull", "regime_confidence": 0.75, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	p.signal = map[string]any{"as_of": "2026-11-27", "raw_signal": "short", "decision_reason": "signal_short", "signal_contract": "TXF202612"}
	p.closeAnswer = map[string]any{"status": "strategy_closed", "strategy_id": openingWeaknessStrategyID, "close_reason": "strategy_exit", "simulation": true, "live_effect": "none"}
	host := func(container string) string { return p.c.recovery.containerPath(container) }
	base := p.f.override
	p.f.override = func(command Command) (CommandResult, bool) {
		text := " " + strings.Join(command.Args, " ") + " "
		switch {
		case strings.Contains(text, " quant-host-tool market contracts "):
			p.callOrder = append(p.callOrder, "contracts")
			out := host(decisionArg(command.Args, "--output"))
			_ = os.MkdirAll(filepath.Dir(out), 0o755)
			_ = os.WriteFile(out, recoveryCanonical(openingTXContracts()), 0o644)
			return CommandResult{Stdout: recoveryCanonical(openingTXContracts())}, true
		case strings.Contains(text, " quant-host-tool market opening-window "):
			p.windowCalls++
			p.windowArgs = command.Args
			p.callOrder = append(p.callOrder, "window")
			out := host(decisionArg(command.Args, "--output"))
			_ = os.MkdirAll(filepath.Dir(out), 0o755)
			if p.windowExit != 0 {
				failure := recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "opening_window_incomplete", "message": "PRIVATE_SECRET", "details": recoveryObject{"failure_stage": "kbars_request", "exception_type": "AttributeError", "note": "PRIVATE_NOTE"}}})
				_ = os.WriteFile(out, failure, 0o644)
				return CommandResult{ExitCode: p.windowExit, Stdout: failure}, true
			}
			envelope := openingWindowEnvelope(decisionArg(command.Args, "--date"), decisionArg(command.Args, "--contract"))
			_ = os.WriteFile(out, recoveryCanonical(envelope), 0o644)
			if p.lateAfter == "window" {
				p.f.now = time.Date(2026, 11, 27, 9, 2, 0, 0, paperday.Taipei())
			}
			return CommandResult{Stdout: recoveryCanonical(envelope)}, true
		case slices.Contains(command.Args, containerRepository+"/tools/backtest/bin/backtest.py"):
			p.signalRuns++
			p.signalArgs = command.Args
			p.callOrder = append(p.callOrder, "signal")
			if p.signalExit != 0 {
				return CommandResult{ExitCode: p.signalExit, Stderr: []byte("PRIVATE_SECRET")}, true
			}
			if p.lateAfter == "signal" {
				p.f.now = time.Date(2026, 11, 27, 9, 2, 0, 0, paperday.Taipei())
			}
			return recoveryTestObject(map[string]any{"schema_version": "1", "tool": "backtest", "command": "signal", "status": "ok", "data": map[string]any{"strategy_id": openingWeaknessStrategyID, "strategy_version": "0.1.0", "signal": p.signal, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false}}), true
		}
		switch decisionCommand(command.Args, "paper-portfolio") {
		case "opening-weakness-ready":
			p.readyCalls++
			p.callOrder = append(p.callOrder, "ready")
			if decisionArg(command.Args, "--trading-date") != "2026-11-27" {
				p.t.Fatal("readiness asked for the wrong date", command.Args)
			}
			return recoveryTestObject(p.ready), true
		case "open":
			path := p.c.recovery.containerPath(decisionArg(command.Args, "--portfolio-signal"))
			if !strings.HasSuffix(path, "2026-11-27-opening-weakness.json") {
				p.t.Fatal("D1 signal path", path)
			}
			p.d1Opens++
			p.callOrder = append(p.callOrder, "open")
			raw, err := os.ReadFile(path)
			if err != nil || json.Unmarshal(raw, &p.published) != nil {
				p.t.Fatal("published D1 signal unreadable")
			}
			return recoveryTestObject(map[string]any{"status": "filled", "day_lane_flat": false, "multi_day_held": false, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}), true
		case "poll-risk":
			p.polls++
			p.callOrder = append(p.callOrder, "poll")
			return recoveryTestObject(map[string]any{"status": "observed", "simulation": true, "live_effect": "none"}), true
		case "close-opening-weakness":
			p.closes++
			p.callOrder = append(p.callOrder, "close")
			if decisionArg(command.Args, "--session") != "day" || decisionArg(command.Args, "--trading-date") != "2026-11-27" {
				p.t.Fatal("D1 close asked for the wrong session", command.Args)
			}
			return recoveryTestObject(p.closeAnswer), true
		}
		return base(command)
	}
	return p
}

func (p *openingFixture) windowPath() string {
	return filepath.Join(p.c.paperRoot(), "workspace", "data", "market", "realtime", "tx-opening-window-2026-11-27.json")
}

func TestOpeningWeaknessTickShortsInItsEntryMinuteAfterThePoll(t *testing.T) {
	p := newOpeningFixture(t)
	out, err := p.tick()
	if err != nil || len(out.Steps) != 2 || out.Steps[0].Kind != "poll-risk" || out.Steps[1].Kind != paperday.OpeningWeaknessOpenKind || out.Steps[1].Status != "filled" {
		t.Fatalf("out=%+v err=%v", out, err)
	}
	if strings.Join(p.callOrder, ",") != "poll,ready,contracts,window,signal,open" {
		t.Fatalf("call order %v", p.callOrder)
	}
	// The window is the TX contract of the Runtime's TMF month, read through
	// the Host Broker gateway up to the 09:00 bar only.
	for _, want := range []string{"--product", "TX", "--contract", "TXFL6", "--date", "2026-11-27", "--through", "09:00", "--context", nightMarketContext} {
		if !slices.Contains(p.windowArgs, want) {
			t.Fatalf("window request lacks %s: %v", want, p.windowArgs)
		}
	}
	for _, want := range []string{"signal", "--strategy", openingWeaknessStrategyID, "--version", "0.1.0", "--data", "TMF", "--config", openingWeaknessConfig, "--as-of", "2026-11-27", "--allow-prospective-as-of", "--opening-window", containerWorkspace + "/data/market/realtime/tx-opening-window-2026-11-27.json"} {
		if !slices.Contains(p.signalArgs, want) {
			t.Fatalf("signal run lacks %s: %v", want, p.signalArgs)
		}
	}
	// The signal file carries the Runtime's own contract and Regime and a
	// fixed short side; nothing from the tool.
	for key, want := range map[string]any{"strategy_id": openingWeaknessStrategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "contract_id": "TMF202612", "side": "Sell", "regime": "Bull", "regime_confidence": 0.75, "simulation": true, "live_effect": "none"} {
		if p.published[key] != want {
			t.Fatalf("published %s=%v want %v (%v)", key, p.published[key], want, p.published)
		}
	}
}

func TestOpeningWeaknessCashDaysNeverOpenAndNeverStopThePoll(t *testing.T) {
	for _, tc := range []struct {
		name, reason string
		arrange      func(*openingFixture)
		signal, open bool
	}{
		{"runtime_cash", "day_lane_full", func(p *openingFixture) {
			p.ready = map[string]any{"status": "cash", "reason": "day_lane_full", "strategy_id": openingWeaknessStrategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
		}, false, false},
		{"opposite_held", "opposite_position_held", func(p *openingFixture) {
			p.ready = map[string]any{"status": "cash", "reason": "opposite_position_held", "strategy_id": openingWeaknessStrategyID, "strategy_version": "0.1.0", "trading_date": "2026-11-27", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
		}, false, false},
		{"flat_rule", "opening_not_weak", func(p *openingFixture) {
			p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "opening_not_weak"
		}, true, false},
		{"missing_history", "previous_completed_session_missing", func(p *openingFixture) {
			p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "previous_completed_session_missing"
		}, true, false},
		{"unknown_flat", "opening_weakness_signal_invalid", func(p *openingFixture) {
			p.signal["raw_signal"], p.signal["decision_reason"] = "flat", "PRIVATE_reason"
		}, true, false},
		{"long_answer", "opening_weakness_signal_invalid", func(p *openingFixture) { p.signal["raw_signal"] = "long" }, true, false},
		{"other_contract", "opening_weakness_signal_invalid", func(p *openingFixture) { p.signal["signal_contract"] = "TXF202701" }, true, false},
		{"signal_failed", "opening_weakness_signal_failed", func(p *openingFixture) { p.signalExit = 4 }, true, false},
		{"window_unavailable", "opening_window_unavailable", func(p *openingFixture) { p.windowExit = 4 }, false, false},
		{"late_after_window", "outside_entry_minute", func(p *openingFixture) { p.lateAfter = "window" }, false, false},
		{"late_after_signal", "outside_entry_minute", func(p *openingFixture) { p.lateAfter = "signal" }, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			p := newOpeningFixture(t)
			tc.arrange(p)
			out, err := p.tick()
			if err != nil || len(out.Steps) != 2 || out.Steps[0].Kind != "poll-risk" || out.Steps[1].Kind != paperday.OpeningWeaknessOpenKind || out.Steps[1].Status != "opening_weakness_cash" || out.Steps[1].Reason != tc.reason {
				t.Fatalf("out=%+v err=%v", out, err)
			}
			if (p.signalRuns != 0) != tc.signal || (p.d1Opens != 0) != tc.open || p.polls != 1 {
				t.Fatalf("signal=%d open=%d poll=%d order=%v", p.signalRuns, p.d1Opens, p.polls, p.callOrder)
			}
			if tc.name == "window_unavailable" {
				if _, err := os.Stat(p.windowPath()); !os.IsNotExist(err) {
					t.Fatal("a failed window request left its artifact")
				}
				page, err := readControlEvents(p.c.cfg, p.c.recovery.now().Format(time.DateOnly), 0)
				if err != nil {
					t.Fatal(err)
				}
				raw, _ := json.Marshal(page["events"])
				if !strings.Contains(string(raw), `"stage":"portfolio.opening_weakness_signal.window"`) || !strings.Contains(string(raw), `"error_code":"opening_window_incomplete"`) || !strings.Contains(string(raw), `"tool_exit_code":4`) || !strings.Contains(string(raw), `"failure_stage":"kbars_request"`) || !strings.Contains(string(raw), `"exception_type":"attributeerror"`) || strings.Contains(string(raw), "PRIVATE") {
					t.Fatalf("control events: %s", raw)
				}
			}
		})
	}
}

// A wake that reaches D1's entry work after its minute never asks the
// Runtime or the market: the day is cash, and no later minute replays it.
func TestOpeningWeaknessEntryIsNeverReplayedLater(t *testing.T) {
	p := newOpeningFixture(t)
	work := paperday.PortfolioWork{Kind: paperday.OpeningWeaknessOpenKind, Session: "day", TradingDate: "2026-11-27", ScheduledAt: time.Date(2026, 11, 27, 9, 1, 0, 0, paperday.Taipei())}
	work.DeadlineAt = work.ScheduledAt.Add(paperday.PortfolioTickTimeout)
	p.f.now = time.Date(2026, 11, 27, 9, 2, 1, 0, paperday.Taipei())
	if p.c.openingWeaknessInTime(work) {
		t.Fatal("09:02 counted as D1's entry minute")
	}
	for _, at := range []time.Time{time.Date(2026, 11, 27, 9, 2, 0, 0, paperday.Taipei()), time.Date(2026, 11, 27, 9, 30, 0, 0, paperday.Taipei())} {
		p.f.now = at
		out, err := p.tick()
		if err != nil || slices.ContainsFunc(out.Steps, func(step StepResult) bool { return step.Kind == paperday.OpeningWeaknessOpenKind }) {
			t.Fatalf("%s replayed D1: %+v err=%v", at.Format("15:04"), out, err)
		}
	}
	if p.readyCalls != 0 || p.windowCalls != 0 {
		t.Fatal("a later minute reached D1's readiness or market data")
	}
}

func TestOpeningWeaknessExitRunsAfterThePollFrom1340(t *testing.T) {
	for _, tc := range []struct {
		clock  string
		closes int
	}{{"13:39", 0}, {"13:40", 1}, {"13:42", 1}} {
		t.Run(tc.clock, func(t *testing.T) {
			p := newOpeningFixture(t)
			at, _ := time.ParseInLocation("2006-01-02 15:04", "2026-11-27 "+tc.clock, paperday.Taipei())
			p.f.now = at
			out, err := p.tick()
			if err != nil || p.closes != tc.closes {
				t.Fatalf("out=%+v err=%v closes=%d", out, err, p.closes)
			}
			if tc.closes == 1 && (strings.Join(p.callOrder, ",") != "poll,close" || out.Steps[1].Kind != paperday.OpeningWeaknessCloseKind || out.Steps[1].Status != "strategy_closed") {
				t.Fatalf("order=%v out=%+v", p.callOrder, out)
			}
		})
	}
	// An answer that names another strategy or a live effect is refused.
	p := newOpeningFixture(t)
	p.f.now = time.Date(2026, 11, 27, 13, 40, 0, 0, paperday.Taipei())
	p.closeAnswer["strategy_id"] = "tmf-turn-of-month-long"
	if _, err := p.tick(); err == nil {
		t.Fatal("a close answer for another strategy was accepted")
	}
}

// Only the Tool's own fixed reasons are named; anything else is a fixed token.
func TestOpeningWindowFailureCodeIsAFixedVocabulary(t *testing.T) {
	for _, tc := range []struct {
		envelope recoveryObject
		err      error
		want     string
	}{
		{recoveryObject{"error": map[string]any{"code": "opening_window_bar_missing"}}, fail("host_tool_failed"), "opening_window_bar_missing"},
		{recoveryObject{"error": map[string]any{"code": "internal_error"}}, fail("host_tool_failed"), "internal_error"},
		{recoveryObject{"error": map[string]any{"code": "market_data_service_error"}}, fail("host_tool_failed"), "market_data_service_error"},
		{recoveryObject{"error": map[string]any{"code": "PRIVATE_SECRET"}}, fail("host_tool_failed"), "opening_window_tool_error_other"},
		{recoveryObject{"error": map[string]any{"code": 7}}, fail("host_tool_failed"), "opening_window_tool_error_other"},
		{recoveryObject{"status": "ok"}, fail("host_tool_failed"), "host_tool_failed"},
		{nil, fail("host_tool_response_missing"), "host_tool_response_missing"},
		{nil, errors.New("PRIVATE"), "opening_window_tool_failed"},
	} {
		if got := openingWindowFailureCode(tc.envelope, tc.err); got != tc.want {
			t.Fatalf("%v %v: %s", tc.envelope, tc.err, got)
		}
	}
}

func TestOpeningWindowFailureDetailsAreFixedTokens(t *testing.T) {
	envelope := func(details map[string]any) recoveryObject {
		return recoveryObject{"error": map[string]any{"code": "internal_error", "details": details}}
	}
	got := openingWindowFailureDetails(envelope(map[string]any{"failure_stage": "session_login", "exception_type": "ShioajiTimeoutError", "message": "PRIVATE"}))
	if len(got) != 2 || got["failure_stage"] != "session_login" || got["exception_type"] != "shioajitimeouterror" {
		t.Fatalf("details: %v", got)
	}
	for _, details := range []map[string]any{nil, {"failure_stage": "PRIVATE stage", "exception_type": "not a class"}, {"failure_stage": 3, "exception_type": "a/b"}, {"exception_type": "A123456789"}, {"exception_type": "Token9Error"}} {
		if got := openingWindowFailureDetails(envelope(details)); got != nil {
			t.Fatalf("%v passed: %v", details, got)
		}
	}
	if got := openingWindowFailureDetails(envelope(map[string]any{"exception_type": "_InactiveRpcError"})); got["exception_type"] != "inactiverpcerror" {
		t.Fatalf("private class name: %v", got)
	}
	if openingWindowFailureDetails(nil) != nil {
		t.Fatal("a missing envelope produced details")
	}
}
