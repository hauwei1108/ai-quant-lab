package papercontrol

import (
	"context"
	"time"
)

// NotifyDeploymentResult records a release failure, or a committed release
// whose cleanup is still pending, as a local alert: a de-identified JSON file
// under the host state directory and a journal line. It runs after the
// transaction has completed and never changes its result.
func NotifyDeploymentResult(cfg Config, action string, value any, resultErr error) {
	if !recoveryHas([]string{"release", "recover-release", "migrate-daily", "switch-paper", "upgrade-paper"}, action) {
		return
	}
	failure := PublicError(resultErr, value)
	if resultErr == nil && failure.Details["cleanup_required"] != true {
		return
	}
	status := "failed"
	if resultErr == nil {
		status = "committed_cleanup_pending"
		failure.Code = "deployment_cleanup_pending"
	}
	now := time.Now()
	if cfg.Now != nil {
		now = cfg.Now()
	}
	message := map[string]any{"service": "AI Quant Lab Paper", "component": "release", "action": action, "status": status, "error_code": failure.Code, "outcome": failure.Details, "observed_at": now.Format(time.RFC3339Nano), "transaction_authority": false, "live_effect": "none"}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	_, _, _ = recordAlert(ctx, cfg, message)
}
