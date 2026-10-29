package papercontrol

import (
	"context"
	"encoding/json"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Alert consumes the same bounded observation as status/Dashboard. It runs in
// an independent service and has no path back to trading permission.
func (c *Controller) Alert(ctx context.Context, component string) (Outcome, error) {
	return c.Notify(ctx, component, "failed")
}

// Notify records one de-identified alert locally: a JSON file under the host
// state directory, the same line in the journal, and, while the Paper container
// answers, a receipt in Runtime SQLite that keeps the same alert from being
// recorded twice on one trading day. There is no outbound delivery.
func (c *Controller) Notify(ctx context.Context, component, status string) (Outcome, error) {
	if !recoveryHas([]string{"premarket", "intraday", "session", "eod", "review", "market-closed"}, component) || !recoveryHas([]string{"ready", "runtime", "fallback", "safe", "closed", "attention", "failed"}, status) {
		return Outcome{}, fail("notification_component_invalid")
	}
	out := c.outcome("alert", "recorded", "", Binding{})
	u, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "agent-paper-notification.lock"), time.Second)
	if err != nil {
		return out, err
	}
	defer u()
	// The receipt lives in the Paper container. When it cannot answer (the
	// container is down, which is exactly when an alert matters most) the alert
	// is still recorded locally and only the receipt is skipped.
	receipt, receiptErr := c.notificationReceipt(ctx, "check", component, status)
	if receiptErr == nil && receipt["delivered"] == true {
		out.Status = "already_delivered"
		return out, nil
	}
	if receiptErr == nil && receipt["delivered"] != false {
		receiptErr = fail("notification_receipt_invalid")
	}
	observationCtx, cancel := context.WithTimeout(ctx, 25*time.Second)
	observed, observationErr := c.Status(observationCtx)
	cancel()
	message := map[string]any{"service": "AI Quant Lab Paper", "component": component, "status": status, "observed_at": c.now().Format(time.RFC3339Nano), "transaction_authority": false, "live_effect": "none"}
	if observationErr != nil {
		message["observation_error"] = safeReason(observationErr, "observation_unknown")
	} else {
		// An unknown Runtime half keeps its classified reason in the alert.
		if reason, _ := observed["reason"].(string); observed["status"] != "observed" && publicCodePattern.MatchString(reason) {
			message["observation_error"] = reason
		}
		message["control_plane_verified"] = observed["control_plane_verified"]
		message["runtime_started"] = observed["runtime_started"]
		message["full_cycle_completed"] = observed["full_cycle_completed"]
		if sessions, ok := observed["sessions"].(map[string]paperday.PortfolioSessionObservation); ok {
			results := map[string]any{}
			for name, session := range sessions {
				results[name] = map[string]any{"trading_date": session.Evidence.TradingDate, "outcome": session.Outcome, "cash_category": session.Evidence.CashCategory, "decision_reason": session.Evidence.DecisionReason, "full_cycle_completed": session.FullCycleCompleted}
			}
			message["sessions"] = results
		}
	}
	if receiptErr != nil {
		message["receipt"] = safeReason(receiptErr, "notification_receipt_unavailable")
		// Without the receipt the pending files are the only deduplication: one
		// file per Taipei trading day, component and status, so a container that
		// stays down cannot fill the alert directory with the same alert. Every
		// occurrence still reaches the journal.
		if alertPendingToday(c.cfg, component, status, c.now()) {
			if raw, err := json.Marshal(message); err == nil {
				if !alertJournal(ctx, c.cfg, raw) {
					out.Reason = "journal_unavailable"
				}
			}
			out.Status = "recorded_receipt_unavailable"
			if out.Reason == "" {
				out.Reason = "duplicate_pending"
			}
			return out, nil
		}
	}
	_, journal, err := recordAlert(ctx, c.cfg, message)
	if err != nil {
		return out, err
	}
	if !journal {
		out.Reason = "journal_unavailable"
	}
	if receiptErr != nil {
		out.Status = "recorded_receipt_unavailable"
		return out, nil
	}
	_, err = c.notificationReceipt(ctx, "mark", component, status)
	return out, err
}

func (c *Controller) notificationReceipt(ctx context.Context, operation, component, status string) (recoveryObject, error) {
	result, err := c.runtime(ctx, "paper-day", "notification", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--notification-operation", operation, "--notification-component", component, "--notification-status", status)
	if err != nil {
		return nil, err
	}
	// This SQLite-only endpoint emits one object. SDK chatter is not part of
	// its contract; accepting the last of two receipts could hide disagreement.
	var receipt recoveryObject
	if decodeObject(result.Stdout, &receipt) != nil {
		return nil, fail("notification_receipt_invalid")
	}
	if operation == "mark" && receipt["delivered"] != true {
		return nil, fail("notification_receipt_invalid")
	}
	return receipt, nil
}

func (c *Controller) dispatchNotification(component, status string) {
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		return
	}
	if component == "portfolio-tick" {
		component = "session"
	}
	if component == "portfolio-safety" {
		component = "eod"
	}
	if !recoveryHas([]string{"premarket", "intraday", "session", "eod", "review", "market-closed"}, component) {
		return
	}
	ctx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	_, _ = c.cfg.Runner.Run(ctx, Command{Name: "systemd-run", Args: []string{"--no-block", "--quiet", "--collect", "--unit", "aiql-paper-notify-" + invocation + "-" + component + "-" + status, "--property", "Type=oneshot", "--property", "TimeoutStartSec=60s", "/usr/local/bin/aiql-agent-paper", "notify", component, status}, Timeout: 200 * time.Millisecond})
}

func notificationForResult(action string, value any, resultErr error) (string, string) {
	component := map[string]string{"decide-premarket": "premarket", "decide-intraday": "intraday", "trial-decide-premarket": "premarket", "trial-decide-intraday": "intraday", "portfolio-tick": "session", "portfolio-safety": "eod", "trial-run-session": "session", "trial-eod-safety": "eod", "trial-failure-safety": "eod", "daily-review": "review"}[action]
	if component == "" {
		return "", ""
	}
	if resultErr != nil {
		return component, "failed"
	}
	out, ok := value.(Outcome)
	if !ok {
		if row, ok := value.(recoveryObject); ok && action == "daily-review" && row["notification_due"] == true {
			return "review", "attention"
		}
		return "", ""
	}
	if out.Reason == "market_closed" {
		return "market-closed", "closed"
	}
	if out.Status == "decision_accepted" || out.Status == "decision_ready" {
		if out.Reason == "runtime" {
			return component, "runtime"
		}
		if recoveryHas([]string{"fallback", "chooser_unavailable", "selection_rejected", "input_unavailable"}, out.Reason) {
			return component, "fallback"
		}
		return component, "ready"
	}
	if recoveryHas([]string{"safety_verified", "paused_after_single_trial_day", "paused_after_trial_failure_safety"}, out.Status) {
		return "eod", "safe"
	}
	for _, step := range out.Steps {
		if step.Status == "session_closed_observation_pending" {
			return "review", "attention"
		}
		if step.Status == "input_unavailable_cash" || step.Status == "tool_failure_cash" {
			return "session", "failed"
		}
	}
	return "", ""
}
