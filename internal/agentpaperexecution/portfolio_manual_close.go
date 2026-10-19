package agentpaperexecution

import (
	"context"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

// PortfolioManualClose binds closure to the unchanged active Program. The
// builder sees only confirmed lots, including a fill racing cancellation.
// It cannot supply account facts or replace the existing Risk evaluation.
type PortfolioManualClose struct {
	OwnsTask func(string) bool
	CloseFor func(multidaypaper.Position) (PortfolioLaneClose, error)
}

// CloseAll is an explicit manual safety operation. It does not change normal
// day/session closure, strategy exits, holding clocks or any Risk limit.
func (r *PortfolioRuntime) CloseAll(ctx context.Context, input PortfolioManualClose) (PortfolioRuntimeResult, error) {
	if r == nil || ctx == nil || input.OwnsTask == nil || input.CloseFor == nil {
		return PortfolioRuntimeResult{}, ErrInvalidRequest
	}
	ledger, found, err := r.caller.config.Store.PortfolioLedger(ctx)
	if err != nil {
		return PortfolioRuntimeResult{}, err
	}
	if found {
		if ledger.Pending != nil && !input.OwnsTask(ledger.Pending.TaskID) {
			return runtimeResult("recovery_required", ledger, false), ErrInvalidRequest
		}
		for _, position := range ledger.State.Positions {
			if !input.OwnsTask(position.OwnerTaskID) {
				return runtimeResult("recovery_required", ledger, false), ErrInvalidRequest
			}
			if _, err = manualLaneClose(input, position.Risk); err != nil {
				return runtimeResult("recovery_required", ledger, false), err
			}
		}
	}
	// CancelPending resolves only the known intent. It never resumes a prepared
	// opening submission; a concurrent fill is confirmed into the same ledger.
	updated, err := r.caller.CancelPending(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	ledger = updated
	updated, err = r.caller.ReconcileAccount(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	ledger = updated
	if ledger.Pending != nil {
		return runtimeResult("recovery_required", ledger, false), ErrBrokerStateUnknown
	}
	for _, lane := range []multidaypaper.Lane{multidaypaper.DayLane, multidaypaper.MultiDayLane} {
		held := lanePosition(ledger.State.Book(), lane)
		if held == nil {
			continue
		}
		for _, position := range ledger.State.Positions {
			if position.Risk.Lane == lane && !input.OwnsTask(position.OwnerTaskID) {
				return runtimeResult("recovery_required", ledger, false), ErrInvalidRequest
			}
		}
		close, buildErr := manualLaneClose(input, *held)
		if buildErr != nil {
			return runtimeResult("close_required", ledger, false), buildErr
		}
		executed, executeErr := r.caller.Execute(ctx, close.ClientOrderID, "safety_flatten", close.Risk)
		if executeErr != nil {
			// Preserve the last known exposure on a failed Broker observation;
			// a zero-value error payload is not evidence that either lane is flat.
			if latest, exists, readErr := r.caller.config.Store.PortfolioLedger(ctx); readErr == nil && exists {
				ledger = latest
			}
			return runtimeResult("recovery_required", ledger, false), executeErr
		}
		ledger = executed.Ledger
		if executed.State != "filled" || ledger.Pending != nil || lanePosition(ledger.State.Book(), lane) != nil {
			return runtimeResult("close_pending", ledger, false), ErrBrokerStateUnknown
		}
	}
	updated, err = r.caller.ReconcileAccount(ctx)
	if err != nil {
		return runtimeResult("recovery_required", ledger, false), err
	}
	ledger = updated
	if ledger.Pending != nil || ledger.State.Book().Day != nil || ledger.State.Book().MultiDay != nil {
		return runtimeResult("close_pending", ledger, false), ErrBrokerStateUnknown
	}
	return runtimeResult("portfolio_flat", ledger, false), nil
}

func manualLaneClose(input PortfolioManualClose, held multidaypaper.Position) (PortfolioLaneClose, error) {
	close, err := input.CloseFor(held)
	if err != nil {
		return close, err
	}
	order := close.Risk.Risk.Order
	if close.ClientOrderID == "" || close.Risk.CloseLane != held.Lane || order.PositionEffect != paperrisk.PositionEffectClose || order.Quantity != 1 || order.ContractID != held.ContractID {
		return close, ErrInvalidRequest
	}
	return close, nil
}
