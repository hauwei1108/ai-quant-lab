package papercontrol

import (
	"context"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// NightProbe sends the Broker Tool's single night probe (issue #245): one TMF
// buy at the limit-down price as IOC, only while the simulation account is
// flat with no open order and the market trades well above limit-down, to
// learn whether the simulation service takes a night-session order after
// 20:00. It holds the Paper runtime and safety locks so no Paper tick, close
// or recovery runs beside it, uses its own Context, never retries, and treats
// any answer other than a verified terminal result as a failure.
func (c *Controller) NightProbe(ctx context.Context) (recoveryObject, error) {
	now := c.now()
	evening := now.Weekday() >= time.Monday && now.Weekday() <= time.Friday && now.Hour() >= 20
	early := now.Weekday() >= time.Tuesday && now.Weekday() <= time.Saturday && (now.Hour() < 4 || now.Hour() == 4 && now.Minute() < 30)
	if !evening && !early {
		return nil, fail("night_probe_window_closed")
	}
	for _, name := range []string{"night-probe.lock", "portfolio-runtime.lock", "agent-paper-safety.lock"} {
		unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, name), 0)
		if err != nil {
			return nil, fail("night_probe_busy")
		}
		defer unlock()
	}
	nonce := recoveryNonce()
	if !controlInvocation(nonce) {
		return nil, fail("night_probe_identity_unavailable")
	}
	container := containerWorkspace + "/automation/agent-paper-night-probe-" + nonce[:24] + ".json"
	raw := recoveryCanonical(recoveryObject{"task_id": "agent-paper-night-probe", "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": 15})
	cleanup, err := c.replayFile(c.recovery.containerPath(container), raw)
	if err != nil {
		return nil, err
	}
	defer cleanup()
	id := "night-probe-" + now.In(paperday.Taipei()).Format("200601021504")
	_, value, _, _ := c.paperHostTool(ctx, "broker", "simulation-night-probe", "--context", container, "--client-order-id", id, "--confirm-simulation", "--format", "json")
	data := recoveryMap(value["data"])
	if value == nil || value["status"] != "ok" || value["command"] != "simulation-night-probe" || data["simulation"] != true || data["production_accessed"] != false || data["filled"] != false || !recoveryHas([]string{"cancelled", "rejected"}, recoveryString(data, "state")) {
		details := map[string]any{"client_order_id": id}
		if failure := recoveryMap(value["error"]); failure != nil {
			details["broker_error"] = failure["code"]
		}
		return nil, &Failure{Code: "night_probe_failed", Details: details}
	}
	return recoveryObject{"status": "answered", "client_order_id": id, "checked_at": now.Format(time.RFC3339), "accepted_by_simulation": data["accepted_by_simulation"], "state": data["state"], "cancel_sent": data["cancel_sent"], "first_status": data["first_status"], "simulation": true, "live_effect": "none"}, nil
}
