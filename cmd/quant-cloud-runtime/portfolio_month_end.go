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
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// turnOfMonthStrategyID names E1, the month-end multi-day strategy. Its frozen rule (strategies/library/tmf-turn-of-month-long,
// workspace/research/cycles/research-20261031-batch-4/e1-paper-contract-0.1.0.yaml)
// needs no price data: the exchange calendar names the last trading date of a
// month, the lot is long, and the front-month contract must keep at least
// turnOfMonthMinimumExpiryDays trading days to its last trading day after the
// planned holding window.
const (
	turnOfMonthStrategyID        = "tmf-turn-of-month-long"
	turnOfMonthMinimumExpiryDays = 3
)

// channelBreakoutStrategyID names T1 (strategies/library/tmf-channel-breakout-long,
// workspace/research/cycles/research-20261101-batch-7/t1-paper-contract-0.1.0.yaml):
// long at the day-session open after the TX front series closes above its
// prior 55-session high. It never enters with channelBreakoutMinimumExpiryDays
// or fewer trading days left to the front contract's last trading day, and its
// holding clock is the earlier of 20 trading days and the expiry-safety day,
// the session whose distance to expiry first reaches the minimum.
const (
	channelBreakoutStrategyID         = "tmf-channel-breakout-long"
	channelBreakoutMinimumExpiryDays  = 3
	channelBreakoutMaximumHoldingDays = 20
)

// basisDeviationStrategyID names B1 (strategies/library/tmf-basis-deviation-long,
// workspace/research/cycles/research-20261101-batch-6/b1-paper-contract-0.1.0.yaml):
// long at the day-session open after the TX 13:30 near-month price minus the
// TAIEX close falls into the lowest decile of its deviations, held three
// sessions. Like E1 the front contract must keep basisDeviationMinimumExpiryDays
// trading days to its last trading day after the holding window.
const (
	basisDeviationStrategyID         = "tmf-basis-deviation-long"
	basisDeviationMinimumExpiryDays  = 3
	basisDeviationMaximumHoldingDays = 3
)

// monthEndSignalResult is the deterministic answer the Host turns into a
// Portfolio signal file. A cash answer carries one bounded reason; neither
// answer is an order, a Risk authorization or an account change.
type monthEndSignalResult struct {
	Status               string  `json:"status"`
	Reason               string  `json:"reason,omitempty"`
	StrategyID           string  `json:"strategy_id,omitempty"`
	StrategyVersion      string  `json:"strategy_version,omitempty"`
	TradingDate          string  `json:"trading_date"`
	ContractID           string  `json:"contract_id,omitempty"`
	Side                 string  `json:"side,omitempty"`
	Regime               string  `json:"regime,omitempty"`
	RegimeConfidence     float64 `json:"regime_confidence,omitempty"`
	TradingDaysToExpiry  int     `json:"trading_days_to_expiry,omitempty"`
	MaximumHoldingDays   int     `json:"maximum_holding_trading_days,omitempty"`
	BrokerOrderCreated   bool    `json:"broker_order_created"`
	TransactionAuthority bool    `json:"transaction_authority"`
	Simulation           bool    `json:"simulation"`
	LiveEffect           string  `json:"live_effect"`
}

func monthEndSignal(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.TradingDate == "" {
		return nil, activePortfolioError(err)
	}
	strategy, err := multiDayStrategyOf(program, turnOfMonthStrategyID)
	if err != nil {
		return nil, err
	}
	result := monthEndSignalResult{Status: "cash", StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: config.TradingDate, Simulation: true, LiveEffect: "none"}
	contractID, toExpiry, reason, err := turnOfMonthEntry(config.RepositoryRoot, config.TradingDate, config.Now(), strategy)
	if err != nil {
		return nil, err
	}
	if reason != "" {
		result.Reason = reason
		return monthEndOutput(result)
	}
	result.ContractID, result.TradingDaysToExpiry = contractID, toExpiry
	if err = multiDayEntryReady(ctx, config, program, strategy, &result); err != nil {
		return nil, err
	}
	if result.Status == "ready" {
		result.Status, result.Side = "signal", string(agentpaperexecution.Buy)
	}
	return monthEndOutput(result)
}

// channelBreakoutReady answers whether T1 may take a lot today: every entry
// condition the Runtime can derive itself (current day session, front-month
// contract and its expiry, the strategy's own lot, the lane's room, a pending
// order and the accepted premarket Regime). The breakout itself comes from the
// frozen research rule the Host runs next; "ready" is never an order.
func channelBreakoutReady(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.TradingDate == "" {
		return nil, activePortfolioError(err)
	}
	strategy, err := multiDayStrategyOf(program, channelBreakoutStrategyID)
	if err != nil {
		return nil, err
	}
	result := monthEndSignalResult{Status: "cash", StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: config.TradingDate, Simulation: true, LiveEffect: "none"}
	contractID, toExpiry, holding, reason, err := channelBreakoutEntry(config.RepositoryRoot, config.TradingDate, config.Now(), strategy)
	if err != nil {
		return nil, err
	}
	if reason != "" {
		result.Reason = reason
		return monthEndOutput(result)
	}
	result.ContractID, result.TradingDaysToExpiry, result.MaximumHoldingDays = contractID, toExpiry, holding
	if err = multiDayEntryReady(ctx, config, program, strategy, &result); err != nil {
		return nil, err
	}
	return monthEndOutput(result)
}

// basisDeviationReady answers whether B1 may take a lot today, with the same
// Runtime-derived conditions as T1; the basis deviation itself comes from the
// frozen research rule the Host runs next. "ready" is never an order.
func basisDeviationReady(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.TradingDate == "" {
		return nil, activePortfolioError(err)
	}
	strategy, err := multiDayStrategyOf(program, basisDeviationStrategyID)
	if err != nil {
		return nil, err
	}
	result := monthEndSignalResult{Status: "cash", StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: config.TradingDate, Simulation: true, LiveEffect: "none"}
	contractID, toExpiry, reason, err := basisDeviationEntry(config.RepositoryRoot, config.TradingDate, config.Now(), strategy)
	if err != nil {
		return nil, err
	}
	if reason != "" {
		result.Reason = reason
		return monthEndOutput(result)
	}
	result.ContractID, result.TradingDaysToExpiry, result.MaximumHoldingDays = contractID, toExpiry, strategy.MaximumHoldingDays
	if err = multiDayEntryReady(ctx, config, program, strategy, &result); err != nil {
		return nil, err
	}
	return monthEndOutput(result)
}

// multiDayEntryReady applies the book and Regime conditions every multi-day
// entry shares. It leaves result as "ready" or as cash with one bounded reason.
func multiDayEntryReady(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, strategy agentpaperexecution.PortfolioRuntimeContext, result *monthEndSignalResult) error {
	store, err := opsruntime.OpenReadOnly(ctx, config.DBPath)
	if err != nil {
		return err
	}
	defer store.Close()
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil {
		return err
	}
	if found && ledger.Pending != nil {
		result.Reason = "pending_order"
		return nil
	}
	if found {
		book := ledger.State.Book()
		// Each multi-day strategy holds at most its own one lot; the lane's
		// other strategies may hold theirs, but a full lane takes no more.
		if _, held := book.MultiDayPositionFor(strategy.StrategyID, strategy.StrategyVersion); held {
			result.Reason = "multi_day_lane_occupied"
			return nil
		}
		if len(book.MultiDay) >= program.Limits().Normalized().MaximumMultiDayContracts {
			result.Reason = "multi_day_lane_full"
			return nil
		}
	}
	cycleID, err := portfolioCycleID(config.TradingDate)
	if err != nil {
		return err
	}
	workspace := filepath.Join(config.RepositoryRoot, "workspace")
	if multiDayExitIdentityUsed(func(id string) bool { return agentpaperexecution.KnownPaperOrder(workspace, cycleID, id) }, program, cycleID, strategy) {
		result.Reason = "exit_identity_used_this_cycle"
		return nil
	}
	accepted, found, err := store.AcceptedDailyDecision(ctx, config.TradingDate, agentpaper.PhasePremarket)
	if err != nil {
		return err
	}
	var proposal agentpaper.DailyProposal
	if !found || len(accepted.ProposalBytes) == 0 || json.Unmarshal(accepted.ProposalBytes, &proposal) != nil || proposal.TradingDate != config.TradingDate || proposal.Regime == nil {
		result.Reason = "regime_unavailable"
		return nil
	}
	regime := proposal.Regime
	if !slices.Contains(strategy.HeldRegimes, regime.Direction) || regime.Confidence < strategy.RegimeThreshold || regime.Confidence > 1 {
		result.Reason = "regime_not_eligible"
		return nil
	}
	result.Status, result.Reason, result.Regime, result.RegimeConfidence = "ready", "", regime.Direction, regime.Confidence
	return nil
}

// multiDaySignalGenerators names every multi-day lane strategy the Runtime
// has a frozen signal generator for. A program binding any other multi-day
// strategy is refused before a signal is derived.
var multiDaySignalGenerators = map[string]func(agentpaperexecution.PortfolioRuntimeContext) error{
	turnOfMonthStrategyID:     turnOfMonthGenerator,
	channelBreakoutStrategyID: channelBreakoutGenerator,
	basisDeviationStrategyID:  basisDeviationGenerator,
}

// multiDayStrategyOf finds one named strategy among the program's multi-day
// lane strategies, after every multi-day strategy is checked against its own
// frozen generator.
func multiDayStrategyOf(program agentpaperexecution.PortfolioProgramContext, strategyID string) (agentpaperexecution.PortfolioRuntimeContext, error) {
	var found []agentpaperexecution.PortfolioRuntimeContext
	for key := range program.StrategyKeys() {
		id, version, _ := splitStrategyKey(key)
		strategy, ok := program.Strategy(id, version)
		if !ok || strategy.Lane != multidaypaper.MultiDayLane {
			continue
		}
		generator, known := multiDaySignalGenerators[strategy.StrategyID]
		if !known {
			return agentpaperexecution.PortfolioRuntimeContext{}, fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
		}
		if err := generator(strategy); err != nil {
			return agentpaperexecution.PortfolioRuntimeContext{}, err
		}
		if strategy.StrategyID == strategyID {
			found = append(found, strategy)
		}
	}
	if len(found) != 1 {
		return agentpaperexecution.PortfolioRuntimeContext{}, fmt.Errorf("the active program binds %d %s strategies, want exactly 1", len(found), strategyID)
	}
	return found[0], nil
}

// turnOfMonthGenerator refuses a multi-day lane strategy the Runtime has no
// frozen signal generator for. The Host's open path and the month-end signal
// share it, so a signal file for a long-only rule can never open anything else.
func turnOfMonthGenerator(strategy agentpaperexecution.PortfolioRuntimeContext) error {
	if strategy.Lane != multidaypaper.MultiDayLane || strategy.StrategyID != turnOfMonthStrategyID || strategy.ExecutionSession != multidaypaper.DaySession || strategy.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry || strategy.RollAllowed {
		return fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
	}
	return nil
}

// channelBreakoutGenerator refuses a T1 Context whose lane, session, Regime
// policy, roll or holding window differ from the frozen rule.
func channelBreakoutGenerator(strategy agentpaperexecution.PortfolioRuntimeContext) error {
	if strategy.Lane != multidaypaper.MultiDayLane || strategy.StrategyID != channelBreakoutStrategyID || strategy.ExecutionSession != multidaypaper.DaySession || strategy.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry || strategy.RollAllowed || strategy.MaximumHoldingDays != channelBreakoutMaximumHoldingDays {
		return fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
	}
	return nil
}

// basisDeviationGenerator refuses a B1 Context whose lane, session, Regime
// policy, roll or holding window differ from the frozen rule.
func basisDeviationGenerator(strategy agentpaperexecution.PortfolioRuntimeContext) error {
	if strategy.Lane != multidaypaper.MultiDayLane || strategy.StrategyID != basisDeviationStrategyID || strategy.ExecutionSession != multidaypaper.DaySession || strategy.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry || strategy.RollAllowed || strategy.MaximumHoldingDays != basisDeviationMaximumHoldingDays {
		return fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
	}
	return nil
}

// basisDeviationEntry re-derives B1's calendar and contract conditions from
// the exchange calendar alone, as E1 does without the month end: the current
// day session, and a front contract that keeps basisDeviationMinimumExpiryDays
// after the three-session window (the study's expiry_too_close and
// contract_roll_inside_window skips). The holding clock of 3 closes the lot at
// the night open of the third session, the Paper proxy for its day close.
func basisDeviationEntry(repositoryRoot, tradingDate string, now time.Time, strategy agentpaperexecution.PortfolioRuntimeContext) (contractID string, toExpiry int, reason string, err error) {
	calendar, err := loadPortfolioCalendar(repositoryRoot, tradingDate)
	if err != nil {
		return "", 0, "", fmt.Errorf("portfolio calendar unavailable: %w", err)
	}
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil {
		return "", 0, "", err
	}
	if exchangeDay, dateErr := calendar.ExchangeTradingDateAt(now.In(portfolioTaipei()), string(multidaypaper.DaySession)); dateErr != nil || exchangeDay.Format(time.DateOnly) != tradingDate {
		return "", 0, "trading_date_not_current_day_session", nil
	}
	contractID, toExpiry, err = turnOfMonthContract(repositoryRoot, day, strategy.MaximumHoldingDays)
	if err != nil {
		return "", 0, "expiry_unverified", nil
	}
	if toExpiry-strategy.MaximumHoldingDays < basisDeviationMinimumExpiryDays {
		return "", 0, "expiry_too_close", nil
	}
	return contractID, toExpiry, "", nil
}

// channelBreakoutEntry re-derives T1's calendar and contract conditions from
// the exchange calendar alone. The holding clock ages at each day-session end
// and the lot closes at the next open-session poll, so a clock of k closes at
// the night open of the (k-1)-th session after entry, the Paper proxy for that
// session's close: k = 20 is the twentieth session counting the entry day, and
// k = toExpiry-2 is the session with channelBreakoutMinimumExpiryDays left.
func channelBreakoutEntry(repositoryRoot, tradingDate string, now time.Time, strategy agentpaperexecution.PortfolioRuntimeContext) (contractID string, toExpiry, holding int, reason string, err error) {
	calendar, err := loadPortfolioCalendar(repositoryRoot, tradingDate)
	if err != nil {
		return "", 0, 0, "", fmt.Errorf("portfolio calendar unavailable: %w", err)
	}
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil {
		return "", 0, 0, "", err
	}
	if exchangeDay, dateErr := calendar.ExchangeTradingDateAt(now.In(portfolioTaipei()), string(multidaypaper.DaySession)); dateErr != nil || exchangeDay.Format(time.DateOnly) != tradingDate {
		return "", 0, 0, "trading_date_not_current_day_session", nil
	}
	contractID, toExpiry, err = turnOfMonthContract(repositoryRoot, day, 1)
	if err != nil {
		return "", 0, 0, "expiry_unverified", nil
	}
	if toExpiry <= channelBreakoutMinimumExpiryDays {
		return "", 0, 0, "expiry_too_close", nil
	}
	holding = min(strategy.MaximumHoldingDays, toExpiry-channelBreakoutMinimumExpiryDays+1)
	return contractID, toExpiry, holding, "", nil
}

// turnOfMonthEntry re-derives the calendar half of E1's entry rule from the
// exchange calendar alone: the trading date must be the current day session and
// the last trading date of its month, and the front-month contract must keep
// turnOfMonthMinimumExpiryDays after the holding window. A non-empty reason is
// the bounded cash reason; err is a Runtime fault. The signal generator and the
// open path both call it, so a signal file cannot assert a month end by itself.
func turnOfMonthEntry(repositoryRoot, tradingDate string, now time.Time, strategy agentpaperexecution.PortfolioRuntimeContext) (contractID string, toExpiry int, reason string, err error) {
	calendar, err := loadPortfolioCalendar(repositoryRoot, tradingDate)
	if err != nil {
		return "", 0, "", fmt.Errorf("portfolio calendar unavailable: %w", err)
	}
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, portfolioTaipei())
	if err != nil {
		return "", 0, "", err
	}
	if exchangeDay, dateErr := calendar.ExchangeTradingDateAt(now.In(portfolioTaipei()), string(multidaypaper.DaySession)); dateErr != nil || exchangeDay.Format(time.DateOnly) != tradingDate {
		return "", 0, "trading_date_not_current_day_session", nil
	}
	monthEnd, err := calendar.IsLastTradingDateOfMonth(day)
	if err != nil {
		return "", 0, "", err
	}
	if !monthEnd {
		return "", 0, "not_last_trading_date_of_month", nil
	}
	contractID, toExpiry, err = turnOfMonthContract(repositoryRoot, day, strategy.MaximumHoldingDays)
	if err != nil {
		return "", 0, "expiry_unverified", nil
	}
	if toExpiry-strategy.MaximumHoldingDays < turnOfMonthMinimumExpiryDays {
		return "", 0, "expiry_too_close", nil
	}
	return contractID, toExpiry, "", nil
}

func splitStrategyKey(key string) (string, string, bool) {
	for i := len(key) - 1; i >= 0; i-- {
		if key[i] == '@' {
			return key[:i], key[i+1:], true
		}
	}
	return key, "", false
}

// turnOfMonthContract names the front-month TMF contract on a trading date and
// counts the trading dates from that date (exclusive) to the contract's last
// trading day (inclusive). The last trading day is the third Wednesday of the
// delivery month moved to the next trading date when the exchange is closed
// (rules/product-specs/tmf-1.0.0.json). Any date outside the loaded calendars
// fails closed.
func turnOfMonthContract(repositoryRoot string, day time.Time, holdingDays int) (string, int, error) {
	calendars := map[int]tradingcalendar.Calendar{}
	calendarFor := func(at time.Time) (tradingcalendar.Calendar, error) {
		if calendar, ok := calendars[at.Year()]; ok {
			return calendar, nil
		}
		calendar, err := loadPortfolioCalendar(repositoryRoot, at.Format(time.DateOnly))
		if err != nil {
			return tradingcalendar.Calendar{}, err
		}
		calendars[at.Year()] = calendar
		return calendar, nil
	}
	lastTradingDay := func(year int, month time.Month) (time.Time, error) {
		first := time.Date(year, month, 1, 0, 0, 0, 0, portfolioTaipei())
		nominal := first.AddDate(0, 0, (int(time.Wednesday)-int(first.Weekday())+7)%7+14)
		calendar, err := calendarFor(nominal)
		if err != nil {
			return time.Time{}, err
		}
		open, err := calendar.IsTradingDate(nominal)
		if err != nil {
			return time.Time{}, err
		}
		if open {
			return nominal, nil
		}
		return calendar.NextTradingDate(nominal)
	}
	if holdingDays < 1 {
		return "", 0, fmt.Errorf("holding window invalid")
	}
	delivery := time.Date(day.Year(), day.Month(), 1, 0, 0, 0, 0, portfolioTaipei())
	expiry, err := lastTradingDay(delivery.Year(), delivery.Month())
	if err != nil {
		return "", 0, err
	}
	if !day.Before(expiry) {
		// The current month's contract has expired or expires today: the
		// front month is the next delivery month.
		delivery = delivery.AddDate(0, 1, 0)
		if expiry, err = lastTradingDay(delivery.Year(), delivery.Month()); err != nil {
			return "", 0, err
		}
	}
	count := 0
	for at := day.AddDate(0, 0, 1); !at.After(expiry); at = at.AddDate(0, 0, 1) {
		calendar, err := calendarFor(at)
		if err != nil {
			return "", 0, err
		}
		open, err := calendar.IsTradingDate(at)
		if err != nil {
			return "", 0, err
		}
		if open {
			count++
		}
	}
	return "TMF" + delivery.Format("200601"), count, nil
}

func monthEndOutput(result monthEndSignalResult) (map[string]any, error) {
	raw, err := json.Marshal(result)
	if err != nil {
		return nil, err
	}
	var output map[string]any
	if err = json.Unmarshal(raw, &output); err != nil {
		return nil, err
	}
	return output, nil
}
