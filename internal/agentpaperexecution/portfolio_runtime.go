package agentpaperexecution

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type PortfolioRuntime struct {
	caller *PortfolioCaller
}

type PortfolioOpenCommand struct {
	ClientOrderID string
	TradingDate   string
	Calendar      *tradingcalendar.Calendar
	Risk          paperrisk.TMFPortfolioRequest
}

type NightSafetySchedule struct {
	PrecheckAt       time.Time
	PrimaryFlattenAt time.Time
	RetryAt          time.Time
	IndependentAt    time.Time
	ZeroExposureAt   time.Time
}

type PortfolioSessionClose struct {
	Session     multidaypaper.Session
	TradingDate string
	ClosedAt    time.Time
	Closes      map[string]PortfolioLaneClose
	Calendar    *tradingcalendar.Calendar
}

type PortfolioRuntimeResult struct {
	State          string
	Revision       uint64
	DayLots        int
	DayLaneFlat    bool
	MultiDayHeld   bool
	PendingOrder   bool
	TradingDayAged bool
	LiveEffect     string
	RiskDecision   *paperrisk.Decision
}

type PortfolioLaneClose struct {
	ClientOrderID string
	Risk          paperrisk.TMFPortfolioRequest
}

// PortfolioDayClose flattens every day lot. Closes names, for each held lot
// by position id, the order identity and Risk request its own strategy would
// use; lots on the account's net side close by those orders, offset lots close
// virtually in pairs.
type PortfolioDayClose struct {
	Reason string
	Closes map[string]PortfolioLaneClose
}

type PortfolioRiskPoll struct {
	Session         multidaypaper.Session
	TradingDate     string
	Calendar        *tradingcalendar.Calendar
	LastCheckAt     time.Time
	CloseByPosition map[string]PortfolioLaneClose
	// OffsetExitByOrder lets a stopped offset day lot leave by its own order
	// while its partners keep their exposure. The caller sets it only with the
	// active (not risk-reducing) program; otherwise the pair closes together.
	OffsetExitByOrder bool
}

// PortfolioDayLeg is one strategy's day-lane intent: its program slot names
// its order identities and its Risk request carries the Context limits.
type PortfolioDayLeg struct {
	Slot int
	Risk paperrisk.TMFPortfolioRequest
}

type PortfolioDayOpen struct {
	TradingDate         string
	Calendar            *tradingcalendar.Calendar
	Legs                []PortfolioDayLeg
	ObservationSHA256   string
	MaximumDayContracts int
}

// PortfolioLegResult is one strategy's outcome. State is virtual, filled,
// submitted, cancelled, rejected, held, closed_today, already_attempted or
// not_attempted.
type PortfolioLegResult struct {
	Slot            int
	StrategyID      string
	StrategyVersion string
	Side            multidaypaper.Side
	State           string
	ClientOrderID   string
	RiskDecision    *paperrisk.Decision
}

type PortfolioDayOpenResult struct {
	Runtime PortfolioRuntimeResult
	Legs    []PortfolioLegResult
}

type PortfolioPollResult struct {
	Decision multidaypaper.PollDecision
	Runtime  PortfolioRuntimeResult
}

func NewPortfolioRuntime(caller *PortfolioCaller) (*PortfolioRuntime, error) {
	if caller == nil || caller.config.Store == nil || caller.config.Broker == nil {
		return nil, ErrInvalidRequest
	}
	return &PortfolioRuntime{caller: caller}, nil
}

func (r *PortfolioRuntime) Open(ctx context.Context, input PortfolioOpenCommand) (PortfolioRuntimeResult, error) {
	if r == nil {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	if err := validatePortfolioOpenAt(input, r.caller.config.Now()); err != nil {
		return PortfolioRuntimeResult{}, err
	}
	result, err := r.caller.Execute(ctx, input.ClientOrderID, "", input.Risk)
	observed := runtimeResult(result.State, result.Ledger, false)
	if result.Decision.ReasonCode() != "" {
		observed.RiskDecision = &result.Decision
	}
	return observed, r.entryNotAttempted(ctx, input.ClientOrderID, err)
}

// RehearseOpen stops at the immutable Broker authorization boundary. It proves
// account, Risk, ledger, and restart bindings without creating an order.
// OpenDay opens every strategy's day lot with the fewest Broker orders: lots
// whose sides offset are recorded virtually at the bound opening observation,
// and only the net remainder is sent, one one-contract order at a time. A
// retried open never re-enters a strategy that holds, closed, or already sent
// an order today, and resumes only its own pending order.
func (r *PortfolioRuntime) OpenDay(ctx context.Context, input PortfolioDayOpen) (PortfolioDayOpenResult, error) {
	if r == nil {
		return PortfolioDayOpenResult{}, ErrInvalidRequest
	}
	if err := validatePortfolioDayOpen(input, r.caller.config.Now()); err != nil {
		return PortfolioDayOpenResult{}, err
	}
	results := make([]PortfolioLegResult, len(input.Legs))
	for index, leg := range input.Legs {
		results[index] = PortfolioLegResult{Slot: leg.Slot, StrategyID: leg.Risk.Opening.StrategyID, StrategyVersion: leg.Risk.Opening.StrategyVersion, Side: leg.Risk.Opening.Side, State: "not_attempted"}
	}
	ledger, found, err := r.caller.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return PortfolioDayOpenResult{Legs: results}, err
	}
	if !found {
		if ledger, err = r.caller.ReconcileAccount(ctx); err != nil {
			return PortfolioDayOpenResult{Legs: results}, err
		}
	}
	finish := func(ledger opsruntime.PortfolioLedger, err error) (PortfolioDayOpenResult, error) {
		return PortfolioDayOpenResult{Runtime: runtimeResult(dayOpenState(results, ledger), ledger, false), Legs: results}, err
	}
	if ledger.Pending != nil {
		resumed := -1
		for index, leg := range input.Legs {
			if ledger.Pending.PositionEffect == "Open" && ledger.Pending.ClientOrderID == PortfolioDayEntryID(r.caller.config.CycleID, leg.Slot) {
				resumed = index
			}
		}
		if resumed < 0 {
			return finish(ledger, fmt.Errorf("%w: another portfolio order is pending", opsruntime.ErrConflict))
		}
		executed, executeErr := r.caller.Execute(ctx, ledger.Pending.ClientOrderID, "", input.Legs[resumed].Risk)
		results[resumed].State, results[resumed].ClientOrderID = executed.State, ledger.Pending.ClientOrderID
		if executeErr != nil || executed.State == "submitted" || executed.State == "unknown" {
			return finish(executed.Ledger, errorsOrNil(executeErr, executed.State))
		}
		ledger = executed.Ledger
	}
	longs, shorts := []int{}, []int{}
	book := ledger.State.Book()
	for index, leg := range input.Legs {
		opening := leg.Risk.Opening
		switch {
		case results[index].State != "not_attempted":
		case hasDayLot(book, opening.StrategyID, opening.StrategyVersion):
			results[index].State = "held"
		case ledger.State.ClosedToday(opening.StrategyID, opening.StrategyVersion, input.TradingDate):
			results[index].State = "closed_today"
		case r.caller.config.Broker.KnownOrder(PortfolioDayEntryID(r.caller.config.CycleID, leg.Slot)):
			// An earlier attempt reached the Broker and ended without a lot;
			// the identity is never reused for a second order.
			results[index].State = "already_attempted"
		case opening.Side == multidaypaper.Long:
			longs = append(longs, index)
		default:
			shorts = append(shorts, index)
		}
	}
	// Pairs beyond the free day capacity are not opened virtually; they fall
	// through to single orders, where Risk rejects them one by one.
	pairs := min(len(longs), len(shorts), max(0, input.MaximumDayContracts-len(book.Day))/2)
	if pairs > 0 {
		batch, indexes := []paperrisk.TMFPortfolioRequest{}, []int{}
		for pair := 0; pair < pairs; pair++ {
			for _, index := range []int{longs[pair], shorts[pair]} {
				batch, indexes = append(batch, input.Legs[index].Risk), append(indexes, index)
			}
		}
		virtual, virtualErr := r.caller.VirtualOpen(ctx, batch, input.ObservationSHA256)
		for _, index := range indexes {
			results[index].State = virtual.State
			if virtual.Decision.ReasonCode() != "" {
				decision := virtual.Decision
				results[index].RiskDecision = &decision
			}
		}
		if virtualErr != nil {
			for _, index := range indexes {
				results[index].State = "not_attempted"
			}
			if before, flat := r.FlatBrokerOutage(ctx, virtualErr); flat && noLegReachedTheBroker(results, -1) {
				// A virtual pair never reaches the Broker's order book.
				return finish(before, errors.Join(ErrFlatBrokerUnavailable, virtualErr))
			}
			return finish(virtual.Ledger, virtualErr)
		}
		ledger = virtual.Ledger
	}
	remaining := append(longs[pairs:], shorts[pairs:]...)
	for _, index := range remaining {
		leg := input.Legs[index]
		clientOrderID := PortfolioDayEntryID(r.caller.config.CycleID, leg.Slot)
		executed, executeErr := r.caller.Execute(ctx, clientOrderID, "", leg.Risk)
		results[index].State, results[index].ClientOrderID = executed.State, clientOrderID
		if executed.Decision.ReasonCode() != "" {
			decision := executed.Decision
			results[index].RiskDecision = &decision
		}
		if executed.Ledger.Revision != 0 {
			ledger = executed.Ledger
		}
		if notAttempted := r.entryNotAttempted(ctx, clientOrderID, executeErr); errors.Is(notAttempted, ErrFlatBrokerUnavailable) && noLegReachedTheBroker(results, index) {
			// Only when no earlier leg of this call carries an order
			// identity: an order that reached the Broker, even one that ended
			// cancelled, is never reported as "nothing was submitted".
			results[index].State, results[index].ClientOrderID = "not_attempted", ""
			return finish(ledger, notAttempted)
		}
		if executeErr != nil || executed.State == "submitted" || executed.State == "unknown" {
			// A resting or unknown order keeps the single pending slot; later
			// strategies wait rather than risk a second unreconciled order.
			return finish(ledger, errorsOrNil(executeErr, executed.State))
		}
	}
	return finish(ledger, nil)
}

func validatePortfolioDayOpen(input PortfolioDayOpen, now time.Time) error {
	if len(input.Legs) == 0 || len(input.Legs) > multidaypaper.MaximumDayPositions || input.MaximumDayContracts < 1 || !sha256Pattern.MatchString(input.ObservationSHA256) {
		return ErrInvalidRequest
	}
	slots, strategies := map[int]bool{}, map[string]bool{}
	first := input.Legs[0].Risk
	for _, leg := range input.Legs {
		opening := leg.Risk.Opening
		key := opening.StrategyID + "@" + opening.StrategyVersion
		if leg.Slot < 1 || leg.Slot > multidaypaper.MaximumDayPositions || slots[leg.Slot] || strategies[key] || opening.Lane != multidaypaper.DayLane || leg.Risk.Risk.Order.Session != paperrisk.TMFTradingSessionDay || opening.ContractID != first.Opening.ContractID || leg.Risk.Limits != first.Limits || leg.Risk.Limits.MaximumDayContracts != input.MaximumDayContracts {
			return ErrInvalidRequest
		}
		slots[leg.Slot], strategies[key] = true, true
		if err := validatePortfolioOpenAt(PortfolioOpenCommand{ClientOrderID: "day-leg", TradingDate: input.TradingDate, Calendar: input.Calendar, Risk: leg.Risk}, now); err != nil {
			return err
		}
	}
	return nil
}

func noLegReachedTheBroker(results []PortfolioLegResult, except int) bool {
	for index, result := range results {
		if index != except && result.ClientOrderID != "" {
			return false
		}
	}
	return true
}

func hasDayLot(book multidaypaper.Book, strategyID, strategyVersion string) bool {
	_, held := book.DayPositionFor(strategyID, strategyVersion)
	return held
}

func dayOpenState(results []PortfolioLegResult, ledger opsruntime.PortfolioLedger) string {
	if ledger.Pending != nil {
		return "submitted"
	}
	opened, rejected := false, 0
	for _, result := range results {
		switch result.State {
		case "virtual", "filled", "held":
			opened = true
		case "rejected":
			rejected++
		}
	}
	switch {
	case opened:
		return "opened"
	case rejected == len(results):
		return "rejected"
	default:
		return "not_opened"
	}
}

func errorsOrNil(err error, state string) error {
	if err != nil || state != "unknown" {
		return err
	}
	return ErrBrokerStateUnknown
}

func (r *PortfolioRuntime) RehearseOpen(ctx context.Context, input PortfolioOpenCommand) (PortfolioRuntimeResult, error) {
	if r == nil {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	if err := validatePortfolioRehearsal(input); err != nil {
		return PortfolioRuntimeResult{}, err
	}
	evaluated, err := r.caller.Authorize(ctx, input.ClientOrderID, "", input.Risk)
	if err != nil || !evaluated.Decision.Allowed() {
		return runtimeResult("rejected", evaluated.Ledger, false), err
	}
	if r.caller.config.Broker.KnownOrder(input.ClientOrderID) {
		return runtimeResult("unexpected_order", evaluated.Ledger, false), ErrBrokerStateUnknown
	}
	ledger, err := r.caller.AbandonUnsubmitted(ctx)
	if err != nil {
		return runtimeResult("rehearsal_cleanup_failed", ledger, false), err
	}
	return runtimeResult("prepared_no_submit", ledger, false), nil
}

func validatePortfolioRehearsal(input PortfolioOpenCommand) error {
	if input.ClientOrderID == "" || input.Calendar == nil || input.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectOpen {
		return ErrInvalidRequest
	}
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, agentTaipei())
	if err != nil || day.Format(time.DateOnly) != input.TradingDate {
		return ErrInvalidRequest
	}
	_, err = input.Calendar.Window(day, string(input.Risk.Risk.Order.Session))
	if err != nil {
		return ErrInvalidRequest
	}
	return nil
}

func validatePortfolioOpenAt(input PortfolioOpenCommand, now time.Time) error {
	if input.ClientOrderID == "" || input.Calendar == nil || input.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectOpen {
		return ErrInvalidRequest
	}
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, agentTaipei())
	if err != nil || day.Format(time.DateOnly) != input.TradingDate {
		return ErrInvalidRequest
	}
	session := string(input.Risk.Risk.Order.Session)
	window, err := input.Calendar.Window(day, session)
	if err != nil || !window.Contains(now) {
		return ErrInvalidRequest
	}
	if session == string(multidaypaper.NightSession) {
		schedule, scheduleErr := ResolveNightSafetySchedule(*input.Calendar, input.TradingDate)
		if scheduleErr != nil || !now.Before(schedule.PrecheckAt) {
			return ErrRiskRejected
		}
	}
	return nil
}

func ResolveNightSafetySchedule(calendar tradingcalendar.Calendar, tradingDate string) (NightSafetySchedule, error) {
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, agentTaipei())
	if err != nil || day.Format(time.DateOnly) != tradingDate {
		return NightSafetySchedule{}, ErrInvalidRequest
	}
	window, err := calendar.Window(day, "night")
	if err != nil {
		return NightSafetySchedule{}, ErrInvalidRequest
	}
	return NightSafetySchedule{
		PrecheckAt: window.CloseAt.Add(-15 * time.Minute), PrimaryFlattenAt: window.CloseAt.Add(-10 * time.Minute),
		RetryAt: window.CloseAt.Add(-8 * time.Minute), IndependentAt: window.CloseAt.Add(-5 * time.Minute), ZeroExposureAt: window.CloseAt,
	}, nil
}

// Recover resumes the single persisted intent. It does not accept a new Risk
// request and therefore cannot turn recovery into a different trade.
func (r *PortfolioRuntime) Recover(ctx context.Context) (PortfolioRuntimeResult, error) {
	if r == nil {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	ledger, found, err := r.caller.config.Store.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Pending == nil {
		return PortfolioRuntimeResult{}, fmt.Errorf("%w: no pending portfolio order", opsruntime.ErrConflict)
	}
	result, err := r.caller.Execute(ctx, ledger.Pending.ClientOrderID, ledger.Pending.CloseReason, paperrisk.TMFPortfolioRequest{})
	return runtimeResult(result.State, result.Ledger, false), err
}

// Reconcile verifies Broker net exposure against the append-only strategy
// ledger without creating, cancelling, or closing an order.
func (r *PortfolioRuntime) Reconcile(ctx context.Context) (opsruntime.PortfolioLedger, error) {
	if r == nil {
		return opsruntime.PortfolioLedger{}, ErrInvalidRequest
	}
	return r.caller.ReconcileAccount(ctx)
}

// CloseDay cancels or reconciles a pending order first, then flattens every
// day lot: lots on the account's net side close by their own one-contract
// orders, then offset pairs close virtually at the Broker mark. It is the
// shared primary, retry, and failure-safety operation; the multi-day lane is
// never flattened as collateral damage.
func (r *PortfolioRuntime) CloseDay(ctx context.Context, input PortfolioDayClose) (PortfolioRuntimeResult, error) {
	if r == nil || input.Reason != "strategy_exit" && input.Reason != "session_end" && input.Reason != "safety_flatten" {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	ledger, err := r.caller.CancelPending(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	if len(ledger.State.Book().Day) == 0 {
		before := ledger
		ledger, err = r.caller.ReconcileAccount(ctx)
		if err != nil {
			if r.flatOutage(before, err) {
				// Nothing is held and nothing is pending: there is nothing to
				// flatten, and the unanswered read is not a failed close.
				return runtimeResult(FlatBrokerUnavailable, before, false), nil
			}
			return runtimeResult("recovery_required", ledger, false), err
		}
	}
	for attempts := 0; len(ledger.State.Book().Day) > 0; attempts++ {
		if attempts > 2*multidaypaper.MaximumDayPositions {
			return runtimeResult("close_pending", ledger, false), ErrBrokerStateUnknown
		}
		ledger, err = r.retireOneDayStep(ctx, ledger, input.Closes, nil, input.Reason, false)
		if err != nil {
			return runtimeResult("close_pending", ledger, false), err
		}
	}
	return runtimeResult("day_lane_flat", ledger, false), nil
}

// PortfolioDayLotClose retires one strategy's own day lot at its own frozen
// exit. Closes names every held day lot's own close, as for CloseDay, so an
// offset lot can leave with a partner.
type PortfolioDayLotClose struct {
	PositionID        string
	Reason            string
	Closes            map[string]PortfolioLaneClose
	OffsetExitByOrder bool
}

// CloseDayLot retires exactly the named day lot the way a protective stop
// does: on the account's net side by its own order, otherwise by its own
// order when OffsetExitByOrder is set and Risk accepts it, else virtually
// with its offset partner. A pending order is never cancelled here; it is
// left to Status and Reconcile and the shared session close.
func (r *PortfolioRuntime) CloseDayLot(ctx context.Context, input PortfolioDayLotClose) (PortfolioRuntimeResult, error) {
	if r == nil || input.PositionID == "" || input.Reason != "strategy_exit" {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	ledger, found, err := r.caller.config.Store.PortfolioLedger(ctx)
	if err != nil || !found {
		return PortfolioRuntimeResult{}, fmt.Errorf("%w: portfolio ledger unavailable", opsruntime.ErrConflict)
	}
	if ledger.Pending != nil {
		return runtimeResult("recovery_required", ledger, false), fmt.Errorf("%w: portfolio order is pending", opsruntime.ErrConflict)
	}
	// The exit is judged against the account as it is now, never a stale book.
	if ledger, err = r.caller.ReconcileAccount(ctx); err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	if ledger.Pending != nil {
		return runtimeResult("recovery_required", ledger, false), fmt.Errorf("%w: portfolio order is pending", opsruntime.ErrConflict)
	}
	held, ok := ledger.State.Book().Position(input.PositionID)
	if !ok {
		return runtimeResult("not_held", ledger, false), nil
	}
	if held.Lane != multidaypaper.DayLane {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	updated, err := r.retireOneDayStep(ctx, ledger, input.Closes, &held, input.Reason, input.OffsetExitByOrder)
	if err != nil {
		return runtimeResult("close_pending", updated, false), err
	}
	if _, still := updated.State.Book().Position(input.PositionID); still || updated.Pending != nil {
		return runtimeResult("close_pending", updated, false), ErrBrokerStateUnknown
	}
	return runtimeResult("strategy_closed", updated, false), nil
}

// retireOneDayStep removes at least one day lot. When target is nil it picks
// any lot; otherwise it retires that lot. A lot on the account's net side
// closes by its own order. A targeted offset lot (its own stop or limit)
// leaves alone by its own order when offsetByOrder is set and Risk accepts
// the extra account contract, so its partners keep holding under their own
// rules. Otherwise, and always when flattening, an offset lot closes
// virtually with the first partner on the other side; a partner released by
// a targeted lot is recorded as offset_partner_exit.
func (r *PortfolioRuntime) retireOneDayStep(ctx context.Context, ledger opsruntime.PortfolioLedger, closes map[string]PortfolioLaneClose, target *multidaypaper.Position, reason string, offsetByOrder bool) (opsruntime.PortfolioLedger, error) {
	book := ledger.State.Book()
	net := book.NetByContract()
	candidate := target
	if candidate == nil {
		for index := range book.Day {
			if net[book.Day[index].ContractID]*book.Day[index].Exposure() > 0 {
				candidate = &book.Day[index]
				break
			}
		}
	}
	if candidate == nil && len(book.Day) > 0 {
		candidate = &book.Day[0]
	}
	if candidate == nil {
		return ledger, nil
	}
	if net[candidate.ContractID]*candidate.Exposure() > 0 {
		close, ok := closes[candidate.PositionID]
		if !ok || close.ClientOrderID == "" || close.Risk.ClosePositionID != candidate.PositionID || close.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose {
			return ledger, ErrInvalidRequest
		}
		executed, err := r.caller.Execute(ctx, close.ClientOrderID, reason, close.Risk)
		if err != nil {
			return executed.Ledger, err
		}
		if executed.State != "filled" || executed.Ledger.Pending != nil {
			return executed.Ledger, ErrBrokerStateUnknown
		}
		return executed.Ledger, nil
	}
	partner := offsetPartner(book, *candidate)
	if partner == nil || candidate.Lane != multidaypaper.DayLane {
		return ledger, ErrInvalidRequest
	}
	if target != nil && offsetByOrder {
		close, ok := closes[candidate.PositionID]
		if !ok || close.ClientOrderID == "" || close.Risk.ClosePositionID != candidate.PositionID || close.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose {
			return ledger, ErrInvalidRequest
		}
		close.Risk.OffsetExit = true
		executed, err := r.caller.Execute(ctx, close.ClientOrderID, reason, close.Risk)
		switch {
		case err != nil:
			return executed.Ledger, err
		case executed.State == "filled" && executed.Ledger.Pending == nil:
			return executed.Ledger, nil
		case executed.State != "rejected":
			return executed.Ledger, ErrBrokerStateUnknown
		}
		// Risk refused the extra account contract: the stopped lot still
		// leaves now, together with a partner, with no Broker order.
		ledger = executed.Ledger
		book = ledger.State.Book()
		if _, held := book.Position(candidate.PositionID); !held {
			return ledger, ErrBrokerStateUnknown
		}
		partner = offsetPartner(book, *candidate)
		if partner == nil {
			return ledger, ErrBrokerStateUnknown
		}
	}
	partnerReason := reason
	if target != nil {
		partnerReason = "offset_partner_exit"
	}
	return r.caller.VirtualClose(ctx, []string{candidate.PositionID, partner.PositionID}, []string{reason, partnerReason})
}

// offsetPartner returns the first opposite day lot in the same contract.
func offsetPartner(book multidaypaper.Book, lot multidaypaper.Position) *multidaypaper.Position {
	for index := range book.Day {
		other := book.Day[index]
		if other.PositionID != lot.PositionID && other.ContractID == lot.ContractID && other.Side != lot.Side {
			return &book.Day[index]
		}
	}
	return nil
}

// EndSession cancels any unfinished order, closes only the intraday lane, and
// keeps the multi-day lane. A completed day session advances the holding clock;
// a night close never does.
func (r *PortfolioRuntime) EndSession(ctx context.Context, input PortfolioSessionClose) (PortfolioRuntimeResult, error) {
	if r == nil || !validPortfolioSessionClose(input) || input.ClosedAt.After(r.caller.config.Now()) {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	if current, found, err := r.caller.config.Store.PortfolioLedger(ctx); err == nil && found && SessionAlreadyClosed(current, input, r.caller.config.Now()) {
		// The finalize wake repeats every minute until the timer window ends.
		// Once this session's close has been recorded, repeating it within the
		// snapshot heartbeat would only append identical snapshots, so the
		// recorded terminal is returned; the next heartbeat reconciles again.
		return runtimeResult("session_closed", current, false), nil
	}
	ledger, err := r.caller.CancelPending(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	if len(ledger.State.Book().Day) == 0 {
		before := ledger
		ledger, err = r.caller.ReconcileAccount(ctx)
		if err != nil {
			if r.flatOutage(before, err) {
				// The close is not recorded: the finalize wake repeats and
				// records it once the Broker answers.
				return runtimeResult(FlatBrokerUnavailable, before, false), nil
			}
			return runtimeResult("recovery_required", ledger, false), err
		}
	}
	if len(ledger.State.Book().Day) > 0 {
		if len(input.Closes) == 0 {
			return runtimeResult("close_required", ledger, false), ErrInvalidRequest
		}
		closed, closeErr := r.CloseDay(ctx, PortfolioDayClose{Reason: "session_end", Closes: input.Closes})
		if closeErr != nil {
			return closed, closeErr
		}
		ledger, _, err = r.caller.config.Store.PortfolioLedger(ctx)
		if err != nil {
			return runtimeResult("recovery_required", ledger, false), err
		}
	}
	aged := false
	if input.Session == multidaypaper.DaySession {
		day, _ := time.ParseInLocation(time.DateOnly, input.TradingDate, agentTaipei())
		window, _ := input.Calendar.Window(day, string(multidaypaper.DaySession))
		updated, recordErr := r.caller.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
			ReleaseID: r.caller.config.ReleaseID, CycleID: r.caller.config.CycleID, ExpectedRevision: ledger.Revision, Reason: "completed_trading_date", SourceSHA256: r.caller.config.SourceSHA256,
			// The market boundary ages existing lots; the event timestamp records
			// when reconciliation actually completed, including delayed work.
			At: r.caller.config.Now(), TradingDate: input.TradingDate, SessionClosedAt: window.CloseAt,
		})
		if recordErr != nil {
			return runtimeResult("holding_clock_failed", ledger, false), recordErr
		}
		aged = updated.State.LastCountedTradingDate == input.TradingDate && ledger.State.LastCountedTradingDate != input.TradingDate
		ledger = updated
	}
	return runtimeResult("session_closed", ledger, aged), nil
}

// SessionAlreadyClosed reports whether the ledger already holds this day
// session's recorded close: no pending order, a flat day lane, and the day's
// holding clock already counted. The day finalize wake repeats from 13:45 to
// 14:59; once counted, the repeats would only append identical snapshots.
// Night finalize keeps its existing behaviour: each 04:55-04:59 retry performs
// a fresh flat reconciliation while the night observation retains the first
// close's evidence, so it is never "already closed" here. Invalid input is
// never "already closed" either.
func SessionAlreadyClosed(ledger opsruntime.PortfolioLedger, input PortfolioSessionClose, now time.Time) bool {
	if input.Session != multidaypaper.DaySession || !validPortfolioSessionClose(input) || ledger.Revision == 0 || ledger.Pending != nil || len(ledger.State.Book().Day) > 0 {
		return false
	}
	if ledger.State.LastCountedTradingDate == "" || ledger.State.LastCountedTradingDate < input.TradingDate {
		return false
	}
	// Nothing else polls the Broker between the day close and the night open,
	// so the recorded close is reused only within one snapshot heartbeat of the
	// last verified account observation; after that the repeat reconciles with
	// the Broker again, which bounds how long a late divergence goes unseen.
	verified := ledger.State.LastVerifiedAt
	return !verified.IsZero() && !now.Before(verified) && now.Sub(verified) < multidaypaper.VerifiedSnapshotHeartbeat
}

// SessionClosedResult is the result a caller returns when SessionAlreadyClosed
// let it skip the Broker entirely.
func SessionClosedResult(ledger opsruntime.PortfolioLedger) PortfolioRuntimeResult {
	return runtimeResult("session_closed", ledger, false)
}

// PollRisk uses confirmed per-strategy fill prices and current contract marks.
// It can close either lane independently and never asks AI for a stop decision.
func (r *PortfolioRuntime) PollRisk(ctx context.Context, input PortfolioRiskPoll) (PortfolioPollResult, error) {
	if r == nil || input.Calendar == nil {
		return PortfolioPollResult{}, ErrInvalidRequest
	}
	now := r.caller.config.Now()
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, agentTaipei())
	if err != nil || day.Format(time.DateOnly) != input.TradingDate {
		return PortfolioPollResult{}, ErrInvalidRequest
	}
	window, err := input.Calendar.Window(day, string(input.Session))
	if err != nil {
		return PortfolioPollResult{}, ErrInvalidRequest
	}
	ledger, found, err := r.caller.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return PortfolioPollResult{}, err
	}
	if !found {
		ledger, err = r.caller.ReconcileAccount(ctx)
		if err != nil {
			return PortfolioPollResult{}, err
		}
	}
	if ledger.Pending != nil {
		return PortfolioPollResult{Runtime: runtimeResult("recovery_required", ledger, false)}, fmt.Errorf("%w: portfolio order is pending", opsruntime.ErrConflict)
	}
	base := multidaypaper.PollInput{Now: now, Session: input.Session, SessionOpen: window.Contains(now)}
	decision := multidaypaper.EvaluateRiskPoll(ledger.State.Book(), input.LastCheckAt, base)
	if !decision.Due || !base.SessionOpen {
		return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, ledger, false)}, nil
	}
	before := ledger
	if verified := before.State.LastVerifiedAt; flatLedger(before) && !r.caller.accountInDoubt() && !verified.After(now) && !verified.Before(window.OpenAt) && now.Sub(verified) < multidaypaper.VerifiedSnapshotHeartbeat {
		// A flat account has no stop to watch: it is read once per snapshot
		// heartbeat within the session, not every minute. Entries, closes and
		// reconciliations always read the Broker themselves.
		decision.Action = "flat_verified_recently"
		decision.Reasons = []string{"flat_account_verified_within_heartbeat"}
		decision.BlockNewRisk = true
		decision.NextCheckAt = verified.Add(multidaypaper.VerifiedSnapshotHeartbeat)
		return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, before, false)}, nil
	}
	ledger, broker, account, at, err := r.caller.sync(ctx, false)
	if err != nil {
		if r.flatOutage(before, err) {
			// A flat account with no pending order has nothing to protect: a
			// Broker read outage blocks new risk for this minute and the next
			// poll reads again instead of failing the tick closed.
			decision.Action = FlatBrokerUnavailable
			decision.Reasons = []string{"broker_snapshot_unavailable"}
			decision.BlockNewRisk = true
			return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, before, false)}, nil
		}
		return PortfolioPollResult{}, err
	}
	observedNow := r.caller.config.Now()
	if !window.Contains(observedNow) {
		decision = multidaypaper.EvaluateRiskPoll(ledger.State.Book(), input.LastCheckAt, multidaypaper.PollInput{Now: observedNow, Session: input.Session, SessionOpen: false})
		return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, ledger, false)}, nil
	}
	losses, stops, err := ledger.State.Losses(broker.MarkByContract)
	if err != nil {
		return PortfolioPollResult{}, ErrBrokerStateUnknown
	}
	decision = multidaypaper.EvaluateRiskPoll(ledger.State.Book(), input.LastCheckAt, multidaypaper.PollInput{
		Now: observedNow, Session: input.Session, SessionOpen: true, BrokerSnapshotID: account.SnapshotID, BrokerCapturedAt: account.CapturedAt,
		LossSnapshotID: broker.SnapshotID, Reconciled: account.Reconciled, BrokerNetByContract: account.NetByContract,
		LossByPositionTWD: losses, ProtectiveStopByPosition: stops,
	})
	if decision.Action == "reconcile_required" {
		// The observation that demands a reconciliation is evidence even when
		// the account facts did not change: append it when the heartbeat
		// throttle skipped it, then fail closed.
		if !ledger.State.LastVerifiedAt.Equal(at) {
			if recorded, recordErr := r.caller.recordVerifiedAccount(ctx, ledger, account, at); recordErr == nil {
				ledger = recorded
			}
		}
		return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, ledger, false)}, ErrBrokerStateUnknown
	}
	for _, positionID := range decision.ExitPositions {
		held, ok := ledger.State.Book().Position(positionID)
		if !ok {
			// A partner already retired this lot virtually in this poll.
			continue
		}
		reason := "holding_limit"
		if stops[positionID] || losses[positionID] >= held.PlannedLossTWD {
			reason = "protective_stop"
		}
		updated, retireErr := r.retireOneDayOrMultiDay(ctx, ledger, input.CloseByPosition, held, reason, input.OffsetExitByOrder)
		if retireErr != nil {
			return PortfolioPollResult{Decision: decision, Runtime: runtimeResult("close_required", updated, false)}, retireErr
		}
		ledger = updated
	}
	return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, ledger, false)}, nil
}

func (r *PortfolioRuntime) retireOneDayOrMultiDay(ctx context.Context, ledger opsruntime.PortfolioLedger, closes map[string]PortfolioLaneClose, held multidaypaper.Position, reason string, offsetByOrder bool) (opsruntime.PortfolioLedger, error) {
	if held.Lane == multidaypaper.DayLane {
		return r.retireOneDayStep(ctx, ledger, closes, &held, reason, offsetByOrder)
	}
	close, ok := closes[held.PositionID]
	if !ok || close.ClientOrderID == "" || close.Risk.ClosePositionID != held.PositionID || close.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose {
		return ledger, ErrInvalidRequest
	}
	executed, err := r.caller.Execute(ctx, close.ClientOrderID, reason, close.Risk)
	if err != nil || executed.State != "filled" {
		return executed.Ledger, errorsOrState(err)
	}
	return executed.Ledger, nil
}

func errorsOrState(err error) error {
	if err != nil {
		return err
	}
	return ErrBrokerStateUnknown
}

func validPortfolioSessionClose(input PortfolioSessionClose) bool {
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, agentTaipei())
	if err != nil || day.Format(time.DateOnly) != input.TradingDate || input.ClosedAt.IsZero() {
		return false
	}
	local := input.ClosedAt.In(agentTaipei())
	switch input.Session {
	case multidaypaper.DaySession:
		if input.Calendar == nil {
			return false
		}
		window, windowErr := input.Calendar.Window(day, "day")
		return windowErr == nil && local.Format(time.DateOnly) == input.TradingDate && !local.Before(window.CloseAt) && local.Hour() < 15
	case multidaypaper.NightSession:
		if input.Calendar == nil {
			return false
		}
		window, windowErr := input.Calendar.Window(day, "night")
		minutes := local.Hour()*60 + local.Minute()
		return windowErr == nil && window.Contains(input.ClosedAt) && minutes >= 4*60+50 && minutes < 5*60
	default:
		return false
	}
}

// FlatBrokerUnavailable is the state of an operation that was skipped because
// the account is flat and the Broker did not answer (Owner decision
// workspace/decisions/2026-11-12-paper-stage-agent-authority.md, section 5
// rule 1). Nothing was sent, cancelled or recorded; the next due attempt reads
// again. It is never a verified reconciliation.
const FlatBrokerUnavailable = "broker_unavailable_flat"

// ErrFlatBrokerUnavailable is returned by an entry that did not start because
// the account is flat and the Broker did not answer: no order intent exists
// and the Broker has never seen the entry's order identity. The day simply
// has no entry.
var ErrFlatBrokerUnavailable = errors.New("flat account: broker snapshot unavailable, entry not attempted")

// flatLedger is the rule's definition of flat, all three at once: the ledger
// holds no lot in either lane, no order intent is pending, and the last
// verified Broker read showed no position. A verified read never carries an
// active or unknown order (portfolioAccountSnapshot), so that last read was
// zero lots and zero working orders.
func flatLedger(ledger opsruntime.PortfolioLedger) bool {
	if ledger.Revision == 0 || ledger.Pending != nil || len(ledger.State.Book().Positions()) != 0 || ledger.State.LastVerifiedAccount == nil || ledger.State.LastVerifiedAt.IsZero() || !ledger.State.LastVerifiedAccount.Reconciled {
		return false
	}
	for _, net := range ledger.State.LastVerifiedAccount.NetByContract {
		if net != 0 {
			return false
		}
	}
	return true
}

// flatBrokerReadOutage reports whether a sync failed only because the Broker
// snapshot read timed out or lost its connection (including a retry that ran
// out of its budget after such a failure) while the ledger was flat. An
// authentication failure, invalid data, a read that succeeded and disagreed
// with the ledger, or any exposure is never an outage and still fails closed.
func flatBrokerReadOutage(ledger opsruntime.PortfolioLedger, err error) bool {
	var read *brokerSnapshotReadError
	return errors.As(err, &read) && snapshotReadOutage(read.err) && flatLedger(ledger)
}

// flatOutage is flatBrokerReadOutage for an account that is not in doubt. A
// read that answered and disagreed with the ledger, or that failed for a
// reason other than an outage, leaves a doubt record (PortfolioCaller); until
// a read reconciles again, a later outage is not skipped. The stored ledger
// alone cannot say this: a disagreeing read is never written to it.
func (r *PortfolioRuntime) flatOutage(ledger opsruntime.PortfolioLedger, err error) bool {
	return flatBrokerReadOutage(ledger, err) && !r.caller.accountInDoubt()
}

// FlatBrokerOutage reports whether err is a Broker read outage over the
// stored flat ledger, and returns that ledger. Callers that reconcile outside
// the Runtime's own operations use it to skip instead of failing.
func (r *PortfolioRuntime) FlatBrokerOutage(ctx context.Context, err error) (opsruntime.PortfolioLedger, bool) {
	if r == nil || err == nil {
		return opsruntime.PortfolioLedger{}, false
	}
	ledger, found, loadErr := r.caller.config.Store.PortfolioLedger(ctx)
	if loadErr != nil || !found || !r.flatOutage(ledger, err) {
		return opsruntime.PortfolioLedger{}, false
	}
	return ledger, true
}

// entryNotAttempted turns an entry's failure into ErrFlatBrokerUnavailable
// when it is proven that nothing started: the failure is the Broker read that
// precedes Risk, the order intent and the order call (sync is the only source
// of that error), and the stored ledger is still flat with no intent. The
// KnownOrder check is an extra refusal, not the proof: the Broker's local
// order records are cleaned up after a reconciliation. Any other failure is
// returned unchanged.
func (r *PortfolioRuntime) entryNotAttempted(ctx context.Context, clientOrderID string, err error) error {
	if err == nil || clientOrderID == "" || r.caller.config.Broker.KnownOrder(clientOrderID) {
		return err
	}
	if _, flat := r.FlatBrokerOutage(ctx, err); !flat {
		return err
	}
	return errors.Join(ErrFlatBrokerUnavailable, err)
}

func runtimeResult(state string, ledger opsruntime.PortfolioLedger, aged bool) PortfolioRuntimeResult {
	book := ledger.State.Book()
	return PortfolioRuntimeResult{
		State: state, Revision: ledger.Revision, DayLots: len(book.Day), DayLaneFlat: len(book.Day) == 0, MultiDayHeld: len(book.MultiDay) > 0,
		PendingOrder: ledger.Pending != nil, TradingDayAged: aged, LiveEffect: "none",
	}
}
