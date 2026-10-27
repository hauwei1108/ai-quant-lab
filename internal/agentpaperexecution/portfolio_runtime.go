package agentpaperexecution

import (
	"context"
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
	Session       multidaypaper.Session
	TradingDate   string
	ClosedAt      time.Time
	ClientOrderID string
	Risk          paperrisk.TMFPortfolioRequest
	Calendar      *tradingcalendar.Calendar
}

type PortfolioRuntimeResult struct {
	State          string
	Revision       uint64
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

type PortfolioDayClose struct {
	ClientOrderID string
	Reason        string
	Risk          paperrisk.TMFPortfolioRequest
}

type PortfolioRiskPoll struct {
	Session     multidaypaper.Session
	TradingDate string
	Calendar    *tradingcalendar.Calendar
	LastCheckAt time.Time
	CloseByLane map[multidaypaper.Lane]PortfolioLaneClose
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
	return observed, err
}

// RehearseOpen stops at the immutable Broker authorization boundary. It proves
// account, Risk, ledger, and restart bindings without creating an order.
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

// CloseDayLane cancels or reconciles a pending order first, then flattens only
// the short-horizon lane. It is the shared primary, retry, and failure-safety
// operation; the multi-day lane is never flattened as collateral damage.
func (r *PortfolioRuntime) CloseDayLane(ctx context.Context, input PortfolioDayClose) (PortfolioRuntimeResult, error) {
	if r == nil || input.ClientOrderID == "" || input.Reason != "strategy_exit" && input.Reason != "session_end" && input.Reason != "safety_flatten" || input.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose || input.Risk.CloseLane != multidaypaper.DayLane {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	ledger, err := r.caller.CancelPending(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	if ledger.State.Book().Day == nil {
		ledger, err = r.caller.ReconcileAccount(ctx)
		if err != nil {
			return runtimeResult("recovery_required", ledger, false), err
		}
		if ledger.State.Book().Day == nil {
			return runtimeResult("day_lane_flat", ledger, false), nil
		}
	}
	executed, err := r.caller.Execute(ctx, input.ClientOrderID, input.Reason, input.Risk)
	if err != nil {
		return runtimeResult(executed.State, executed.Ledger, false), err
	}
	if executed.State != "filled" || executed.Ledger.Pending != nil || executed.Ledger.State.Book().Day != nil {
		return runtimeResult("close_pending", executed.Ledger, false), ErrBrokerStateUnknown
	}
	return runtimeResult("day_lane_flat", executed.Ledger, false), nil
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
	if ledger.State.Book().Day == nil {
		ledger, err = r.caller.ReconcileAccount(ctx)
		if err != nil {
			return runtimeResult("recovery_required", ledger, false), err
		}
	}
	if ledger.State.Book().Day != nil {
		if input.ClientOrderID == "" || input.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose || input.Risk.CloseLane != multidaypaper.DayLane {
			return runtimeResult("close_required", ledger, false), ErrInvalidRequest
		}
		closed, closeErr := r.CloseDayLane(ctx, PortfolioDayClose{ClientOrderID: input.ClientOrderID, Reason: "session_end", Risk: input.Risk})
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
	if input.Session != multidaypaper.DaySession || !validPortfolioSessionClose(input) || ledger.Revision == 0 || ledger.Pending != nil || ledger.State.Book().Day != nil {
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
	ledger, broker, account, at, err := r.caller.sync(ctx, false)
	if err != nil {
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
		LossByLaneTWD: losses, ProtectiveStopByLane: stops,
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
	for _, lane := range decision.ExitLanes {
		close, ok := input.CloseByLane[lane]
		if !ok || close.ClientOrderID == "" || close.Risk.CloseLane != lane || close.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose {
			return PortfolioPollResult{Decision: decision, Runtime: runtimeResult("close_required", ledger, false)}, ErrInvalidRequest
		}
		reason := "holding_limit"
		if stops[lane] || losses[lane] >= lanePosition(ledger.State.Book(), lane).PlannedLossTWD {
			reason = "protective_stop"
		}
		executed, executeErr := r.caller.Execute(ctx, close.ClientOrderID, reason, close.Risk)
		if executeErr != nil || executed.State != "filled" {
			return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(executed.State, executed.Ledger, false)}, errorsOrState(executeErr)
		}
		ledger = executed.Ledger
	}
	return PortfolioPollResult{Decision: decision, Runtime: runtimeResult(decision.Action, ledger, false)}, nil
}

func lanePosition(book multidaypaper.Book, lane multidaypaper.Lane) *multidaypaper.Position {
	if lane == multidaypaper.DayLane {
		return book.Day
	}
	return book.MultiDay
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

func runtimeResult(state string, ledger opsruntime.PortfolioLedger, aged bool) PortfolioRuntimeResult {
	book := ledger.State.Book()
	return PortfolioRuntimeResult{
		State: state, Revision: ledger.Revision, DayLaneFlat: book.Day == nil, MultiDayHeld: book.MultiDay != nil,
		PendingOrder: ledger.Pending != nil, TradingDayAged: aged, LiveEffect: "none",
	}
}
