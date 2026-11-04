package main

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"slices"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// openingWeaknessStrategyID names D1 (strategies/library/tmf-day-session-opening-weakness-short,
// workspace/research/cycles/research-20261104-batch-8/d1-paper-contract-0.1.0.yaml):
// one TMF contract short in the day lane from the 09:01 minute when the prior
// complete TX day close is below its 20-session average and the TX 09:00
// close is below the 08:46 open; exit 13:40, 13:25 on the monthly settlement
// date, protective stop 380 points. The Host runs the frozen rule on the TX
// opening window; the Runtime alone decides the contract, the side and the
// minute, and never lets the daily AI selection open this strategy.
const openingWeaknessStrategyID = "tmf-day-session-opening-weakness-short"

// openingWeaknessEntryGrace is how long after the 09:01 minute starts the
// Runtime still accepts D1's entry: the Host must start the tracked open
// inside the minute; the grace only covers the Runtime process start.
const openingWeaknessEntryGrace = 2 * time.Minute

// openingWeaknessGenerator refuses a D1 Context whose lane, session, holding,
// roll or Regime policy differ from the frozen rule.
func openingWeaknessGenerator(strategy agentpaperexecution.PortfolioRuntimeContext) error {
	if strategy.StrategyID != openingWeaknessStrategyID || strategy.Lane != multidaypaper.DayLane || strategy.ExecutionSession != multidaypaper.DaySession || strategy.MaximumHoldingDays != 1 || strategy.RollAllowed || strategy.WeekendHolding || strategy.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry {
		return fmt.Errorf("day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
	}
	return nil
}

// dayGeneratorStrategy says whether a day-lane strategy is opened only by its
// own frozen generator, never by the daily selection.
func dayGeneratorStrategy(strategyID string) bool {
	return strategyID == openingWeaknessStrategyID
}

// openingWeaknessStrategyOf finds the program's single D1 Context.
// programBindsOpeningWeakness reports whether any roster entry names D1.
func programBindsOpeningWeakness(program agentpaperexecution.PortfolioProgramContext) bool {
	for key := range program.StrategyKeys() {
		if id, _, _ := splitStrategyKey(key); id == openingWeaknessStrategyID {
			return true
		}
	}
	return false
}

func openingWeaknessStrategyOf(program agentpaperexecution.PortfolioProgramContext) (agentpaperexecution.PortfolioRuntimeContext, int, error) {
	var found []agentpaperexecution.PortfolioRuntimeContext
	for key := range program.StrategyKeys() {
		id, version, _ := splitStrategyKey(key)
		if id != openingWeaknessStrategyID {
			continue
		}
		strategy, ok := program.Strategy(id, version)
		if !ok {
			continue
		}
		if err := openingWeaknessGenerator(strategy); err != nil {
			return agentpaperexecution.PortfolioRuntimeContext{}, 0, err
		}
		found = append(found, strategy)
	}
	if len(found) != 1 {
		return agentpaperexecution.PortfolioRuntimeContext{}, 0, fmt.Errorf("the active program binds %d %s strategies, want exactly 1", len(found), openingWeaknessStrategyID)
	}
	slot, ok := program.Slot(found[0].StrategyID, found[0].StrategyVersion)
	if !ok {
		return agentpaperexecution.PortfolioRuntimeContext{}, 0, fmt.Errorf("the active program has no slot for %s", openingWeaknessStrategyID)
	}
	return found[0], slot, nil
}

// openingWeaknessEntry re-derives D1's calendar, minute and contract from the
// exchange calendar alone: the current day session, the 09:01 entry minute
// (with the process grace) and the front-month TMF contract, the next month
// on its last trading day. A non-empty reason is the bounded cash reason.
func openingWeaknessEntry(repositoryRoot, tradingDate string, now time.Time) (contractID, reason string, err error) {
	calendar, err := loadPortfolioCalendar(repositoryRoot, tradingDate)
	if err != nil {
		return "", "", fmt.Errorf("portfolio calendar unavailable: %w", err)
	}
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil {
		return "", "", err
	}
	local := now.In(portfolioTaipei())
	if exchangeDay, dateErr := calendar.ExchangeTradingDateAt(local, string(multidaypaper.DaySession)); dateErr != nil || exchangeDay.Format(time.DateOnly) != tradingDate {
		return "", "trading_date_not_current_day_session", nil
	}
	entry := paperday.OpeningWeaknessEntry.On(day, portfolioTaipei())
	if local.Before(entry) || !local.Before(entry.Add(openingWeaknessEntryGrace)) {
		return "", "outside_entry_minute", nil
	}
	contractID, _, err = turnOfMonthContract(repositoryRoot, day, 1)
	if err != nil {
		return "", "expiry_unverified", nil
	}
	return contractID, "", nil
}

// openingWeaknessReady answers whether D1 may take its lot now: every
// condition the Runtime derives itself (current day session and minute, the
// front contract, D1's own lot, a lot closed today, its used entry identity,
// a pending order, the day lane's room and the accepted premarket Regime that
// the book records). The weakness itself comes from the frozen research rule
// the Host runs next; "ready" is never an order.
func openingWeaknessReady(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.TradingDate == "" {
		return nil, activePortfolioError(err)
	}
	strategy, slot, err := openingWeaknessStrategyOf(program)
	if err != nil {
		return nil, err
	}
	result := monthEndSignalResult{Status: "cash", StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: config.TradingDate, Simulation: true, LiveEffect: "none"}
	contractID, reason, err := openingWeaknessEntry(config.RepositoryRoot, config.TradingDate, config.Now())
	if err != nil {
		return nil, err
	}
	if reason != "" {
		result.Reason = reason
		return monthEndOutput(result)
	}
	result.ContractID = contractID
	store, err := opsruntime.OpenReadOnly(ctx, config.DBPath)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return nil, err
	}
	cycleID, err := portfolioCycleID(config.TradingDate)
	if err != nil {
		return nil, err
	}
	workspace := filepath.Join(config.RepositoryRoot, "workspace")
	switch {
	case found && ledger.Pending != nil:
		result.Reason = "pending_order"
	case found && hasDayPosition(ledger, strategy):
		result.Reason = "opening_weakness_held"
	case found && ledger.State.ClosedToday(strategy.StrategyID, strategy.StrategyVersion, config.TradingDate):
		result.Reason = "closed_today"
	case found && ledger.State.Book().NetByContract()[contractID] > 0:
		// Risk never lets an opening order net against another strategy's
		// long (portfolio_opposite_contract_unsupported); D1 stays out on a
		// day E1, T1, B1 or a day lot already holds the front month long.
		result.Reason = "opposite_position_held"
	case agentpaperexecution.KnownPaperOrder(workspace, cycleID, agentpaperexecution.PortfolioDayEntryID(cycleID, slot)):
		result.Reason = "entry_identity_used_this_cycle"
	case found && len(ledger.State.Book().Day) >= program.Limits().Normalized().MaximumDayContracts:
		result.Reason = "day_lane_full"
	}
	if result.Reason != "" {
		return monthEndOutput(result)
	}
	accepted, acceptedFound, err := store.AcceptedDailyDecision(ctx, config.TradingDate, agentpaper.PhasePremarket)
	if err != nil {
		return nil, err
	}
	var proposal agentpaper.DailyProposal
	if !acceptedFound || len(accepted.ProposalBytes) == 0 || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || proposal.TradingDate != config.TradingDate || proposal.Regime == nil {
		result.Reason = "regime_unavailable"
		return monthEndOutput(result)
	}
	regime := proposal.Regime
	if !slices.Contains(strategy.HeldRegimes, regime.Direction) || regime.Confidence < strategy.RegimeThreshold || regime.Confidence > 1 {
		result.Reason = "regime_not_eligible"
		return monthEndOutput(result)
	}
	result.Status, result.Regime, result.RegimeConfidence = "ready", regime.Direction, regime.Confidence
	return monthEndOutput(result)
}

func hasDayPosition(ledger opsruntime.PortfolioLedger, strategy agentpaperexecution.PortfolioRuntimeContext) bool {
	_, held := ledger.State.Book().DayPositionFor(strategy.StrategyID, strategy.StrategyVersion)
	return held
}

// verifyOpeningWeaknessSignal is the open path's own check of a D1 signal
// file: the Host ran the frozen rule, and the Runtime re-derives the minute,
// the front contract and the short-only side before any Broker or Risk call.
func verifyOpeningWeaknessSignal(config portfolioActiveConfig, strategy agentpaperexecution.PortfolioRuntimeContext, signal agentpaperexecution.PortfolioSignal) error {
	if err := openingWeaknessGenerator(strategy); err != nil {
		return notSubmitted("day_entry_not_eligible", err)
	}
	contractID, reason, err := openingWeaknessEntry(config.RepositoryRoot, signal.TradingDate, config.Now())
	if err != nil {
		return notSubmitted("day_entry_not_eligible", err)
	}
	if reason != "" || signal.Side != agentpaperexecution.Sell || signal.ContractID != contractID {
		if reason == "" {
			reason = "signal_contradicts_frozen_rule"
		}
		return notSubmitted("day_entry_not_eligible", fmt.Errorf("%s", reason))
	}
	return nil
}

func closePortfolioOpeningWeakness(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	return closePortfolioOpeningWeaknessWithBroker(ctx, config, func(value agentpaperexecution.ShioajiBrokerConfig) (agentpaperexecution.Broker, error) {
		return agentpaperexecution.NewShioajiBroker(value)
	})
}

// closePortfolioOpeningWeaknessWithBroker retires D1's own day lot at its
// frozen exit by the same targeted close a protective stop uses: on the
// account's net side by its own one-contract order, otherwise with an offset
// partner. Nothing else is closed; with no D1 lot it answers without a Broker
// call, and a pending order is left to Status and Reconcile.
func closePortfolioOpeningWeaknessWithBroker(ctx context.Context, config portfolioActiveConfig, newBroker portfolioBrokerFactory) (output map[string]any, resultErr error) {
	program, session, _, cycleID, err := loadPortfolioSession(config, true)
	if err != nil || newBroker == nil || session != multidaypaper.DaySession {
		return nil, activePortfolioError(err)
	}
	if !programBindsOpeningWeakness(program) {
		// A roster without D1 has nothing for D1's exit to close.
		return map[string]any{"status": "not_configured", "release_id": program.OperationalReleaseID, "program_sha256": program.SHA256(), "strategy_id": openingWeaknessStrategyID, "trading_date": config.TradingDate, "session": session, "close_reason": "strategy_exit", "simulation": true, "live_effect": "none"}, nil
	}
	strategy, _, err := openingWeaknessStrategyOf(program)
	if err != nil {
		return nil, err
	}
	extra := map[string]any{"cycle_id": cycleID, "trading_date": config.TradingDate, "session": session, "strategy_id": strategy.StrategyID, "strategy_version": strategy.StrategyVersion, "close_reason": "strategy_exit"}
	reader, err := opsruntime.OpenReadOnly(ctx, config.DBPath)
	if err != nil {
		return nil, err
	}
	ledger, found, err := reader.PortfolioLedger(ctx)
	_ = reader.Close()
	if err != nil {
		return nil, err
	}
	if !found || !hasDayPosition(ledger, strategy) {
		pending := found && ledger.Pending != nil
		return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "not_held", Revision: ledger.Revision, DayLots: len(ledger.State.Book().Day), DayLaneFlat: len(ledger.State.Book().Day) == 0, MultiDayHeld: len(ledger.State.Book().MultiDay) > 0, PendingOrder: pending, LiveEffect: "none"}, extra), nil
	}
	store, broker, runtime, err := activePortfolioRuntime(ctx, config, program, cycleID, newBroker)
	if err != nil {
		return nil, err
	}
	defer store.Close()
	defer cleanupPortfolioBroker(broker, &resultErr)
	ledger, found, err = store.PortfolioLedger(ctx)
	if err != nil || !found {
		return nil, fmt.Errorf("portfolio ledger unavailable")
	}
	held, ok := ledger.State.Book().DayPositionFor(strategy.StrategyID, strategy.StrategyVersion)
	if !ok {
		return activePortfolioOutput(program, agentpaperexecution.PortfolioRuntimeResult{State: "not_held", Revision: ledger.Revision, DayLots: len(ledger.State.Book().Day), DayLaneFlat: len(ledger.State.Book().Day) == 0, MultiDayHeld: len(ledger.State.Book().MultiDay) > 0, PendingOrder: ledger.Pending != nil, LiveEffect: "none"}, extra), nil
	}
	closes, err := portfolioCloses(program, cycleID, session, ledger.State.Book().Day)
	if err != nil {
		return nil, err
	}
	result, err := runtime.CloseDayLot(ctx, agentpaperexecution.PortfolioDayLotClose{PositionID: held.PositionID, Reason: "strategy_exit", Closes: closes, OffsetExitByOrder: portfolioOffsetExitByOrder(ctx, program, config.DBPath)})
	if err != nil {
		return nil, err
	}
	return activePortfolioOutput(program, result, extra), nil
}
