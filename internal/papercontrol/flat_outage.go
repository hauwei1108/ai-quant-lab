package papercontrol

import (
	"context"
	"time"
)

// flatBrokerUnavailable is the Runtime's answer when the account is flat (no
// lot, no pending order, last verified Broker read empty) and the Broker did
// not answer (Owner decision
// workspace/decisions/2026-11-12-paper-stage-agent-authority.md, section 5
// rule 1). The step is skipped and tried again at its next due time; it is
// never a verified reconciliation, a recorded close or a reason to lock.
const flatBrokerUnavailable = "broker_unavailable_flat"

// flatOutage reports whether a Runtime answer is that skip.
func flatOutage(value recoveryObject) bool {
	return value["status"] == flatBrokerUnavailable && value["day_lane_flat"] == true && value["multi_day_held"] == false && value["pending_order"] == false && value["simulation"] == true && value["live_effect"] == "none"
}

// noteFlatOutage records the skip: one control event every time, and one
// pending alert per step per Taipei day. A sink failure changes nothing.
func (c *Controller) noteFlatOutage(ctx context.Context, step string) {
	defer func() { _ = recover() }()
	if !alertToken.MatchString(step) {
		step = "step"
	}
	c.recovery.emit("portfolio.broker", flatBrokerUnavailable, 0, map[string]any{"step": step, "skipped": true})
	now, status := c.now(), "flat-"+step
	if alertPendingToday(c.cfg, "broker", status, now) {
		return
	}
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 3*time.Second)
	defer cancel()
	_, _, _ = recordAlert(ctx, c.cfg, map[string]any{
		"service": "AI Quant Lab Paper", "component": "broker", "status": status, "severity": "attention", "category": "external",
		"error_code": flatBrokerUnavailable, "step": step, "outcome": map[string]any{"skipped": true, "locked": false, "position": "flat"},
		"observed_at": now.Format(time.RFC3339Nano), "transaction_authority": false, "live_effect": "none",
	})
}
