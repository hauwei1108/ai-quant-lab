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
}

func NewPortfolioRuntime(caller *PortfolioCaller) (*PortfolioRuntime, error) {
	if caller == nil || caller.config.Store == nil || caller.config.Broker == nil {
		return nil, ErrInvalidRequest
	}
	return &PortfolioRuntime{caller: caller}, nil
}

func (r *PortfolioRuntime) Open(ctx context.Context, clientOrderID string, request paperrisk.TMFPortfolioRequest) (PortfolioRuntimeResult, error) {
	if r == nil || request.Risk.Order.PositionEffect != paperrisk.PositionEffectOpen {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	result, err := r.caller.Execute(ctx, clientOrderID, "", request)
	return runtimeResult(result.State, result.Ledger, false), err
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

// EndSession cancels any unfinished order, closes only the intraday lane, and
// keeps the multi-day lane. A completed day session advances the holding clock;
// a night close never does.
func (r *PortfolioRuntime) EndSession(ctx context.Context, input PortfolioSessionClose) (PortfolioRuntimeResult, error) {
	if r == nil || !validPortfolioSessionClose(input) {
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
	}
	if ledger.State.Book().Day != nil {
		if input.ClientOrderID == "" || input.Risk.Risk.Order.PositionEffect != paperrisk.PositionEffectClose || input.Risk.CloseLane != multidaypaper.DayLane {
			return runtimeResult("close_required", ledger, false), ErrInvalidRequest
		}
		executed, executeErr := r.caller.Execute(ctx, input.ClientOrderID, "session_end", input.Risk)
		if executeErr != nil {
			return runtimeResult(executed.State, executed.Ledger, false), executeErr
		}
		ledger = executed.Ledger
		if executed.State != "filled" || ledger.Pending != nil || ledger.State.Book().Day != nil {
			return runtimeResult("close_pending", ledger, false), ErrBrokerStateUnknown
		}
	}
	aged := false
	if input.Session == multidaypaper.DaySession {
		updated, recordErr := r.caller.config.Store.RecordPortfolioLedger(ctx, opsruntime.PortfolioLedgerUpdate{
			ReleaseID: r.caller.config.ReleaseID, ExpectedRevision: ledger.Revision, Reason: "completed_trading_date", SourceSHA256: r.caller.config.SourceSHA256,
			At: input.ClosedAt, TradingDate: input.TradingDate, SessionClosedAt: input.ClosedAt,
		})
		if recordErr != nil {
			return runtimeResult("holding_clock_failed", ledger, false), recordErr
		}
		aged = updated.State.LastCountedTradingDate == input.TradingDate && ledger.State.LastCountedTradingDate != input.TradingDate
		ledger = updated
	}
	return runtimeResult("session_closed", ledger, aged), nil
}

func validPortfolioSessionClose(input PortfolioSessionClose) bool {
	day, err := time.ParseInLocation(time.DateOnly, input.TradingDate, taipei())
	if err != nil || day.Format(time.DateOnly) != input.TradingDate || input.ClosedAt.IsZero() {
		return false
	}
	local := input.ClosedAt.In(taipei())
	switch input.Session {
	case multidaypaper.DaySession:
		return local.Format(time.DateOnly) == input.TradingDate && local.Hour() == 13 && local.Minute() == 45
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
