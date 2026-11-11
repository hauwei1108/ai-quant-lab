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

// multiDayLaneListing is the Runtime's listing of the fixture program's
// multi-day strategies in roster order: E1 (month-end generator), then T1
// and B1 (signal_runtime). The Host never names them itself.
func multiDayLaneListing() map[string]any {
	return map[string]any{"status": "observed", "strategies": []any{
		map[string]any{"strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "entry": "month_end_generator"},
		map[string]any{"strategy_id": channelBreakoutRule.strategyID, "strategy_version": "0.1.0", "entry": "signal_runtime"},
		map[string]any{"strategy_id": basisDeviationRule.strategyID, "strategy_version": "0.1.0", "entry": "signal_runtime"},
	}, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
}

// multiDayCashAnswer is one strategy's readiness answer on a day it may not
// enter.
func multiDayCashAnswer(strategyID, entry, tradingDate, reason string) map[string]any {
	return map[string]any{"status": "cash", "reason": reason, "strategy_id": strategyID, "strategy_version": "0.1.0", "entry": entry, "trading_date": tradingDate, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
}

// multiDayLaneFixture answers the lane's listing and every strategy's
// readiness with a cash answer, for fixtures that do not exercise the lane;
// ok is false for any other command.
func multiDayLaneFixture(args []string) (map[string]any, bool) {
	switch decisionCommand(args, "paper-portfolio") {
	case "multi-day-strategies":
		return multiDayLaneListing(), true
	case "strategy-ready":
		id, date := decisionArg(args, "--strategy-id"), decisionArg(args, "--trading-date")
		for _, raw := range multiDayLaneListing()["strategies"].([]any) {
			if item := raw.(map[string]any); item["strategy_id"] == id {
				return multiDayCashAnswer(id, item["entry"].(string), date, "regime_unavailable"), true
			}
		}
	}
	return nil, false
}

// monthEndFixture drives one 08:47 tick on 2026-11-30, the last trading date
// of November: the multi-day lane's entries run first (E1's month-end entry,
// then T1 and B1 answering cash), then the day lane's own entry. Every
// Runtime answer is a fixture at the command boundary; no Broker, Risk or
// SQLite code runs here.
type monthEndFixture struct {
	t                                                       *testing.T
	f                                                       *recoveryFixture
	c                                                       *Controller
	plan                                                    paperday.Plan
	calendar                                                tradingcalendar.Calendar
	binding                                                 Binding
	answer                                                  map[string]any
	listing                                                 map[string]any
	signalFailure, openFailure, listingFailure              bool
	listCalls, signalCalls, multiDayOpens, dayOpens, ensure int
	published                                               map[string]any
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
	p.answer = map[string]any{"status": "signal", "strategy_id": "tmf-turn-of-month-long", "strategy_version": "0.1.0", "entry": "month_end_generator", "trading_date": "2026-11-30", "contract_id": "TMF202612", "side": "Buy", "regime": "Bull", "regime_confidence": 0.8, "trading_days_to_expiry": 12, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	p.listing = multiDayLaneListing()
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
	date := decisionArg(command.Args, "--trading-date")
	switch decisionCommand(command.Args, "paper-portfolio") {
	case "multi-day-strategies":
		p.listCalls++
		if decisionArg(command.Args, "--environment") != "paper" || !strings.HasSuffix(decisionArg(command.Args, "--task-context"), "fixture-release-portfolio-program.json") || !recoveryDate.MatchString(date) {
			p.t.Fatal("listing asked for the wrong program", command.Args)
		}
		if p.listingFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		return recoveryTestObject(p.listing), true
	case "strategy-ready":
		if decisionArg(command.Args, "--strategy-id") != "tmf-turn-of-month-long" {
			answer, _ := multiDayLaneFixture(command.Args)
			return recoveryTestObject(answer), true
		}
		p.signalCalls++
		if decisionArg(command.Args, "--environment") != "paper" || !strings.HasSuffix(decisionArg(command.Args, "--task-context"), "fixture-release-portfolio-program.json") {
			p.t.Fatal("readiness asked for the wrong program", command.Args)
		}
		if p.signalFailure {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		if date != "2026-11-30" {
			// The Runtime's own answer on an ordinary trading date.
			return recoveryTestObject(multiDayCashAnswer("tmf-turn-of-month-long", "month_end_generator", date, "not_last_trading_date_of_month")), true
		}
		return recoveryTestObject(p.answer), true
	case "open":
		p.multiDayOpens++
		if p.dayOpens != 0 {
			p.t.Fatal("multi-day entry ran after the day lane")
		}
		path := p.c.recovery.containerPath(decisionArg(command.Args, "--portfolio-signal"))
		if !strings.HasSuffix(path, "2026-11-30-tmf-turn-of-month-long.json") {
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

// multiDaySteps checks the lane's steps: one per listed strategy, in roster
// order, each named by its strategy, before the day lane's own step.
func multiDaySteps(t *testing.T, out Outcome, statuses ...string) {
	t.Helper()
	listed := multiDayLaneListing()["strategies"].([]any)
	if len(out.Steps) != len(statuses)+1 || len(statuses) != len(listed) {
		t.Fatalf("steps=%+v want %v then open", out.Steps, statuses)
	}
	for i, status := range statuses {
		step := out.Steps[i]
		if step.Kind != paperday.MultiDayOpenKind || step.StrategyID != listed[i].(map[string]any)["strategy_id"] || step.Status != status {
			t.Fatalf("step %d=%+v want %s %s", i, step, listed[i].(map[string]any)["strategy_id"], status)
		}
	}
	if last := out.Steps[len(statuses)]; last.Kind != "open" || last.Status != "opened" || last.StrategyID != "" {
		t.Fatalf("day lane step=%+v", last)
	}
}

func TestMonthEndTickOpensTheMultiDayLaneBeforeTheDayLane(t *testing.T) {
	p := newMonthEndFixture(t)
	out, err := p.tick()
	if err != nil {
		t.Fatal(err)
	}
	multiDaySteps(t, out, "filled", "multi_day_signal_cash", "multi_day_signal_cash")
	if p.listCalls != 1 || p.signalCalls != 1 || p.multiDayOpens != 1 || p.ensure != 1 || p.dayOpens != 1 {
		t.Fatalf("list=%d signal=%d multi=%d ensure=%d day=%d", p.listCalls, p.signalCalls, p.multiDayOpens, p.ensure, p.dayOpens)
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
	for _, scenario := range []string{"regime_unavailable", "expiry_too_close", "tool_failed", "invalid_answer", "unknown_reason", "short_side", "other_entry", "ready_not_signal"} {
		t.Run(scenario, func(t *testing.T) {
			p := newMonthEndFixture(t)
			want := scenario
			switch scenario {
			case "regime_unavailable", "expiry_too_close":
				p.answer = multiDayCashAnswer("tmf-turn-of-month-long", "month_end_generator", "2026-11-30", scenario)
			case "tool_failed":
				p.signalFailure = true
				want = "portfolio_runtime_failed"
			case "invalid_answer":
				p.answer["transaction_authority"] = true
				want = "strategy_ready_invalid"
			case "unknown_reason":
				p.answer = multiDayCashAnswer("tmf-turn-of-month-long", "month_end_generator", "2026-11-30", "PRIVATE_SECRET")
				want = "strategy_ready_invalid"
			case "short_side":
				p.answer["side"] = "Sell"
				want = "strategy_ready_invalid"
			case "other_entry":
				p.answer["entry"] = "signal_runtime"
				want = "strategy_ready_invalid"
			case "ready_not_signal":
				p.answer["status"] = "ready"
				want = "strategy_ready_invalid"
			}
			out, err := p.tick()
			if err != nil {
				t.Fatal(err)
			}
			multiDaySteps(t, out, "multi_day_signal_cash", "multi_day_signal_cash", "multi_day_signal_cash")
			if out.Steps[0].Reason != want {
				t.Fatalf("out=%+v", out)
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
	if err == nil || len(out.Steps) != 1 || out.Steps[0].Kind != paperday.MultiDayOpenKind || out.Steps[0].StrategyID != "tmf-turn-of-month-long" || p.multiDayOpens != 1 || p.dayOpens != 0 {
		t.Fatalf("unknown multi-day terminal did not stop the tick: %+v %v", out, err)
	}
	if !recoveryExists(p.c.runtimeCommandPath()) || !recoveryExists(p.c.recovery.gate) {
		t.Fatal("unknown order transport lost durable intent")
	}
}

// On an ordinary trading date the month-end generator is asked like every
// other strategy and answers its own flat day; the Host schedules no month
// end itself.
func TestMonthEndEntryIsTheRuntimesFlatAnswerOnAnOrdinaryDay(t *testing.T) {
	p := newMonthEndFixture(t)
	p.f.now = time.Date(2026, 11, 27, 8, 47, 0, 0, paperday.Taipei())
	out, err := p.tick()
	if err != nil {
		t.Fatal(err)
	}
	multiDaySteps(t, out, "multi_day_signal_cash", "multi_day_signal_cash", "multi_day_signal_cash")
	if out.Steps[0].Reason != "not_last_trading_date_of_month" || p.signalCalls != 1 || p.multiDayOpens != 0 {
		t.Fatalf("out=%+v signal=%d", out, p.signalCalls)
	}
	e1 := judgmentOf(t, p.f.judgments, "tmf-turn-of-month-long")
	if e1["entered"] != "false" || e1["reason"] != "not_last_trading_date_of_month" || e1["raw-signal"] != "flat" || e1["strategy-version"] != "0.1.0" {
		t.Fatalf("E1 flat judgment=%v", e1)
	}
}

// The lane's listing is the Runtime's: a failed or untrusted listing is one
// cash step for the whole lane with no strategy named, and the day lane
// still opens. A listing in another order runs the entries in that order.
func TestMultiDayLaneFollowsTheRuntimesListing(t *testing.T) {
	t.Run("listing_failed", func(t *testing.T) {
		p := newMonthEndFixture(t)
		p.listingFailure = true
		out, err := p.tick()
		if err != nil || len(out.Steps) != 2 || out.Steps[0].Kind != paperday.MultiDayOpenKind || out.Steps[0].StrategyID != "" || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[0].Reason != "portfolio_runtime_failed" || out.Steps[1].Status != "opened" || p.signalCalls != 0 || len(p.f.judgments) != 1 {
			t.Fatalf("out=%+v err=%v judgments=%v", out, err, p.f.judgments)
		}
	})
	for name, mutate := range map[string]func(map[string]any){
		"authority":     func(l map[string]any) { l["transaction_authority"] = true },
		"unknown_entry": func(l map[string]any) { l["strategies"].([]any)[0].(map[string]any)["entry"] = "fixture_entry" },
		"private_id":    func(l map[string]any) { l["strategies"].([]any)[0].(map[string]any)["strategy_id"] = "PRIVATE SECRET" },
		"duplicate":     func(l map[string]any) { l["strategies"] = append(l["strategies"].([]any), l["strategies"].([]any)[0]) },
		"not_a_list":    func(l map[string]any) { l["strategies"] = "tmf-turn-of-month-long" },
	} {
		t.Run("invalid_"+name, func(t *testing.T) {
			p := newMonthEndFixture(t)
			mutate(p.listing)
			out, err := p.tick()
			if err != nil || len(out.Steps) != 2 || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[0].Reason != "multi_day_strategies_invalid" || out.Steps[1].Status != "opened" || p.signalCalls != 0 {
				t.Fatalf("out=%+v err=%v", out, err)
			}
		})
	}
	t.Run("roster_order", func(t *testing.T) {
		p := newMonthEndFixture(t)
		listed := p.listing["strategies"].([]any)
		p.listing["strategies"] = []any{listed[2], listed[0]}
		out, err := p.tick()
		if err != nil || len(out.Steps) != 3 || out.Steps[0].StrategyID != basisDeviationRule.strategyID || out.Steps[0].Status != "multi_day_signal_cash" || out.Steps[1].StrategyID != "tmf-turn-of-month-long" || out.Steps[1].Status != "filled" || out.Steps[2].Kind != "open" {
			t.Fatalf("out=%+v err=%v", out, err)
		}
	})
	t.Run("empty_lane", func(t *testing.T) {
		p := newMonthEndFixture(t)
		p.listing["strategies"] = []any{}
		out, err := p.tick()
		if err != nil || len(out.Steps) != 1 || out.Steps[0].Kind != "open" || p.signalCalls != 0 || len(p.f.judgments) != 1 {
			t.Fatalf("out=%+v err=%v", out, err)
		}
	})
}
