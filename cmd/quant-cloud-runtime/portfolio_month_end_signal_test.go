package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

// The Runtime no longer names any multi-day strategy; these are the roster's
// ids, kept here so the fixtures read as the strategies they stand for.
const (
	turnOfMonthStrategyID     = "tmf-turn-of-month-long"
	channelBreakoutStrategyID = "tmf-channel-breakout-long"
	basisDeviationStrategyID  = "tmf-basis-deviation-long"
)

// turnOfMonthFixture binds E1 as the program's multi-day lane strategy on
// 2026-10-30, October's last trading date, at 08:47, with the month-end
// generator entry. Every other part of the lifecycle fixture (SQLite ledger,
// Risk, Broker CLI, quotes) is unchanged. Every entry kind binds a published
// Signal Runtime config, as prepare-daily does; a mutation may replace it.
func turnOfMonthFixture(t *testing.T, tradingDate string, mutate func(*agentpaperexecution.PortfolioRuntimeContext)) *lifecycleFixture {
	t.Helper()
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	f.config.TradingDate = tradingDate
	f.clock(8, 47)
	var program agentpaperexecution.PortfolioProgramContext
	raw, err := os.ReadFile(f.config.ProgramContextPath)
	if err != nil || json.Unmarshal(raw, &program) != nil {
		t.Fatal("program fixture")
	}
	var strategy agentpaperexecution.PortfolioRuntimeContext
	raw, err = os.ReadFile(filepath.Join(f.root, program.StrategyContexts[0].Path))
	if err != nil || json.Unmarshal(raw, &strategy) != nil {
		t.Fatal("strategy fixture")
	}
	publish := func(path string, value any) agentpaperexecution.PortfolioEvidenceRef {
		target := filepath.Join(f.root, path)
		if err := os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			t.Fatal(err)
		}
		writeCommandJSON(t, target, value)
		raw, _ := os.ReadFile(target)
		sha := sha256.Sum256(raw)
		return agentpaperexecution.PortfolioEvidenceRef{Path: path, SHA256: hex.EncodeToString(sha[:])}
	}
	strategy.StrategyID, strategy.StrategyVersion, strategy.TaskID, strategy.StrategyStage = turnOfMonthStrategyID, "0.1.0", "fixture-e1-paper", "provisional_paper"
	strategy.Lane, strategy.MaximumHoldingDays = multidaypaper.MultiDayLane, 4
	strategy.PlannedLossTWD, strategy.StopDistancePoints, strategy.OvernightStressTWD = 3960, 380, 17130
	strategy.HeldRegimes, strategy.RegimeThreshold = []string{"Bull", "Bear", "Sideway"}, .7
	strategy.Entry = agentpaperexecution.EntryMonthEndGenerator
	if mutate != nil {
		mutate(&strategy)
	}
	if strategy.Entry != "" && strategy.SignalConfig == nil {
		ref := publish("strategies/library/"+strategy.StrategyID+"/signal-config.json", map[string]any{"strategy_id": strategy.StrategyID, "version": "0.1.0"})
		strategy.SignalConfig = &ref
	}
	strategy.StrategyStateReference = publish("strategies/state/"+strategy.StrategyID+"/0.1.0.json", map[string]any{"strategy_id": strategy.StrategyID, "version": "0.1.0", "stage": "provisional_paper"})
	program.StrategyContexts = append(program.StrategyContexts, publish("workspace/automation/runtime-control/contexts/strategy-e1.json", strategy))
	program.MaximumTotalPlannedLossTWD = 20000
	program.NotBefore, program.ExpiresAt = f.at.Add(-48*time.Hour), f.at.Add(48*time.Hour)
	writeCommandJSON(t, f.config.ProgramContextPath, program)
	f.update(map[string]any{"delivery_month": "202611"})
	f.signal(t, tradingDate, "TMF202611", agentpaperexecution.Buy)
	return f
}

func (f *lifecycleFixture) multiDayHeld(t *testing.T) bool {
	t.Helper()
	store, err := opsruntime.OpenReadOnly(context.Background(), f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	value, found, err := store.PortfolioLedger(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	return found && len(value.State.Book().MultiDay) > 0
}

func (f *lifecycleFixture) signal(t *testing.T, tradingDate, contract string, side agentpaperexecution.Side) {
	t.Helper()
	writeCommandJSON(t, f.config.SignalPath, agentpaperexecution.PortfolioSignal{SchemaVersion: 1, StrategyID: turnOfMonthStrategyID, StrategyVersion: "0.1.0", TradingDate: tradingDate, ContractID: contract, Side: side, ObservedAt: f.at.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
}

// acceptRegime records a premarket cash decision whose proposal carries the
// day's Regime, the way the daily roster leaves it for the month-end generator.
func (f *lifecycleFixture) acceptRegime(t *testing.T, direction string, confidence float64) {
	t.Helper()
	now := f.at.Add(-27 * time.Minute)
	decision := agentpaper.Decision{SchemaVersion: 3, TradingDate: f.config.TradingDate, CycleID: "agent-paper-" + now.Format("20060102"), Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionCash, IssuedAt: now, ExpiresAt: now.Add(30 * time.Minute), Simulation: true, LiveEffect: "none", Rationale: "fixture cash", Binding: agentpaper.InputBinding{OperationalReleaseID: "portfolio-rehearsal-batch"}}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: decision.Phase, OperationalReleaseID: "portfolio-rehearsal-batch"}
	proposal := agentpaper.DailyProposal{TradingDate: decision.TradingDate, Phase: decision.Phase, Action: "cash", Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: decision.TradingDate, Product: "TMF", Session: "day", Direction: direction, Volatility: "Normal", Confidence: confidence, FinalDecider: "Market Agent"}}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := json.Marshal(input)
	proposalRaw, _ := json.Marshal(proposal)
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if _, err = store.AcceptDailyDecision(context.Background(), "portfolio-rehearsal-batch", decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: proposalRaw}, now); err != nil {
		t.Fatal(err)
	}
}

func monthEndCash(t *testing.T, f *lifecycleFixture, want string) {
	t.Helper()
	result, err := strategyReady(context.Background(), f.config, turnOfMonthStrategyID)
	if err != nil || result["status"] != "cash" || result["reason"] != want || result["broker_order_created"] != false || result["transaction_authority"] != false || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("want cash %s, got %v err=%v", want, result, err)
	}
}

func TestMonthEndSignalReDerivesEveryEntryConditionBeforeAnswering(t *testing.T) {
	t.Run("not_month_end", func(t *testing.T) {
		monthEndCash(t, turnOfMonthFixture(t, "2026-10-13", nil), "not_last_trading_date_of_month")
	})
	t.Run("trading_date_not_current", func(t *testing.T) {
		f := turnOfMonthFixture(t, "2026-10-30", nil)
		f.at = f.at.AddDate(0, 0, -1)
		monthEndCash(t, f, "trading_date_not_current_day_session")
	})
	t.Run("expiry_too_close", func(t *testing.T) {
		// TMF202611 keeps 13 trading dates after 2026-10-30; a 20-day hold
		// would carry the lot through the contract's last trading day.
		monthEndCash(t, turnOfMonthFixture(t, "2026-10-30", func(s *agentpaperexecution.PortfolioRuntimeContext) { s.MaximumHoldingDays = 20 }), "expiry_too_close")
	})
	t.Run("regime_unavailable", func(t *testing.T) {
		monthEndCash(t, turnOfMonthFixture(t, "2026-10-30", nil), "regime_unavailable")
	})
	t.Run("regime_not_eligible", func(t *testing.T) {
		f := turnOfMonthFixture(t, "2026-10-30", func(s *agentpaperexecution.PortfolioRuntimeContext) { s.RegimeThreshold = .85 })
		f.acceptRegime(t, "Sideway", .8)
		monthEndCash(t, f, "regime_not_eligible")
	})
	t.Run("signal_then_lane_occupied", func(t *testing.T) {
		f := turnOfMonthFixture(t, "2026-10-30", nil)
		f.acceptRegime(t, "Bull", .8)
		result, err := strategyReady(context.Background(), f.config, turnOfMonthStrategyID)
		if err != nil || result["status"] != "signal" || result["side"] != "Buy" || result["contract_id"] != "TMF202611" || result["regime"] != "Bull" || result["regime_confidence"] != .8 || result["trading_days_to_expiry"] != 13.0 || result["maximum_holding_trading_days"] != nil || result["entry"] != "month_end_generator" || result["signal_config"] != nil || result["strategy_id"] != turnOfMonthStrategyID || result["strategy_version"] != "0.1.0" || result["broker_order_created"] != false || result["transaction_authority"] != false || result["live_effect"] != "none" {
			t.Fatalf("eligible month end did not signal: %v err=%v", result, err)
		}
		f.open(t, false)
		if f.submissions() != 1 || len(f.ledger(t).State.Book().MultiDay) == 0 {
			t.Fatal("E1 lot was not opened through the real open path")
		}
		monthEndCash(t, f, "multi_day_lane_occupied")
	})
	t.Run("program_without_generator", func(t *testing.T) {
		// A multi-day Context without an entry kind refuses the whole lane,
		// whatever its id says; so does one with an unknown entry kind.
		for _, entry := range []string{"", "fixture_entry"} {
			f := turnOfMonthFixture(t, "2026-10-30", func(s *agentpaperexecution.PortfolioRuntimeContext) { s.Entry = entry })
			if _, err := strategyReady(context.Background(), f.config, turnOfMonthStrategyID); err == nil {
				t.Fatalf("a multi-day strategy with entry %q answered", entry)
			}
		}
		f := turnOfMonthFixture(t, "2026-10-30", nil)
		if _, err := strategyReady(context.Background(), f.config, "fixture-multi"); err == nil {
			t.Fatal("a strategy the program does not bind answered")
		}
		g := newLifecycleFixture(t, agentpaperexecution.Buy)
		g.config.TradingDate = "2026-10-30"
		g.clock(8, 47)
		if _, err := strategyReady(context.Background(), g.config, turnOfMonthStrategyID); err == nil {
			t.Fatal("a program without a multi-day strategy answered")
		}
	})
}

// The signal file is Host output. The Runtime refuses to open E1 from a signal
// that contradicts the frozen rule, before any Broker or Risk call.
func TestOpenRefusesATurnOfMonthSignalThatContradictsTheFrozenRule(t *testing.T) {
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
		f := turnOfMonthFixture(t, "2026-10-30", nil)
		f.signal(t, "2026-10-30", "TMF202611", agentpaperexecution.Sell)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("wrong_contract", func(t *testing.T) {
		f := turnOfMonthFixture(t, "2026-10-30", nil)
		f.signal(t, "2026-10-30", "TMF202612", agentpaperexecution.Buy)
		refuse(t, f, "signal_contradicts_frozen_rule")
	})
	t.Run("not_month_end", func(t *testing.T) {
		f := turnOfMonthFixture(t, "2026-10-13", nil)
		f.update(map[string]any{"delivery_month": "202610"})
		f.signal(t, "2026-10-13", "TMF202610", agentpaperexecution.Buy)
		refuse(t, f, "not_last_trading_date_of_month")
	})
}
