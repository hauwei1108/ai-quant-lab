package main

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

// channelBreakoutFixture binds T1 as the program's multi-day lane strategy on
// tradingDate at 08:47, on the same lifecycle fixture E1 uses.
func channelBreakoutFixture(t *testing.T, tradingDate, delivery string) *lifecycleFixture {
	t.Helper()
	f := turnOfMonthFixture(t, tradingDate, func(s *agentpaperexecution.PortfolioRuntimeContext) {
		s.StrategyID, s.MaximumHoldingDays, s.Entry = channelBreakoutStrategyID, 20, agentpaperexecution.EntrySignalRuntime
		s.Generator = &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleClipHolding, FlatReason: "no_breakout", MinimumExpiryTradingDays: 3}
	})
	f.update(map[string]any{"delivery_month": delivery})
	f.channelSignal(t, tradingDate, "TMF"+delivery, agentpaperexecution.Buy)
	return f
}

func (f *lifecycleFixture) channelSignal(t *testing.T, tradingDate, contract string, side agentpaperexecution.Side) {
	t.Helper()
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: channelBreakoutStrategyID, StrategyVersion: "0.1.0", TradingDate: tradingDate, ContractID: contract, Side: side, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
}

func channelReadyCash(t *testing.T, f *lifecycleFixture, want string) {
	t.Helper()
	result, err := strategyReady(context.Background(), f.config, channelBreakoutStrategyID)
	if err != nil || result["status"] != "cash" || result["reason"] != want || result["broker_order_created"] != false || result["transaction_authority"] != false || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("want cash %s, got %v err=%v", want, result, err)
	}
}

func TestChannelBreakoutReadyDerivesExpiryHoldingAndOccupancy(t *testing.T) {
	t.Run("ready_then_open_then_occupied", func(t *testing.T) {
		// TMF202610 expires 2026-10-21: six trading dates after 2026-10-13,
		// so the clock is min(20, 6-2) = 4 and the lot closes at the night
		// open of 2026-10-16, the session with three days left.
		f := channelBreakoutFixture(t, "2026-10-13", "202610")
		channelReadyCash(t, f, "regime_unavailable")
		f.acceptRegime(t, "Bear", .8)
		result, err := strategyReady(context.Background(), f.config, channelBreakoutStrategyID)
		if err != nil || result["status"] != "ready" || result["contract_id"] != "TMF202610" || result["trading_days_to_expiry"] != 6.0 || result["maximum_holding_trading_days"] != 4.0 || result["regime"] != "Bear" || result["entry"] != "signal_runtime" || result["flat_reason"] != "no_breakout" || result["contract_check"] != nil || result["strategy_id"] != channelBreakoutStrategyID || result["side"] != nil || result["broker_order_created"] != false || result["transaction_authority"] != false {
			t.Fatalf("eligible day not ready: %v err=%v", result, err)
		}
		f.open(t, false)
		book := f.ledger(t).State.Book()
		if f.submissions() != 1 || len(book.MultiDay) != 1 || book.MultiDay[0].StrategyID != channelBreakoutStrategyID || book.MultiDay[0].MaximumHoldingDays != 4 {
			t.Fatalf("T1 lot not opened with the expiry-safety clock: %+v", book.MultiDay)
		}
		channelReadyCash(t, f, "multi_day_lane_occupied")
	})
	t.Run("expiry_too_close", func(t *testing.T) {
		// Three trading dates remain after 2026-10-16: no entry.
		channelReadyCash(t, channelBreakoutFixture(t, "2026-10-16", "202610"), "expiry_too_close")
	})
	t.Run("clock_is_the_earlier_of_twenty_and_expiry_safety", func(t *testing.T) {
		// The day after September's expiry the front month is October.
		f := channelBreakoutFixture(t, "2026-09-17", "202610")
		f.acceptRegime(t, "Bull", .8)
		result, err := strategyReady(context.Background(), f.config, channelBreakoutStrategyID)
		toExpiry, _ := result["trading_days_to_expiry"].(float64)
		if err != nil || result["status"] != "ready" || result["contract_id"] != "TMF202610" || result["maximum_holding_trading_days"] != min(20, toExpiry-2) {
			t.Fatalf("ready after expiry: %v err=%v", result, err)
		}
		g := channelBreakoutFixture(t, "2026-10-22", "202611")
		g.acceptRegime(t, "Bull", .8)
		result, err = strategyReady(context.Background(), g.config, channelBreakoutStrategyID)
		toExpiry, _ = result["trading_days_to_expiry"].(float64)
		if err != nil || result["status"] != "ready" || result["contract_id"] != "TMF202611" || result["maximum_holding_trading_days"] != min(20, toExpiry-2) {
			t.Fatalf("expiry-safety clock: %v err=%v", result, err)
		}
	})
	t.Run("trading_date_not_current", func(t *testing.T) {
		f := channelBreakoutFixture(t, "2026-10-13", "202610")
		f.at = f.at.AddDate(0, 0, -1)
		channelReadyCash(t, f, "trading_date_not_current_day_session")
	})
	t.Run("holding_window_is_the_contexts", func(t *testing.T) {
		// The holding clock is roster data: a ten-session window clips to
		// min(10, toExpiry-2) the same way the twenty-session one does.
		f := turnOfMonthFixture(t, "2026-09-17", func(s *agentpaperexecution.PortfolioRuntimeContext) {
			s.StrategyID, s.MaximumHoldingDays, s.Entry = channelBreakoutStrategyID, 10, agentpaperexecution.EntrySignalRuntime
			s.Generator = &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleClipHolding, FlatReason: "no_breakout", MinimumExpiryTradingDays: 3}
		})
		f.update(map[string]any{"delivery_month": "202610"})
		f.acceptRegime(t, "Bull", .8)
		result, err := strategyReady(context.Background(), f.config, channelBreakoutStrategyID)
		toExpiry, _ := result["trading_days_to_expiry"].(float64)
		if err != nil || result["status"] != "ready" || toExpiry <= 12 || result["maximum_holding_trading_days"] != 10.0 {
			t.Fatalf("ten-session clock: %v err=%v", result, err)
		}
	})
}

// The Host's signal file asserts the breakout; the Runtime refuses one that
// contradicts what it can derive itself, before any Broker or Risk call.
func TestOpenRefusesAChannelBreakoutSignalThatContradictsTheFrozenRule(t *testing.T) {
	refuse := func(t *testing.T, f *lifecycleFixture, want string) {
		t.Helper()
		_, err := openPortfolioWithBroker(context.Background(), f.config, func(agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
			t.Fatal("refused signal reached the Broker")
			return nil, nil
		})
		var notSubmitted *portfolioNotSubmittedError
		if !errors.As(err, &notSubmitted) || notSubmitted.code != "multi_day_entry_not_eligible" || notSubmitted.err == nil || notSubmitted.err.Error() != want {
			t.Fatalf("want not submitted %s, got %v", want, err)
		}
		if f.submissions() != 0 || f.multiDayHeld(t) {
			t.Fatal("refused signal changed the book")
		}
	}
	t.Run("short_side", func(t *testing.T) {
		f := channelBreakoutFixture(t, "2026-10-13", "202610")
		f.channelSignal(t, "2026-10-13", "TMF202610", agentpaperexecution.Sell)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("wrong_contract", func(t *testing.T) {
		f := channelBreakoutFixture(t, "2026-10-13", "202610")
		f.channelSignal(t, "2026-10-13", "TMF202611", agentpaperexecution.Buy)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("expiry_too_close", func(t *testing.T) {
		refuse(t, channelBreakoutFixture(t, "2026-10-16", "202610"), "expiry_too_close")
	})
	// A lot that left at this exchange date's night open used the slot's
	// exit identity (T1 holds slot 2 in this program); a new lot today would
	// share it, so T1 waits a day.
	for _, used := range []string{"multi-day-exit-2", "recovery-exit-2"} {
		t.Run("exit_identity_used_"+used, func(t *testing.T) {
			f := channelBreakoutFixture(t, "2026-10-13", "202610")
			f.acceptRegime(t, "Bear", .8)
			request := filepath.Join(f.root, "workspace", "broker", "executions", "agent-paper-20261013-"+used, "request.json")
			if err := os.MkdirAll(filepath.Dir(request), 0o700); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(request, []byte("{}"), 0o600); err != nil {
				t.Fatal(err)
			}
			channelReadyCash(t, f, "exit_identity_used_this_cycle")
			_, err := openPortfolioWithBroker(context.Background(), f.config, f.factory)
			var notSubmitted *portfolioNotSubmittedError
			if !errors.As(err, &notSubmitted) || notSubmitted.code != "multi_day_entry_not_eligible" || notSubmitted.err.Error() != "exit_identity_used_this_cycle" {
				t.Fatalf("want exit_identity_used_this_cycle, got %v", err)
			}
			if f.submissions() != 0 || f.multiDayHeld(t) {
				t.Fatal("re-entry under a used exit identity reached the Broker")
			}
		})
	}
}
