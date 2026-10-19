package papercontrol

import (
	"context"
	"errors"
)

// PublicError exposes only module-owned classifications and fixed recovery
// facts. It never falls back to an arbitrary command's error text or payload.
func PublicError(err error, value any) *Failure {
	result := &Failure{Code: "host_control_failed", Details: map[string]any{}}
	var failure *Failure
	var unsafe *deploymentUnsafe
	switch {
	case errors.As(err, &failure):
		result.Code = failure.Code
		result.Details = failure.PublicDetails()
	case errors.As(err, &unsafe):
		result.Code = unsafe.code
		result.Details = (&Failure{Details: unsafe.details}).PublicDetails()
	case errors.Is(err, context.DeadlineExceeded):
		result.Code = "control_deadline"
	case errors.Is(err, context.Canceled):
		result.Code = "control_cancelled"
	}
	var facts map[string]any
	switch v := value.(type) {
	case DeploymentResult:
		facts = map[string]any(v)
	case RecoveryResult:
		facts = map[string]any(v)
	case ManualSafeCloseResult:
		facts = map[string]any{"all_lanes_flat": v.AllLanesFlat, "account_flat": v.AccountFlat, "orders_verified": v.OrdersVerified, "consumers_stopped": v.ConsumersStopped, "contexts_retired": v.ContextsRetired}
	}
	for _, key := range []string{"original_restored", "recovery_required", "requires_recovery", "rollback_completed", "restored", "reconciled", "paper_was_active", "resume_required", "committed", "cleanup_required", "all_lanes_flat", "account_flat", "orders_verified", "consumers_stopped", "contexts_retired"} {
		if flag, ok := facts[key].(bool); ok {
			result.Details[key] = flag
		}
	}
	return result
}
