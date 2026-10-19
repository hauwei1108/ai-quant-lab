package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"time"
)

// NotifyDeploymentResult retains the existing release-failure SNS effect.
// A fixed independent systemd job does the network work after transaction
// completion; CLI/SSM operations need no fabricated service InvocationID.
func NotifyDeploymentResult(cfg Config, action string, value any, resultErr error) {
	if !recoveryHas([]string{"release", "recover-release", "migrate-daily", "switch-paper", "upgrade-paper"}, action) || cfg.Runner == nil {
		return
	}
	failure := PublicError(resultErr, value)
	if resultErr == nil && failure.Details["cleanup_required"] != true {
		return
	}
	if cfg.Configuration["REGION"] == "" || cfg.Configuration["ALERT_TOPIC"] == "" {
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
	raw, err := json.Marshal(map[string]any{"service": "AI Quant Lab Paper", "component": "release", "action": action, "status": status, "error_code": failure.Code, "outcome": failure.Details, "observed_at": now.Format(time.RFC3339Nano), "transaction_authority": false, "live_effect": "none"})
	if err != nil || len(raw) > 8192 {
		return
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	_, _ = cfg.Runner.Run(ctx, Command{Name: "systemd-run", Args: []string{"--no-block", "--quiet", "--collect", "--unit", "aiql-paper-release-notice-" + nonce, "--property", "Type=oneshot", "--property", "TimeoutStartSec=30s", "/usr/bin/aws", "sns", "publish", "--region", cfg.Configuration["REGION"], "--topic-arn", cfg.Configuration["ALERT_TOPIC"], "--message", string(raw)}, ExtraFiles: []*os.File{}, Timeout: 200 * time.Millisecond})
}
