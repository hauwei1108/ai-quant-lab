package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func flatOutageAnswer() CommandResult {
	return recoveryTestObject(map[string]any{"status": flatBrokerUnavailable, "day_lane_flat": true, "multi_day_held": false, "pending_order": false, "simulation": true, "live_effect": "none"})
}

func flatOutageAlerts(t *testing.T, c *Controller, step string) int {
	t.Helper()
	names, err := alertFiles(filepath.Join(c.cfg.StateDir, alertsDirectory))
	if err != nil {
		t.Fatal(err)
	}
	count := 0
	for _, name := range names {
		if strings.Contains(name, "-broker-flat-"+step+"-") {
			count++
		}
	}
	return count
}

// Failure-safety on a flat account whose Broker does not answer: nothing to
// flatten, nothing to verify against. Safety is skipped, its own Gate is
// removed and the trading timers stay on (Owner decision 2026-11-12, section
// 5 rule 1). On 10/30, 11/4 and 11/10 this left the Gate and stopped Paper.
func TestSafetySkipsAndKeepsTradingWhenFlatAndTheBrokerIsSilent(t *testing.T) {
	f := newRecoveryFixture(t)
	f.active = true
	c, err := NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	actions := []string{}
	f.override = func(cmd Command) (CommandResult, bool) {
		switch a := decisionCommand(cmd.Args, "paper-portfolio"); a {
		case "exchange-date":
			return recoveryTestObject(map[string]any{"status": "resolved", "trading_date": "2026-10-02"}), true
		case "close-day", "reconcile":
			actions = append(actions, a)
			return flatOutageAnswer(), true
		}
		return CommandResult{}, false
	}
	out, err := c.Safety(context.Background())
	if err != nil || out.Status != "safety_skipped" || out.Reason != flatBrokerUnavailable || strings.Join(actions, ",") != "close-day,reconcile" || recoveryExists(c.recovery.gate) || !f.active {
		t.Fatalf("%+v %v actions=%v gate=%t active=%t", out, err, actions, recoveryExists(c.recovery.gate), f.active)
	}
	if flatOutageAlerts(t, c, "safety") != 1 {
		t.Fatal("the skipped safety recorded no alert")
	}
	// The same day's second skip records the event but not a second alert.
	if _, err = c.Safety(context.Background()); err != nil || flatOutageAlerts(t, c, "safety") != 1 {
		t.Fatalf("second skip: err=%v alerts=%d", err, flatOutageAlerts(t, c, "safety"))
	}
}

// The skip never hides doubt: an answer that is not exactly "flat and silent"
// is judged as before, and an unknown entry command keeps the Gate.
func TestSafetyKeepsTheGateWhenTheSkipIsNotProven(t *testing.T) {
	for name, tc := range map[string]struct {
		reconcile map[string]any
		intent    bool
	}{
		"reconcile_failed":    {nil, false},
		"pending_order":       {map[string]any{"status": flatBrokerUnavailable, "day_lane_flat": true, "multi_day_held": false, "pending_order": true, "simulation": true, "live_effect": "none"}, false},
		"day_lot_held":        {map[string]any{"status": flatBrokerUnavailable, "day_lane_flat": false, "multi_day_held": false, "pending_order": false, "simulation": true, "live_effect": "none"}, false},
		"entry_command_known": {map[string]any{"status": flatBrokerUnavailable, "day_lane_flat": true, "multi_day_held": false, "pending_order": false, "simulation": true, "live_effect": "none"}, true},
	} {
		t.Run(name, func(t *testing.T) {
			f := newRecoveryFixture(t)
			f.active = true
			c, err := NewController(f.r.cfg)
			if err != nil {
				t.Fatal(err)
			}
			if tc.intent {
				if err := os.MkdirAll(filepath.Dir(c.runtimeCommandPath()), 0o700); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(c.runtimeCommandPath(), []byte("{}\n"), 0o600); err != nil {
					t.Fatal(err)
				}
			}
			f.override = func(cmd Command) (CommandResult, bool) {
				switch decisionCommand(cmd.Args, "paper-portfolio") {
				case "exchange-date":
					return recoveryTestObject(map[string]any{"status": "resolved", "trading_date": "2026-10-02"}), true
				case "close-day":
					return flatOutageAnswer(), true
				case "reconcile":
					if tc.reconcile == nil {
						return CommandResult{ExitCode: 1}, true
					}
					return recoveryTestObject(tc.reconcile), true
				}
				return CommandResult{}, false
			}
			out, err := c.Safety(context.Background())
			if err == nil || out.Status != "safety_pending" || !recoveryExists(c.recovery.gate) || f.active {
				t.Fatalf("%+v %v gate=%t active=%t", out, err, recoveryExists(c.recovery.gate), f.active)
			}
		})
	}
}

// The minute poll, the 13:43 and 13:44 closes and the finalize wake: each is
// one skipped step with one alert, and the tick does not fail.
func TestDayStepsSkipWhenFlatAndTheBrokerIsSilent(t *testing.T) {
	f := newRecoveryFixture(t)
	f.now = time.Date(2026, 10, 1, 13, 43, 0, 0, paperday.Taipei())
	c, err := NewController(f.r.cfg)
	if err != nil {
		t.Fatal(err)
	}
	observed := 0
	f.override = func(cmd Command) (CommandResult, bool) {
		switch decisionCommand(cmd.Args, "paper-portfolio") {
		case "poll-risk", "close-day", "close-session":
			return flatOutageAnswer(), true
		case "observe-night-session":
			observed++
			return recoveryTestObject(map[string]any{"status": "observed"}), true
		}
		return CommandResult{}, false
	}
	for _, tc := range []struct {
		work paperday.PortfolioWork
		step string
	}{
		{paperday.PortfolioWork{Kind: "poll-risk", Session: "day", TradingDate: "2026-10-01"}, "poll"},
		{paperday.PortfolioWork{Kind: "close", Session: "day", TradingDate: "2026-10-01", CloseReason: "session_end"}, "close"},
		{paperday.PortfolioWork{Kind: "close", Session: "day", TradingDate: "2026-10-01", CloseReason: "safety_flatten"}, "close"},
		{paperday.PortfolioWork{Kind: "finalize", Session: "day", TradingDate: "2026-10-01"}, "finalize"},
		{paperday.PortfolioWork{Kind: "finalize", Session: "night", TradingDate: "2026-10-01"}, "finalize"},
	} {
		step, err := c.runOne(context.Background(), tc.work, Binding{})
		if err != nil || step.Status != flatBrokerUnavailable || flatOutageAlerts(t, c, tc.step) != 1 {
			t.Fatalf("%s/%s: step=%+v err=%v alerts=%d", tc.work.Kind, tc.work.CloseReason, step, err, flatOutageAlerts(t, c, tc.step))
		}
	}
	if observed != 0 || recoveryExists(c.recovery.gate) {
		t.Fatalf("a skipped finalize recorded a night observation or a Gate: observed=%d", observed)
	}
}

// 15:00: the night open reconciles first. Without a verified account there is
// no entry tonight, no signal producer run and no lock.
func TestNightOpenIsSkippedWhenFlatAndTheBrokerIsSilent(t *testing.T) {
	p := newNightFixture(t, "long")
	inner := p.f.override
	p.f.override = func(cmd Command) (CommandResult, bool) {
		if decisionCommand(cmd.Args, "paper-portfolio") == "reconcile" {
			return flatOutageAnswer(), true
		}
		return inner(cmd)
	}
	out, err := p.tick()
	if err != nil || p.producerCalls != 0 || p.runtimeOpens != 0 || p.orderAttempts != 0 || p.cashRecorded != 0 || recoveryExists(p.c.recovery.gate) || recoveryExists(p.c.runtimeCommandPath()) {
		t.Fatalf("%+v %v producer=%d opens=%d", out, err, p.producerCalls, p.runtimeOpens)
	}
	found := false
	for _, step := range out.Steps {
		found = found || step.Kind == "open" && step.Status == "not_opened" && step.Reason == flatBrokerUnavailable
	}
	if !found || flatOutageAlerts(t, p.c, "night-open") != 1 {
		t.Fatalf("steps=%+v alerts=%d", out.Steps, flatOutageAlerts(t, p.c, "night-open"))
	}
}

// The entry minute: the Runtime proves nothing started (flat, Broker silent,
// order identity never created). The day has no entry; the command is not
// left unknown and nothing locks. Any other pre-submission refusal, and any
// answer without that proof, behaves as before.
func TestEntryIsNotOpenedWhenFlatAndTheBrokerIsSilent(t *testing.T) {
	terminal := func(code string, attempted bool) CommandResult {
		result := recoveryTestObject(map[string]any{"status": "rejected", "code": code, "order_submission_attempted": attempted, "transaction_authority": false, "simulation": true, "live_effect": "none"})
		result.ExitCode = 1
		return result
	}
	for name, tc := range map[string]struct {
		answer  CommandResult
		skipped bool
		gate    bool
	}{
		"flat_and_silent":      {terminal(flatBrokerUnavailable, false), true, false},
		"other_refusal":        {terminal("signal_invalid", false), false, false},
		"submission_attempted": {terminal(flatBrokerUnavailable, true), false, true},
		"no_terminal":          {CommandResult{ExitCode: 1}, false, true},
	} {
		t.Run(name, func(t *testing.T) {
			p := newNightFixture(t, "long")
			inner := p.f.override
			p.f.override = func(cmd Command) (CommandResult, bool) {
				if decisionCommand(cmd.Args, "paper-portfolio") == "open" {
					p.runtimeOpens++
					return tc.answer, true
				}
				return inner(cmd)
			}
			out, err := p.tick()
			if (err == nil) != tc.skipped || p.runtimeOpens != 1 || recoveryExists(p.c.recovery.gate) != tc.gate || recoveryExists(p.c.runtimeCommandPath()) != tc.gate {
				t.Fatalf("%+v %v gate=%t intent=%t", out, err, recoveryExists(p.c.recovery.gate), recoveryExists(p.c.runtimeCommandPath()))
			}
			alerts := flatOutageAlerts(t, p.c, "open")
			if tc.skipped {
				last := out.Steps[len(out.Steps)-1]
				if last.Status != flatBrokerUnavailable || alerts != 1 {
					t.Fatalf("steps=%+v alerts=%d", out.Steps, alerts)
				}
			} else if alerts != 0 {
				t.Fatalf("a refusal that is not the flat outage recorded its alert: %d", alerts)
			}
		})
	}
}
