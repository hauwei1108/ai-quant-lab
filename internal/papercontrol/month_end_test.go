package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// monthEndFixture drives one 08:47 tick on 2026-11-30, the last trading date
// of November: the multi-day lane's turn-of-month entry runs first, then the
// day lane's own entry. Every Runtime answer is a fixture at the command
// boundary; no Broker, Risk or SQLite code runs here.
type monthEndFixture struct {
	t                                            *testing.T
	f                                            *recoveryFixture
	c                                            *Controller
	plan                                         paperday.Plan
	calendar                                     tradingcalendar.Calendar
	binding                                      Binding
	answer                                       map[string]any
	signalFailure, openFailure                   bool
	signalCalls, multiDayOpens, dayOpens, ensure int
	published                                    map[string]any
}

func newMonthEndFixture(t *testing.T) *monthEndFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	f.now = time.Date(2026, 11, 30, 8, 47, 0, 0, paperday.Taipei())
	f.active = true
	p := &monthEndFixture{t: t, f: f}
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
	p.answer = map[string]any{"status": "signal", "strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "trading_date": "2026-11-30", "contract_id": "TMF202612", "side": "Buy", "regime": "Bull", "regime_confidence": 0.8, "trading_days_to_expiry": 12, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	f.override = p.run
	return p
}

func (p *monthEndFixture) run(command Command) (CommandResult, bool) {
	if command.Name == "docker" && len(command.Args) > 0 && command.Args[0] == "inspect" && decisionArg(command.Args, "--format") == "{{.Id}}" {
		return CommandResult{Stdout: []byte(strings.Repeat("d", 64))}, true
	}
	if decisionCommand(command.Args, "paper-control") == "plan" {
		work, err := p.plan.PortfolioWork(p.calendar, p.f.now)
		if err != nil {
			p.t.Fatal(err)
		}
		timers, err := p.plan.PortfolioTimers()
		if err != nil {
			p.t.Fatal(err)
		}
		return recoveryTestObject(planResponse{Status: "observed", Binding: p.binding, Plan: p.plan, Work: work, Timers: timers, ObservedAt: p.f.now, LiveEffect: "none"}), true
	}
	if decisionCommand(command.Args, "paper-day") == "ensure-decision" {
		p.ensure++
		return recoveryTestObject(map[string]any{"status": "accepted"}), true
	}
	switch decisionCommand(command.Args, "paper-portfolio") {
	case "month-end-signal":
		p.signalCalls++
		if decisionArg(command.Args, "--trading-date") != "2026-11-30" || decisionArg(command.Args, "--environment") != "paper" || !strings.HasSuffix(decisionArg(command.Args, "--task-context"), "fixture-release-portfolio-program.json") {
			p.t.Fatal("month-end signal asked for the wrong date or program", command.Args)
		}
		if p.signalFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return recoveryTestObject(p.answer), true
	case "open":
		p.multiDayOpens++
		if p.dayOpens != 0 {
			p.t.Fatal("multi-day entry ran after the day lane")
		}
		path := p.c.recovery.containerPath(decisionArg(command.Args, "--portfolio-signal"))
		if !strings.HasSuffix(path, "2026-11-30-multi-day.json") {
			p.t.Fatal("multi-day signal path", path)
		}
		raw, err := os.ReadFile(path)
		if err != nil {
			p.t.Fatal(err)
		}
		if json.Unmarshal(raw, &p.published) != nil {
			p.t.Fatal("published signal is not JSON")
		}
		if p.openFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return recoveryTestObject(map[string]any{"status": "filled", "day_lane_flat": true, "multi_day_held": true, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}), true
	case "open-daily":
		p.dayOpens++
		return recoveryTestObject(map[string]any{"status": "opened", "legs": []any{map[string]any{"slot": 1, "strategy_id": "day", "strategy_version": "0.1.0", "side": "long", "state": "filled"}}, "day_lane_flat": false, "multi_day_held": true, "pending_order": false, "broker_order_created": true, "transaction_authority": true, "simulation": true, "live_effect": "none"}), true
	}
	return CommandResult{}, false
}

func (p *monthEndFixture) tick() (Outcome, error) {
	out, err := p.c.Tick(context.Background())
	raw, _ := json.Marshal(out)
	if strings.Contains(string(raw), "PRIVATE_") || err != nil && strings.Contains(err.Error(), "PRIVATE_") {
		p.t.Fatal("private Runtime trace escaped")
	}
	return out, err
}

func TestMonthEndTickOpensTheMultiDayLaneBeforeTheDayLane(t *testing.T) {
	p := newMonthEndFixture(t)
	out, err := p.tick()
	if err != nil || len(out.Steps) != 4 || out.Steps[0].Kind != paperday.MultiDayOpenKind || out.Steps[0].Status != "filled" || out.Steps[1].Kind != paperday.ChannelBreakoutOpenKind || out.Steps[1].Status != "multi_day_signal_cash" || out.Steps[2].Kind != paperday.BasisDeviationOpenKind || out.Steps[2].Status != "multi_day_signal_cash" || out.Steps[3].Kind != "open" || out.Steps[3].Status != "opened" {
		t.Fatalf("out=%+v err=%v", out, err)
	}
	if p.signalCalls != 1 || p.multiDayOpens != 1 || p.ensure != 1 || p.dayOpens != 1 {
		t.Fatalf("signal=%d multi=%d ensure=%d day=%d", p.signalCalls, p.multiDayOpens, p.ensure, p.dayOpens)
	}
	// The frozen signal carries only the Runtime's bounded answer plus the
	// Host's observation time; the Runtime revalidates every field.
	for key, want := range map[string]any{"portfolio_signal_schema_version": 1.0, "strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "trading_date": "2026-11-30", "contract_id": "TMF202612", "side": "Buy", "regime": "Bull", "regime_confidence": 0.8, "simulation": true, "live_effect": "none"} {
		if p.published[key] != want {
			t.Fatalf("signal[%s]=%v want %v", key, p.published[key], want)
		}
	}
	if _, ok := p.published["trading_days_to_expiry"]; ok || len(p.published) != 11 || p.published["observed_at"] == nil {
		t.Fatalf("signal shape changed: %v", p.published)
	}
	if recoveryExists(p.c.runtimeCommandPath()) || recoveryExists(p.c.recovery.gate) {
		t.Fatal("completed opens left intent or gate")
	}
}

func TestMonthEndSignalCashOrFailureIsThisLanesOwnCashDay(t *testing.T) {
	for _, scenario := range []string{"regime_unavailable", "expiry_too_close", "tool_failed", "invalid_answer", "unknown_reason", "short_side"} {
		t.Run(scenario, func(t *testing.T) {
			p := newMonthEndFixture(t)
			want := scenario
			switch scenario {
			case "regime_unavailable", "expiry_too_close":
				p.answer = map[string]any{"status": "cash", "reason": scenario, "strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "trading_date": "2026-11-30", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
			case "tool_failed":
				p.signalFailure = true
				want = "portfolio_runtime_failed"
			case "invalid_answer":
				p.answer["transaction_authority"] = true
				want = "month_end_signal_invalid"
			case "unknown_reason":
				p.answer = map[string]any{"status": "cash", "reason": "PRIVATE_SECRET", "trading_date": "2026-11-30", "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
				want = "month_end_signal_invalid"
			case "short_side":
				p.answer["side"] = "Sell"
				want = "month_end_signal_invalid"
			}
			out, err := p.tick()
			if err != nil || len(out.Steps) != 4 || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[0].Reason != want || out.Steps[3].Kind != "open" || out.Steps[3].Status != "opened" {
				t.Fatalf("out=%+v err=%v", out, err)
			}
			if p.multiDayOpens != 0 || p.dayOpens != 1 || p.published != nil {
				t.Fatal("a cash or invalid month-end answer still reached the Runtime open")
			}
		})
	}
}

func TestMonthEndUnknownOpenTerminalBlocksTheDayLaneLikeAnyUnknownOrder(t *testing.T) {
	p := newMonthEndFixture(t)
	p.openFailure = true
	out, err := p.tick()
	if err == nil || len(out.Steps) != 1 || out.Steps[0].Kind != paperday.MultiDayOpenKind || p.multiDayOpens != 1 || p.dayOpens != 0 {
		t.Fatalf("unknown multi-day terminal did not stop the tick: %+v %v", out, err)
	}
	if !recoveryExists(p.c.runtimeCommandPath()) || !recoveryExists(p.c.recovery.gate) {
		t.Fatal("unknown order transport lost durable intent")
	}
}

func TestMonthEndEntryIsNotDueOnAnOrdinaryDay(t *testing.T) {
	p := newMonthEndFixture(t)
	p.f.now = time.Date(2026, 11, 27, 8, 47, 0, 0, paperday.Taipei())
	out, err := p.tick()
	if err != nil || len(out.Steps) != 3 || out.Steps[0].Kind != paperday.ChannelBreakoutOpenKind || out.Steps[1].Kind != paperday.BasisDeviationOpenKind || out.Steps[2].Kind != "open" || p.signalCalls != 0 || p.multiDayOpens != 0 {
		t.Fatalf("out=%+v err=%v signal=%d", out, err, p.signalCalls)
	}
}
