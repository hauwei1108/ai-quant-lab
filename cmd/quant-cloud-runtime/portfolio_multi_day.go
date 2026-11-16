package main

import (
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"slices"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// The multi-day lane's entries are data, not strategy names (plan B2): each
// multi-day Context names its entry kind, its frozen Signal Runtime config and,
// for a signal_runtime strategy, the generator rule the roster declares
// (rules/paper-roster.yaml). The Runtime answers readiness from those facts
// and re-derives the same facts again in the open path; the Host only runs
// the frozen rule between the two and never names a strategy in source.
//
// month_end_generator (E1): the exchange calendar names the last trading
// date of a month, the lot is long, and the front contract must keep
// turnOfMonthMinimumExpiryDays trading days after the holding window.
//
// signal_runtime with window_after_holding (B1): any trading date; the
// front contract must keep the rule's minimum after the holding window.
//
// signal_runtime with clip_holding (T1): any trading date; the rule's
// minimum or fewer days left refuses the entry, and the holding clock is the
// earlier of the Context's clock and the expiry-safety day.
const turnOfMonthMinimumExpiryDays = 3

// multiDayReadyResult is the deterministic answer the Host turns into a
// Portfolio signal file. A cash answer carries one bounded reason; neither
// answer is an order, a Risk authorization or an account change.
type multiDayReadyResult struct {
	Status               string  `json:"status"`
	Reason               string  `json:"reason,omitempty"`
	StrategyID           string  `json:"strategy_id,omitempty"`
	StrategyVersion      string  `json:"strategy_version,omitempty"`
	Entry                string  `json:"entry,omitempty"`
	SignalConfig         string  `json:"signal_config,omitempty"`
	FlatReason           string  `json:"flat_reason,omitempty"`
	ContractCheck        string  `json:"contract_check,omitempty"`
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

// multiDayStrategies lists the program's multi-day lane strategies in roster
// (slot) order, so the Host runs their entries in the Owner's declared order.
// It never lists an order, a Risk authorization or an account change.
func multiDayStrategies(ctx context.Context, config portfolioActiveConfig) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil {
		return nil, activePortfolioError(err)
	}
	strategies, err := programMultiDayStrategies(program)
	if err != nil {
		return nil, err
	}
	listed := make([]map[string]any, 0, len(strategies))
	for _, strategy := range strategies {
		listed = append(listed, map[string]any{"strategy_id": strategy.StrategyID, "strategy_version": strategy.StrategyVersion, "entry": strategy.Entry})
	}
	return map[string]any{"status": "observed", "strategies": listed, "broker_order_created": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}, nil
}

// strategyReady answers whether one multi-day strategy may take a lot today:
// every entry condition the Runtime derives itself (current day session,
// front-month contract and its expiry under the strategy's expiry rule, the
// strategy's own lot, the lane's room, a pending order and the accepted
// premarket Regime). A month-end generator's "signal" is the whole entry; a
// signal_runtime strategy's "ready" still needs the frozen rule the Host runs
// next, with the Context's config. Neither answer is an order.
func strategyReady(ctx context.Context, config portfolioActiveConfig, strategyID string) (map[string]any, error) {
	program, err := loadActivePortfolioConfig(config)
	if err != nil || config.TradingDate == "" {
		return nil, activePortfolioError(err)
	}
	strategy, err := multiDayStrategyOf(program, strategyID)
	if err != nil {
		return nil, err
	}
	result := multiDayReadyResult{Status: "cash", StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, Entry: strategy.Entry, TradingDate: config.TradingDate, Simulation: true, LiveEffect: "none"}
	if strategy.Entry == agentpaperexecution.EntrySignalRuntime {
		result.SignalConfig, result.FlatReason, result.ContractCheck = strategy.SignalConfig.Path, strategy.Generator.FlatReason, strategy.Generator.ContractCheck
	}
	contractID, toExpiry, holding, reason, err := multiDayEntry(config.RepositoryRoot, config.TradingDate, config.Now(), strategy)
	if err != nil {
		return nil, err
	}
	if reason != "" {
		result.Reason = reason
		return multiDayOutput(result)
	}
	result.ContractID, result.TradingDaysToExpiry, result.MaximumHoldingDays = contractID, toExpiry, holding
	if strategy.Entry == agentpaperexecution.EntryMonthEndGenerator {
		// E1's answer keeps its historical shape: the holding clock is the
		// Context's own and is not repeated.
		result.MaximumHoldingDays = 0
	}
	if err = multiDayEntryReady(ctx, config, program, strategy, &result); err != nil {
		return nil, err
	}
	if result.Status == "ready" && strategy.Entry == agentpaperexecution.EntryMonthEndGenerator {
		result.Status, result.Side = "signal", string(agentpaperexecution.Buy)
	}
	return multiDayOutput(result)
}

// multiDayEntryReady applies the book and Regime conditions every multi-day
// entry shares. It leaves result as "ready" or as cash with one bounded reason.
func multiDayEntryReady(ctx context.Context, config portfolioActiveConfig, program agentpaperexecution.PortfolioProgramContext, strategy agentpaperexecution.PortfolioRuntimeContext, result *multiDayReadyResult) error {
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

// programMultiDayStrategies returns the program's multi-day lane strategies
// in slot order, after every one is checked against its generator. A
// multi-day strategy with no entry kind the Runtime runs refuses the whole
// lane before any signal is derived, so a roster line Go cannot run never
// holds a lot's headroom silently.
func programMultiDayStrategies(program agentpaperexecution.PortfolioProgramContext) ([]agentpaperexecution.PortfolioRuntimeContext, error) {
	type slotted struct {
		slot     int
		strategy agentpaperexecution.PortfolioRuntimeContext
	}
	var found []slotted
	for key := range program.StrategyKeys() {
		id, version, _ := splitStrategyKey(key)
		strategy, ok := program.Strategy(id, version)
		if !ok || strategy.Lane != multidaypaper.MultiDayLane {
			continue
		}
		if err := multiDayGenerator(strategy); err != nil {
			return nil, err
		}
		slot, ok := program.Slot(id, version)
		if !ok {
			return nil, fmt.Errorf("the active program has no slot for %s", id)
		}
		found = append(found, slotted{slot: slot, strategy: strategy})
	}
	sort.Slice(found, func(i, j int) bool { return found[i].slot < found[j].slot })
	strategies := make([]agentpaperexecution.PortfolioRuntimeContext, 0, len(found))
	for _, item := range found {
		strategies = append(strategies, item.strategy)
	}
	return strategies, nil
}

// multiDayStrategyOf finds one named strategy among the program's multi-day
// lane strategies, after every multi-day strategy is checked against its
// generator.
func multiDayStrategyOf(program agentpaperexecution.PortfolioProgramContext, strategyID string) (agentpaperexecution.PortfolioRuntimeContext, error) {
	strategies, err := programMultiDayStrategies(program)
	if err != nil {
		return agentpaperexecution.PortfolioRuntimeContext{}, err
	}
	var found []agentpaperexecution.PortfolioRuntimeContext
	for _, strategy := range strategies {
		if strategy.StrategyID == strategyID {
			found = append(found, strategy)
		}
	}
	if len(found) != 1 {
		return agentpaperexecution.PortfolioRuntimeContext{}, fmt.Errorf("the active program binds %d %s strategies, want exactly 1", len(found), strategyID)
	}
	return found[0], nil
}

// multiDayGenerator refuses a multi-day lane Context the Runtime has no
// generator for: the lane, session, Regime policy and roll must be the
// multi-day lane's, and the entry kind one of the two the Runtime runs with
// a complete rule. The Host's open path and the readiness share it, so a
// signal file for a long-only rule can never open anything else.
func multiDayGenerator(strategy agentpaperexecution.PortfolioRuntimeContext) error {
	known := strategy.Entry == agentpaperexecution.EntryMonthEndGenerator || strategy.Entry == agentpaperexecution.EntrySignalRuntime && strategy.Generator != nil && strategy.SignalConfig != nil
	if !known || strategy.Lane != multidaypaper.MultiDayLane || strategy.ExecutionSession != multidaypaper.DaySession || strategy.RegimePolicy != multidaypaper.IgnoreRegimeAfterEntry || strategy.RollAllowed {
		return fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
	}
	return nil
}

// multiDayEntry re-derives one strategy's calendar and contract conditions
// from the exchange calendar alone, under the Context's entry kind and
// expiry rule: the current day session, the month end for a month-end
// generator, and a front contract whose expiry keeps the rule's minimum. A
// non-empty reason is the bounded cash reason; err is a Runtime fault. The
// readiness and the open path both call it, so a signal file cannot assert
// a month end, a contract or a holding clock by itself.
func multiDayEntry(repositoryRoot, tradingDate string, now time.Time, strategy agentpaperexecution.PortfolioRuntimeContext) (contractID string, toExpiry, holding int, reason string, err error) {
	if err = multiDayGenerator(strategy); err != nil {
		return "", 0, 0, "", err
	}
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
	minimum, rule := turnOfMonthMinimumExpiryDays, agentpaperexecution.ExpiryRuleWindowAfterHolding
	if strategy.Entry == agentpaperexecution.EntryMonthEndGenerator {
		monthEnd, err := calendar.IsLastTradingDateOfMonth(day)
		if err != nil {
			return "", 0, 0, "", err
		}
		if !monthEnd {
			return "", 0, 0, "not_last_trading_date_of_month", nil
		}
	} else {
		minimum, rule = strategy.Generator.MinimumExpiryTradingDays, strategy.Generator.ExpiryRule
	}
	switch rule {
	case agentpaperexecution.ExpiryRuleWindowAfterHolding:
		contractID, toExpiry, err = multiDayFrontContract(repositoryRoot, day, strategy.MaximumHoldingDays)
		if err != nil {
			return "", 0, 0, "expiry_unverified", nil
		}
		if toExpiry-strategy.MaximumHoldingDays < minimum {
			return "", 0, 0, "expiry_too_close", nil
		}
		return contractID, toExpiry, strategy.MaximumHoldingDays, "", nil
	case agentpaperexecution.ExpiryRuleClipHolding:
		// The holding clock ages at each day-session end and the lot closes
		// at the next open-session poll, so a clock of k closes at the night
		// open of the (k-1)-th session after entry, the Paper proxy for that
		// session's close: k = toExpiry-minimum+1 is the session with the
		// minimum left.
		contractID, toExpiry, err = multiDayFrontContract(repositoryRoot, day, 1)
		if err != nil {
			return "", 0, 0, "expiry_unverified", nil
		}
		if toExpiry <= minimum {
			return "", 0, 0, "expiry_too_close", nil
		}
		return contractID, toExpiry, min(strategy.MaximumHoldingDays, toExpiry-minimum+1), "", nil
	}
	return "", 0, 0, "", fmt.Errorf("multi-day lane strategy %s@%s has no Runtime signal generator", strategy.StrategyID, strategy.StrategyVersion)
}

// verifyMultiDaySignal is the open path's own check of a multi-day signal
// file: the Host froze the Runtime's readiness (and ran the frozen rule for a
// signal_runtime strategy); the Runtime re-derives the long-only side, the
// front contract, its expiry and the holding clock before any Broker or Risk
// call, so a forged or stale signal cannot open a frozen rule.
func verifyMultiDaySignal(config portfolioActiveConfig, strategy agentpaperexecution.PortfolioRuntimeContext, signal agentpaperexecution.PortfolioSignal) (holding int, err error) {
	contractID, _, holding, reason, err := multiDayEntry(config.RepositoryRoot, signal.TradingDate, config.Now(), strategy)
	if err != nil {
		return 0, notSubmitted("multi_day_entry_not_eligible", err)
	}
	if reason != "" || signal.Side != agentpaperexecution.Buy || signal.ContractID != contractID {
		if reason == "" {
			reason = "signal_contradicts_frozen_rule"
		}
		return 0, notSubmitted("multi_day_entry_not_eligible", fmt.Errorf("%s", reason))
	}
	return holding, nil
}

func splitStrategyKey(key string) (string, string, bool) {
	for i := len(key) - 1; i >= 0; i-- {
		if key[i] == '@' {
			return key[:i], key[i+1:], true
		}
	}
	return key, "", false
}

// multiDayFrontContract is turnOfMonthContract for a lot that is held
// overnight. A front month delivered in a later calendar year (from the
// December last trading day on) is still refused: the host night plan and
// PollRisk load one calendar year, so the Dec 31 night session, which belongs
// to the first trading date of the next year, gets no poll-risk, close or
// finalize (internal/paperday/portfolio_plan.go). Until that night is watched,
// no multi-day lot may be opened that could be held through it.
func multiDayFrontContract(repositoryRoot string, day time.Time, holdingDays int) (string, int, error) {
	contractID, toExpiry, err := turnOfMonthContract(repositoryRoot, day, holdingDays)
	if err == nil && contractID[len("TMF"):len("TMF")+4] != day.Format("2006") {
		return "", 0, fmt.Errorf("front month %s crosses the unwatched year-end night", contractID)
	}
	return contractID, toExpiry, err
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

func multiDayOutput(result multiDayReadyResult) (map[string]any, error) {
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
