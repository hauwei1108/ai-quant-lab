package agentpaper

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

var ErrSessionInvalid = errors.New("agent Paper session invalid")

// Executor is the only exposure-bearing port. Its concrete AWS adapter must
// perform Risk, record submission intent, use Broker Tool, Status and
// reconciliation; Session itself has no Broker or credential access.
type Executor interface {
	Open(context.Context, Decision) (fillCount int, err error)
	Close(context.Context, string) (fillCount int, err error)
	CancelPending(context.Context, string) error
	HasPosition(context.Context) (bool, error)
	LossExceeded(context.Context, float64) (bool, error)
	Reconcile(context.Context) (flat bool, err error)
	ObservedFillCount() int
}

type ReviewSource interface {
	Decision(context.Context, time.Time) (Decision, error)
}

type SessionClock interface {
	Now() time.Time
	Wait(context.Context, time.Time) error
}

type SessionObserver interface {
	Record(context.Context, string, map[string]any, time.Time) error
}

type SessionDependencies struct {
	Executor Executor
	Review   ReviewSource
	Clock    SessionClock
	Observer SessionObserver
}

type SessionRequest struct {
	Premarket          Decision
	OpenAt             time.Time
	ReviewAt           time.Time
	CloseAt            time.Time
	PollInterval       time.Duration
	IntradayAdviceOnly bool `json:"intraday_advice_only"`
	ExecutionSession   string
	Calendar           *tradingcalendar.Calendar
}

type SessionResult struct {
	TradingDate       string `json:"trading_date"`
	IntradayRechecked bool   `json:"intraday_rechecked"`
	EndOfDayFlat      bool   `json:"end_of_day_flat"`
	Reconciled        bool   `json:"reconciled"`
	FillCount         int    `json:"fill_count"`
	ExitReason        string `json:"exit_reason"`
	AdviceObserved    bool   `json:"advice_observed"`
	AdviceRecorded    bool   `json:"advice_recorded"`
}

type Session struct{ dependencies SessionDependencies }

func NewSession(dependencies SessionDependencies) (*Session, error) {
	if dependencies.Executor == nil || dependencies.Review == nil || dependencies.Clock == nil || dependencies.Observer == nil {
		return nil, ErrSessionInvalid
	}
	return &Session{dependencies: dependencies}, nil
}

func (s *Session) Run(ctx context.Context, request SessionRequest) (result SessionResult, runErr error) {
	if ctx == nil || s == nil || s.dependencies.Executor == nil || s.dependencies.Review == nil || s.dependencies.Clock == nil || s.dependencies.Observer == nil || request.Premarket.Phase != PhasePremarket || request.Premarket.Action != ActionCash && request.Premarket.Action != ActionEnter || request.OpenAt.IsZero() || request.ReviewAt.IsZero() || request.CloseAt.IsZero() || request.PollInterval <= 0 || request.PollInterval > time.Minute || !request.OpenAt.Before(request.ReviewAt) || !request.ReviewAt.Before(request.CloseAt) || !validSessionTimes(request) {
		return result, ErrSessionInvalid
	}
	result.TradingDate = request.Premarket.TradingDate
	exitReason := "end_of_day"
	if err := s.waitUntil(ctx, request.OpenAt, request.PollInterval); err != nil {
		return s.reconcile(ctx, result, "opening_observation_unavailable", err)
	}
	if nightEntryExpired(request, s.dependencies.Clock.Now()) {
		return s.flattenAndReconcile(ctx, result, "entry_window_expired", ErrSessionInvalid)
	}
	if err := s.dependencies.Observer.Record(ctx, "opening_window_reached", map[string]any{"premarket_action": request.Premarket.Action}, s.dependencies.Clock.Now()); err != nil {
		if request.ExecutionSession == "night" {
			return s.flattenAndReconcile(ctx, result, "opening_observation_unavailable", err)
		}
		return s.reconcile(ctx, result, "opening_observation_unavailable", err)
	}
	if nightEntryExpired(request, s.dependencies.Clock.Now()) {
		return s.flattenAndReconcile(ctx, result, "entry_window_expired", ErrSessionInvalid)
	}
	if request.Premarket.Action == ActionEnter {
		fills, err := s.dependencies.Executor.Open(ctx, request.Premarket)
		if err != nil {
			return s.reconcile(ctx, result, "premarket_open_failed", err)
		}
		result.FillCount += fills
	}
	stopped, protectiveFills, err := s.waitWithProtectiveStop(ctx, request.ReviewAt, request.Premarket.Limits.MaximumPlannedLossTWD, request.PollInterval)
	result.FillCount += protectiveFills
	if err != nil {
		return s.flattenAndReconcile(ctx, result, "intraday_recheck_unavailable", err)
	}
	if stopped {
		exitReason = "protective_stop"
	}
	review, reviewErr := s.dependencies.Review.Decision(ctx, request.ReviewAt)
	hasPosition, positionErr := s.dependencies.Executor.HasPosition(ctx)
	if positionErr != nil {
		return s.flattenAndReconcile(ctx, result, "position_unknown", positionErr)
	}
	if request.IntradayAdviceOnly {
		checker, ok := s.dependencies.Executor.(interface {
			IntradayCheck(context.Context, Decision) error
		})
		if !ok {
			return s.flattenAndReconcile(ctx, result, "intraday_check_unavailable", ErrSessionInvalid)
		}
		if err := checker.IntradayCheck(ctx, request.Premarket); err != nil {
			return s.flattenAndReconcile(ctx, result, "intraday_check_failed", err)
		}
		result.IntradayRechecked = true
		if err := s.dependencies.Observer.Record(ctx, "intraday_safety_checked", map[string]any{"decision_owner": "runtime", "has_position": hasPosition}, s.dependencies.Clock.Now()); err != nil {
			return s.flattenAndReconcile(ctx, result, "intraday_evidence_unavailable", err)
		}
		advice := map[string]any{"status": "unavailable", "position_effect": "none"}
		if reviewErr == nil && review.Origin != "fallback" && validIntradayReview(review, request.Premarket) && (review.Action != ActionHold || review.Strategy == request.Premarket.Strategy) {
			result.AdviceObserved = true
			advice["status"], advice["action"], advice["issued_at"], advice["rationale"] = "observed", review.Action, review.IssuedAt, review.Rationale
			advice["input_sha256"] = review.Binding.InputSnapshotSHA256
		}
		// Advice is not an execution decision. A missing proposal or a failure
		// to record it cannot change the frozen exit; the result exposes the gap.
		result.AdviceRecorded = s.dependencies.Observer.Record(ctx, "intraday_advice_observed", advice, s.dependencies.Clock.Now()) == nil
	} else if reviewErr != nil || !validIntradayReview(review, request.Premarket) {
		if cancelErr := s.dependencies.Executor.CancelPending(context.WithoutCancel(ctx), "intraday_recheck_unavailable"); cancelErr != nil {
			return s.flattenAndReconcile(ctx, result, "intraday_recheck_unavailable", cancelErr)
		}
		hasPosition, positionErr = s.dependencies.Executor.HasPosition(ctx)
		if positionErr != nil {
			return s.flattenAndReconcile(ctx, result, "position_unknown", positionErr)
		}
		if hasPosition {
			fills, closeErr := s.dependencies.Executor.Close(context.WithoutCancel(ctx), "intraday_recheck_unavailable")
			result.FillCount += fills
			if closeErr != nil {
				return s.reconcile(context.WithoutCancel(ctx), result, "intraday_recheck_unavailable", closeErr)
			}
		}
		exitReason = "intraday_recheck_unavailable"
	} else {
		result.IntradayRechecked = true
		if err := s.dependencies.Observer.Record(ctx, "intraday_decision_applied", map[string]any{"action": review.Action}, s.dependencies.Clock.Now()); err != nil {
			return s.flattenAndReconcile(ctx, result, "intraday_evidence_unavailable", err)
		}
		switch review.Action {
		case ActionHold:
			if review.Strategy.ID != request.Premarket.Strategy.ID || review.Strategy.Version != request.Premarket.Strategy.Version {
				return s.flattenAndReconcile(ctx, result, "intraday_hold_identity_mismatch", ErrSessionInvalid)
			}
			if !hasPosition && !stopped {
				exitReason = "entry_unfilled"
			}
		case ActionFlatten:
			if err := s.dependencies.Executor.CancelPending(ctx, "intraday_flatten"); err != nil {
				return s.flattenAndReconcile(ctx, result, "intraday_flatten_failed", err)
			}
			if hasPosition {
				fills, err := s.dependencies.Executor.Close(ctx, "intraday_flatten")
				result.FillCount += fills
				if err != nil {
					return s.reconcile(ctx, result, "intraday_flatten_failed", err)
				}
			}
			exitReason = "intraday_flatten"
		}
	}
	stoppedAfterReview, protectiveFills, err := s.waitWithProtectiveStop(ctx, request.CloseAt, request.Premarket.Limits.MaximumPlannedLossTWD, request.PollInterval)
	result.FillCount += protectiveFills
	if err != nil {
		return s.flattenAndReconcile(ctx, result, "end_of_day_wait_failed", err)
	}
	if stoppedAfterReview {
		exitReason = "protective_stop"
	}
	if err = s.dependencies.Executor.CancelPending(ctx, "end_of_day"); err != nil {
		return s.flattenAndReconcile(ctx, result, "end_of_day_cancel_failed", err)
	}
	hasPosition, err = s.dependencies.Executor.HasPosition(ctx)
	if err != nil {
		return s.flattenAndReconcile(ctx, result, "end_of_day_position_unknown", err)
	}
	if hasPosition {
		fills, closeErr := s.dependencies.Executor.Close(ctx, "end_of_day")
		result.FillCount += fills
		if closeErr != nil {
			return s.reconcile(ctx, result, "end_of_day_close_failed", closeErr)
		}
	}
	if observed := s.dependencies.Executor.ObservedFillCount(); observed > result.FillCount {
		result.FillCount = observed
	}
	return s.reconcile(ctx, result, exitReason, nil)
}

func nightEntryExpired(request SessionRequest, now time.Time) bool {
	return request.ExecutionSession == "night" && (now.Before(request.OpenAt) || !now.Before(request.OpenAt.Add(time.Minute)) || !now.Before(request.CloseAt))
}

// Night sessions use the versioned exchange calendar, not the wall-clock date
// of the decision. The legacy day path keeps its existing contract.
func validSessionTimes(request SessionRequest) bool {
	switch request.ExecutionSession {
	case "", "day":
		return request.Premarket.TradingDate == request.OpenAt.In(taipeiLocation()).Format(time.DateOnly) && request.Premarket.TradingDate == request.ReviewAt.In(taipeiLocation()).Format(time.DateOnly) && request.Premarket.TradingDate == request.CloseAt.In(taipeiLocation()).Format(time.DateOnly)
	case "night":
		if request.Calendar == nil {
			return false
		}
		day, err := time.ParseInLocation(time.DateOnly, request.Premarket.TradingDate, taipeiLocation())
		if err != nil {
			return false
		}
		window, err := request.Calendar.Window(day, "night")
		return err == nil && window.Contains(request.OpenAt) && window.Contains(request.ReviewAt) && window.Contains(request.CloseAt)
	default:
		return false
	}
}

func (s *Session) waitUntil(ctx context.Context, until time.Time, interval time.Duration) error {
	for s.dependencies.Clock.Now().Before(until) {
		next := s.dependencies.Clock.Now().Add(interval)
		if next.After(until) {
			next = until
		}
		if err := s.dependencies.Clock.Wait(ctx, next); err != nil {
			return err
		}
		hasPosition, err := s.dependencies.Executor.HasPosition(ctx)
		if err != nil || hasPosition {
			return ErrSessionInvalid
		}
	}
	return nil
}

func (s *Session) waitWithProtectiveStop(ctx context.Context, until time.Time, maximumLoss float64, pollInterval time.Duration) (bool, int, error) {
	stopped := false
	fills := 0
	for s.dependencies.Clock.Now().Before(until) {
		next := s.dependencies.Clock.Now().Add(pollInterval)
		if next.After(until) {
			next = until
		}
		if err := s.dependencies.Clock.Wait(ctx, next); err != nil {
			return stopped, fills, err
		}
		hasPosition, err := s.dependencies.Executor.HasPosition(ctx)
		if err != nil {
			return stopped, fills, err
		}
		if !hasPosition {
			continue
		}
		exceeded, err := s.dependencies.Executor.LossExceeded(ctx, maximumLoss)
		if err != nil {
			return stopped, fills, err
		}
		if exceeded {
			closedFills, closeErr := s.dependencies.Executor.Close(context.WithoutCancel(ctx), "protective_stop")
			fills += closedFills
			if closeErr != nil {
				return stopped, fills, closeErr
			}
			stopped = true
		}
	}
	return stopped, fills, nil
}

func validIntradayReview(review, premarket Decision) bool {
	if review.Phase != PhaseIntraday || review.TradingDate != premarket.TradingDate || review.CycleID != premarket.CycleID || review.AutomationID != IntradayAutomationID || review.Limits != premarket.Limits || !review.Simulation || review.LiveEffect != "none" {
		return false
	}
	return review.Action == ActionHold || review.Action == ActionFlatten
}

func (s *Session) flattenAndReconcile(ctx context.Context, result SessionResult, reason string, cause error) (SessionResult, error) {
	if cancelErr := s.dependencies.Executor.CancelPending(context.WithoutCancel(ctx), reason); cancelErr != nil && cause == nil {
		cause = cancelErr
	}
	hasPosition, err := s.dependencies.Executor.HasPosition(ctx)
	if err == nil && hasPosition {
		fills, closeErr := s.dependencies.Executor.Close(context.WithoutCancel(ctx), reason)
		result.FillCount += fills
		if closeErr != nil && cause == nil {
			cause = closeErr
		}
	} else if err != nil && cause == nil {
		cause = err
	}
	return s.reconcile(context.WithoutCancel(ctx), result, reason, cause)
}

func (s *Session) reconcile(ctx context.Context, result SessionResult, reason string, cause error) (SessionResult, error) {
	if observed := s.dependencies.Executor.ObservedFillCount(); observed > result.FillCount {
		result.FillCount = observed
	}
	flat, err := s.dependencies.Executor.Reconcile(ctx)
	result.EndOfDayFlat = flat
	result.Reconciled = err == nil
	result.ExitReason = reason
	if err != nil {
		return result, fmt.Errorf("%w: reconciliation: %v", ErrSessionInvalid, err)
	}
	if !flat {
		return result, fmt.Errorf("%w: final position is not flat", ErrSessionInvalid)
	}
	if cause != nil {
		return result, cause
	}
	return result, nil
}
