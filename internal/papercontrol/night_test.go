package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type nightQuoteProbe struct {
	agentpaperexecution.Broker
	quote agentpaper.MarketQuote
}

func (p *nightQuoteProbe) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	return p.quote, nil
}

type nightFixture struct {
	t                                                                             *testing.T
	f                                                                             *recoveryFixture
	c                                                                             *Controller
	plan                                                                          paperday.Plan
	calendar                                                                      tradingcalendar.Calendar
	binding                                                                       Binding
	raw                                                                           []byte
	toolFailure, orderFailure, recordFailure                                      bool
	quote                                                                         agentpaper.MarketQuote
	producerCalls, recorded, cashRecorded, runtimeOpens, orderAttempts, snapshots int
}

func newNightFixture(t *testing.T, side string) *nightFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.now = time.Date(2026, 10, 1, 15, 0, 0, 0, paperday.Taipei())
	f.active = true
	p := &nightFixture{t: t, f: f}
	source, _ := filepath.Abs("../..")
	var err error
	p.plan, _, err = paperday.LoadDaily(source)
	if err != nil {
		t.Fatal(err)
	}
	p.calendar, err = tradingcalendar.Load(filepath.Join(source, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	sha, err := recoveryDigest(f.r.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	p.binding = Binding{ReleaseID: "fixture-release", ContextSHA256: sha, ProgramSHA256: strings.Repeat("b", 64), ImageDigest: f.image}
	cfg := f.r.cfg
	cfg.Configuration = map[string]string{"INVOCATION_ID": strings.Repeat("a", 32)}
	p.c, err = NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	p.quote = agentpaper.MarketQuote{Verified: true, Contract: "TMFR1", DeliveryMonth: "202610", ObservedAt: f.now, Last: 45000}
	reason := "shock_below_threshold_cash"
	if side == "long" {
		reason = "negative_shock_intraday_long_next_session"
	}
	if side == "short" {
		reason = "positive_shock_intraday_short_next_session"
	}
	p.raw = recoveryCanonical(map[string]any{"schema_version": "1", "tool": "backtest", "command": "signal", "status": "ok", "error": nil, "data": map[string]any{"engine_id": "tx-day-price-shock-night-reversal", "strategy_id": "tmf-day-price-shock-night-reversal", "strategy_version": "0.2.0", "data_product": "TMF", "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "lifecycle_effect": "none", "signal": map[string]any{"as_of": "2026-10-01", "raw_signal": side, "decision_reason": reason, "effective_session": "next_exchange_trading_date_night_session_1500_to_0500", "execution_contract_rule": "same_explicit_near_contract_if_still_near_and_expiry_safe", "future_execution_prices_read": false, "regime_direction_evidence": "Bull", "signal_contract_eligible": true, "ohlc_complete": true, "reference_ready": true, "shock_triggered": side != "flat", "true_range_filter_passed": true, "regime_applicable_evidence": true, "signal_near_contract": "202610"}}})
	f.override = p.run
	return p
}
func (p *nightFixture) mutateSignal(change func(map[string]any)) {
	var v map[string]any
	_ = json.Unmarshal(p.raw, &v)
	change(v["data"].(map[string]any)["signal"].(map[string]any))
	p.raw = recoveryCanonical(v)
}
func (p *nightFixture) run(command Command) (CommandResult, bool) {
	if command.Name == p.c.cfg.Tools && len(command.Args) > 0 && command.Args[0] == "night-signal" {
		p.producerCalls++
		if p.f.locks.held[filepath.Join(p.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
			p.t.Fatal("night Tool held safety mutex")
		}
		if strings.Join(command.Args, ",") != "night-signal,2026-10-01,2026-10-02" {
			p.t.Fatal("physical/exchange dates mixed", command.Args)
		}
		if p.toolFailure {
			return CommandResult{ExitCode: 6, Stdout: []byte(`{"error":{"stage":"night_session_evidence","code":"data_unavailable","message":"PRIVATE_SECRET"}}`), Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return CommandResult{Stdout: append([]byte("PRIVATE_SDK_CHATTER\n"), p.raw...)}, true
	}
	if command.Name == "docker" && len(command.Args) > 0 && command.Args[0] == "inspect" && decisionArg(command.Args, "--format") == "{{.Id}}" {
		return CommandResult{Stdout: []byte(strings.Repeat("d", 64))}, true
	}
	switch decisionCommand(command.Args, "paper-control") {
	case "plan":
		work, err := p.plan.PortfolioWork(p.calendar, p.f.now)
		if err != nil {
			p.t.Fatal(err)
		}
		timers, err := p.plan.PortfolioTimers()
		if err != nil {
			p.t.Fatal(err)
		}
		return recoveryTestObject(planResponse{Status: "observed", Binding: p.binding, Plan: p.plan, Work: work, Timers: timers, ObservedAt: p.f.now, LiveEffect: "none"}), true
	case "record-night-signal":
		p.recorded++
		if !bytes.Equal(command.Input, bytes.TrimSpace(p.raw)) || decisionArg(command.Args, "--session") != "night" || decisionArg(command.Args, "--trading-date") != "2026-10-02" || decisionArg(command.Args, "--context-sha256") != p.binding.ContextSHA256 {
			p.t.Fatal("signal receipt changed original evidence or binding")
		}
		if p.recordFailure {
			return CommandResult{ExitCode: 1}, true
		}
		return recoveryTestObject(map[string]any{"status": "recorded"}), true
	case "record-night-input-cash":
		p.cashRecorded++
		if p.snapshots == 0 || decisionArg(command.Args, "--session") != "night" || decisionArg(command.Args, "--trading-date") != "2026-10-02" {
			p.t.Fatal("cash recorded before real recovery proof")
		}
		return recoveryTestObject(map[string]any{"status": "recorded"}), true
	}
	if strings.Contains(strings.Join(command.Args, " "), "simulation-snapshot") {
		p.snapshots++
	}
	if decisionCommand(command.Args, "paper-portfolio") == "open" {
		p.runtimeOpens++
		path := p.c.recovery.containerPath(decisionArg(command.Args, "--portfolio-signal"))
		raw, err := os.ReadFile(path)
		if err != nil {
			p.t.Fatal(err)
		}
		var value struct {
			Contract string `json:"contract_id"`
			Side     string `json:"side"`
			Date     string `json:"trading_date"`
		}
		if json.Unmarshal(raw, &value) != nil || value.Date != "2026-10-02" {
			p.t.Fatal("invalid frozen signal")
		}
		// This is the real Runtime entry-observation predicate. The Host must
		// propagate its refusal, not claim it never called the Runtime.
		_, err = agentpaperexecution.ObservePortfolioEntry(context.Background(), &nightQuoteProbe{quote: p.quote}, multidaypaper.NightSession, value.Date, value.Contract, func() time.Time { return p.f.now })
		if err != nil {
			return CommandResult{ExitCode: 1}, true
		}
		p.orderAttempts++ // Synthetic order boundary; no external Broker is used.
		if p.orderFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return recoveryTestObject(map[string]any{"status": "filled", "day_lane_flat": false, "multi_day_held": false, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}), true
	}
	return CommandResult{}, false
}
func (p *nightFixture) tick() (Outcome, error) {
	out, err := p.c.Tick(context.Background())
	raw, _ := json.Marshal(out)
	if strings.Contains(string(raw), "PRIVATE_") || err != nil && strings.Contains(err.Error(), "PRIVATE_") {
		p.t.Fatal("private Tool trace escaped")
	}
	p.f.assertNoToggle()
	p.f.assertClean()
	return out, err
}

func TestNightTickCashReasonsAndInvalidEvidenceStayDistinct(t *testing.T) {
	for _, scenario := range []string{"normal_cash", "insufficient_cash", "uncertain_cash", "tool_cash", "invalid_regime", "missing_ohlc"} {
		t.Run(scenario, func(t *testing.T) {
			p := newNightFixture(t, "flat")
			want := "normal_cash"
			switch scenario {
			case "insufficient_cash":
				p.mutateSignal(func(s map[string]any) {
					s["ohlc_complete"] = false
					s["decision_reason"] = "signal_ohlc_incomplete_cash"
				})
				want = "data_insufficient_cash"
			case "uncertain_cash":
				p.mutateSignal(func(s map[string]any) {
					s["regime_direction_evidence"] = "uncertain"
					s["regime_applicable_evidence"] = false
					s["decision_reason"] = "regime_cash"
				})
				want = "data_insufficient_cash"
			case "tool_cash":
				p.toolFailure = true
				want = "input_unavailable_cash"
			case "invalid_regime":
				p.mutateSignal(func(s map[string]any) { s["regime_direction_evidence"] = "PRIVATE_SECRET" })
				want = "input_unavailable_cash"
			case "missing_ohlc":
				p.mutateSignal(func(s map[string]any) { delete(s, "ohlc_complete") })
				want = "input_unavailable_cash"
			}
			out, err := p.tick()
			if err != nil || len(out.Steps) != 1 || out.Steps[0].Status != want || p.runtimeOpens != 0 || p.orderAttempts != 0 {
				t.Fatal(out, err)
			}
			if want == "input_unavailable_cash" {
				if p.cashRecorded != 1 || p.snapshots == 0 || p.recorded != 0 {
					t.Fatal("tool cash lacks snapshot proof")
				}
			} else if p.recorded != 1 || p.cashRecorded != 0 || p.snapshots != 0 {
				t.Fatal("validated flat signal became failed input")
			}
		})
	}
}
func TestNightTickOrderFailureNeverBecomesInputCash(t *testing.T) {
	for _, side := range []string{"long", "short"} {
		for _, failure := range []bool{false, true} {
			t.Run(side+map[bool]string{true: "_failure", false: "_ok"}[failure], func(t *testing.T) {
				p := newNightFixture(t, side)
				p.orderFailure = failure
				out, err := p.tick()
				if (err != nil) != failure || p.runtimeOpens != 1 || p.orderAttempts != 1 || p.recorded != 1 || p.cashRecorded != 0 || p.snapshots != 0 {
					t.Fatalf("order failure recast as data cash: %+v %v", out, err)
				}
				if recoveryExists(p.c.runtimeCommandPath()) != failure || recoveryExists(p.c.recovery.gate) != failure {
					t.Fatal("unknown order transport lost durable intent")
				}
			})
		}
	}
}
func TestNightTickRuntimeDeliveryAndFreshnessRefusalIsNotHostPreflight(t *testing.T) {
	for _, scenario := range []string{"delivery_changed", "stale_quote", "future_quote"} {
		t.Run(scenario, func(t *testing.T) {
			p := newNightFixture(t, "long")
			switch scenario {
			case "delivery_changed":
				p.quote.DeliveryMonth = "202611"
			case "stale_quote":
				p.quote.ObservedAt = p.f.now.Add(-6 * time.Minute)
			case "future_quote":
				p.quote.ObservedAt = p.f.now.Add(time.Second)
			}
			out, err := p.tick()
			if err == nil || p.runtimeOpens != 1 || p.orderAttempts != 0 || p.cashRecorded != 0 || p.recorded != 1 {
				t.Fatal("Runtime rejection was hidden or mislabeled", out, err)
			}
		})
	}
}
func TestNightTickInputCashUnknownSafetyAndReceiptFailureStayFailed(t *testing.T) {
	for _, scenario := range []string{"position_unknown", "orders_unknown", "reconcile_failed", "receipt_failed"} {
		t.Run(scenario, func(t *testing.T) {
			p := newNightFixture(t, "long")
			if scenario == "receipt_failed" {
				p.recordFailure = true
			} else {
				p.toolFailure = true
			}
			switch scenario {
			case "position_unknown":
				p.f.positions = 1
			case "orders_unknown":
				p.f.unknown = 1
			case "reconcile_failed":
				p.f.reconcileFail = true
			}
			out, err := p.tick()
			if err == nil || p.cashRecorded != 0 || p.runtimeOpens != 0 || p.orderAttempts != 0 {
				t.Fatal("unknown safety claimed cash", out, err)
			}
		})
	}
}
func TestNightTickHolidayHasNoProducerReconcileOrOpen(t *testing.T) {
	p := newNightFixture(t, "long")
	p.f.now = time.Date(2026, 10, 10, 15, 0, 0, 0, paperday.Taipei())
	out, err := p.tick()
	if err != nil || len(out.Steps) != 0 || p.producerCalls != 0 || p.runtimeOpens != 0 {
		t.Fatal(out, err)
	}
	for _, call := range p.f.calls {
		if decisionCommand(call.Args, "paper-portfolio") != "" {
			t.Fatal("holiday reached Runtime trading action", call.Args)
		}
	}
}

func TestNightRehearsalPublicDateWindowRemainsBounded(t *testing.T) {
	for _, tc := range []struct {
		day     string
		allowed bool
	}{{"2026-10-13", true}, {"2026-10-06", true}, {"2026-10-05", false}, {"2026-10-14", false}, {"2026-99-99", false}} {
		t.Run(tc.day, func(t *testing.T) {
			f := newDecisionFixture(t)
			calls := 0
			f.c.cfg.Runner = recoveryTestRunner(func(_ context.Context, command Command) (CommandResult, error) {
				if command.Name != f.c.cfg.Tools || len(command.Args) != 2 || command.Args[0] != "rehearse-night" {
					t.Fatal("unexpected rehearsal capability", command)
				}
				calls++
				return recoveryTestObject(map[string]any{"status": "night_input_rehearsal_passed", "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}), nil
			})
			_, err := f.c.Execute(context.Background(), []string{"rehearse", "night-input-" + tc.day})
			if (err == nil) != tc.allowed || calls != map[bool]int{true: 1, false: 0}[tc.allowed] {
				t.Fatalf("date admission differs: day=%s allowed=%v calls=%d error=%v", tc.day, tc.allowed, calls, err)
			}
		})
	}
}

func TestNightTickCloseKeepsVerifiedTerminalWhenReviewObservationFails(t *testing.T) {
	for _, failure := range []string{"none", "timeout", "rejected", "close_failed"} {
		t.Run(failure, func(t *testing.T) {
			p := newNightFixture(t, "flat")
			p.f.now = time.Date(2026, 10, 2, 4, 55, 0, 0, paperday.Taipei())
			var actions []string
			runner := recoveryTestRunner(func(ctx context.Context, command Command) (CommandResult, error) {
				switch action := decisionCommand(command.Args, "paper-portfolio"); action {
				case "close-session":
					actions = append(actions, action)
					if failure == "close_failed" {
						return CommandResult{ExitCode: 1}, nil
					}
					return recoveryTestObject(map[string]any{"status": "session_closed", "day_lane_flat": true, "pending_order": false, "simulation": true, "live_effect": "none"}), nil
				case "observe-night-session":
					actions = append(actions, action)
					effectiveBudget := command.Timeout
					if deadline, bounded := ctx.Deadline(); bounded && time.Until(deadline) < effectiveBudget {
						effectiveBudget = time.Until(deadline)
					}
					if effectiveBudget <= 0 || effectiveBudget > 10*time.Second {
						t.Fatalf("research observation has unbounded trading-path budget %s", effectiveBudget)
					}
					if failure == "timeout" {
						return CommandResult{}, context.DeadlineExceeded
					}
					if failure == "rejected" {
						return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, nil
					}
					return recoveryTestObject(map[string]any{"status": "observed", "simulation": true, "live_effect": "none"}), nil
				}
				return p.f.run(ctx, command)
			})
			p.c.cfg.Runner, p.c.recovery.cfg.Runner = runner, runner
			out, err := p.tick()
			if failure == "close_failed" {
				if err == nil || strings.Join(actions, ",") != "close-session" {
					t.Fatal("failed close was observed as completed", out, err, actions)
				}
				return
			}
			if err != nil || strings.Join(actions, ",") != "close-session,observe-night-session" || len(out.Steps) != 1 {
				t.Fatal("review error replaced verified close", out, err, actions)
			}
			if failure != "none" {
				if out.Steps[0].Status != "session_closed_observation_pending" || out.Steps[0].Reason == "" {
					t.Fatal("missing observation hidden", out)
				}
				component, status := notificationForResult("portfolio-tick", out, nil)
				if component != "review" || status != "attention" {
					t.Fatal("partial observation missing review notice", component, status)
				}
			} else if out.Steps[0].Status == "session_closed_observation_pending" {
				t.Fatal("verified observation falsely pending")
			}
			if recoveryExists(p.c.recovery.gate) {
				t.Fatal("research failure manufactured safety Gate")
			}
		})
	}
}

func TestNightTickEntryUsesCanonicalEvidenceWithoutRetiredReviewProducer(t *testing.T) {
	p := newNightFixture(t, "long")
	out, err := p.tick()
	if err != nil || p.recorded != 1 || p.runtimeOpens != 1 {
		t.Fatal(out, err)
	}
	for _, call := range p.f.calls {
		if decisionCommand(call.Args, "paper-portfolio") == "observe-night-signal" {
			t.Fatal("retired optional review still gates entry")
		}
	}
}
