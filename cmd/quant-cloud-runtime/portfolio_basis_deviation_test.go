package main

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// basisDeviationFixture binds B1 as the program's multi-day lane strategy on
// tradingDate at 08:47, on the same lifecycle fixture E1 and T1 use.
func basisDeviationFixture(t *testing.T, tradingDate, delivery string) *lifecycleFixture {
	t.Helper()
	f := turnOfMonthFixture(t, tradingDate, func(s *agentpaperexecution.PortfolioRuntimeContext) {
		s.StrategyID, s.MaximumHoldingDays, s.Entry = basisDeviationStrategyID, 3, agentpaperexecution.EntrySignalRuntime
		s.Generator = &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleWindowAfterHolding, FlatReason: "deviation_not_extreme", MinimumExpiryTradingDays: 3, ContractCheck: agentpaperexecution.ContractCheckBasisFrontMonth}
	})
	f.update(map[string]any{"delivery_month": delivery})
	f.basisSignal(t, tradingDate, "TMF"+delivery, agentpaperexecution.Buy)
	return f
}

func (f *lifecycleFixture) basisSignal(t *testing.T, tradingDate, contract string, side agentpaperexecution.Side) {
	t.Helper()
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: basisDeviationStrategyID, StrategyVersion: "0.1.0", TradingDate: tradingDate, ContractID: contract, Side: side, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
}

func basisReadyCash(t *testing.T, f *lifecycleFixture, want string) {
	t.Helper()
	result, err := strategyReady(context.Background(), f.config, basisDeviationStrategyID)
	if err != nil || result["status"] != "cash" || result["reason"] != want || result["broker_order_created"] != false || result["transaction_authority"] != false || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("want cash %s, got %v err=%v", want, result, err)
	}
}

func TestBasisDeviationReadyDerivesExpiryAndTheFixedThreeSessionClock(t *testing.T) {
	t.Run("ready_then_open_then_occupied", func(t *testing.T) {
		// TMF202610 expires 2026-10-21: six trading dates after 2026-10-13,
		// three of them after the three-session window.
		f := basisDeviationFixture(t, "2026-10-13", "202610")
		basisReadyCash(t, f, "regime_unavailable")
		f.acceptRegime(t, "Bull", .8)
		result, err := strategyReady(context.Background(), f.config, basisDeviationStrategyID)
		if err != nil || result["status"] != "ready" || result["contract_id"] != "TMF202610" || result["trading_days_to_expiry"] != 6.0 || result["maximum_holding_trading_days"] != 3.0 || result["entry"] != "signal_runtime" || result["signal_config"] != "strategies/library/"+basisDeviationStrategyID+"/signal-config.json" || result["flat_reason"] != "deviation_not_extreme" || result["contract_check"] != "basis_front_month" || result["strategy_id"] != basisDeviationStrategyID || result["side"] != nil || result["broker_order_created"] != false || result["transaction_authority"] != false {
			t.Fatalf("eligible day not ready: %v err=%v", result, err)
		}
		f.open(t, false)
		book := f.ledger(t).State.Book()
		if f.submissions() != 1 || len(book.MultiDay) != 1 || book.MultiDay[0].StrategyID != basisDeviationStrategyID || book.MultiDay[0].MaximumHoldingDays != 3 {
			t.Fatalf("B1 lot not opened with the three-session clock: %+v", book.MultiDay)
		}
		basisReadyCash(t, f, "multi_day_lane_occupied")
	})
	t.Run("expiry_too_close", func(t *testing.T) {
		// Five trading dates remain after 2026-10-14: two after the window.
		basisReadyCash(t, basisDeviationFixture(t, "2026-10-14", "202610"), "expiry_too_close")
	})
	t.Run("trading_date_not_current", func(t *testing.T) {
		f := basisDeviationFixture(t, "2026-10-13", "202610")
		f.at = f.at.AddDate(0, 0, -1)
		basisReadyCash(t, f, "trading_date_not_current_day_session")
	})
	t.Run("holding_window_is_the_contexts", func(t *testing.T) {
		// The holding clock is roster data: a four-session window leaves two
		// trading dates after it on 2026-10-13, under the rule's minimum.
		f := basisDeviationFixture(t, "2026-10-13", "202610")
		f.update(map[string]any{"delivery_month": "202610"})
		g := turnOfMonthFixture(t, "2026-10-13", func(s *agentpaperexecution.PortfolioRuntimeContext) {
			s.StrategyID, s.MaximumHoldingDays, s.Entry = basisDeviationStrategyID, 4, agentpaperexecution.EntrySignalRuntime
			s.Generator = &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleWindowAfterHolding, FlatReason: "deviation_not_extreme", MinimumExpiryTradingDays: 3}
		})
		g.update(map[string]any{"delivery_month": "202610"})
		basisReadyCash(t, g, "expiry_too_close")
		_ = f
	})
}

// The Host's signal file asserts the basis deviation; the Runtime refuses one
// that contradicts what it can derive itself, before any Broker or Risk call.
func TestOpenRefusesABasisDeviationSignalThatContradictsTheFrozenRule(t *testing.T) {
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
		f := basisDeviationFixture(t, "2026-10-13", "202610")
		f.basisSignal(t, "2026-10-13", "TMF202610", agentpaperexecution.Sell)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("wrong_contract", func(t *testing.T) {
		f := basisDeviationFixture(t, "2026-10-13", "202610")
		f.basisSignal(t, "2026-10-13", "TMF202611", agentpaperexecution.Buy)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("expiry_too_close", func(t *testing.T) {
		refuse(t, basisDeviationFixture(t, "2026-10-14", "202610"), "expiry_too_close")
	})
}

func TestMultiDayGeneratorRefusesAContextItCannotRun(t *testing.T) {
	strategy := agentpaperexecution.PortfolioRuntimeContext{Lane: multidaypaper.MultiDayLane, StrategyID: basisDeviationStrategyID, ExecutionSession: multidaypaper.DaySession, RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, MaximumHoldingDays: 3, Entry: agentpaperexecution.EntrySignalRuntime, SignalConfig: &agentpaperexecution.PortfolioEvidenceRef{Path: "strategies/library/b1/signal-config.json", SHA256: "0"}, Generator: &agentpaperexecution.PortfolioGeneratorRule{ExpiryRule: agentpaperexecution.ExpiryRuleWindowAfterHolding, FlatReason: "deviation_not_extreme", MinimumExpiryTradingDays: 3}}
	if err := multiDayGenerator(strategy); err != nil {
		t.Fatal(err)
	}
	monthEnd := strategy
	monthEnd.Entry, monthEnd.Generator, monthEnd.SignalConfig = agentpaperexecution.EntryMonthEndGenerator, nil, nil
	if err := multiDayGenerator(monthEnd); err != nil {
		t.Fatal(err)
	}
	rolling := strategy
	rolling.RollAllowed = true
	night := strategy
	night.ExecutionSession = multidaypaper.NightSession
	noRule := strategy
	noRule.Generator = nil
	noConfig := strategy
	noConfig.SignalConfig = nil
	noEntry := strategy
	noEntry.Entry = ""
	dayLane := strategy
	dayLane.Lane = multidaypaper.DayLane
	for name, bad := range map[string]agentpaperexecution.PortfolioRuntimeContext{"rolling": rolling, "night": night, "no_rule": noRule, "no_config": noConfig, "no_entry": noEntry, "day_lane": dayLane} {
		if multiDayGenerator(bad) == nil {
			t.Fatalf("generator accepted %s", name)
		}
	}
}
