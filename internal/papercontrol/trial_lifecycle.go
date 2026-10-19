package papercontrol

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func (c *Controller) TrialSession(ctx context.Context) (out Outcome, resultErr error) {
	if c == nil || ctx == nil {
		return out, fail("trial_arguments_invalid")
	}
	out = c.outcome("trial-run-session", "failed", "", Binding{})
	scope, err := c.trialScope()
	if err != nil {
		return out, err
	}
	out.Binding = scope.binding()
	out.TradingDate, out.Session = scope.context.TrialDate, "day"
	if reason := c.trialTime(scope); reason != "" {
		out.Status, out.Reason = "skipped", reason
		return out, nil
	}
	if err = c.loadTrialPlan(&scope); err != nil {
		return out, err
	}
	directive, err := scope.plan.Resolve(paperday.ActionSession, c.now())
	if err != nil {
		out.Status, out.Reason = "skipped", "not_due"
		if !directive.DeadlineAt.IsZero() && c.now().After(directive.DeadlineAt) {
			out.Reason = "deadline"
		}
		return out, nil
	}
	if recoveryExists(c.recovery.gate) {
		return out, fail("recovery_gate_present")
	}
	control, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "control.lock"), 10*time.Second)
	if err != nil {
		return out, err
	}
	defer control()
	producer, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 10*time.Second)
	if err != nil {
		return out, err
	}
	defer producer()
	// The session producer is serialized, but Safety never waits on these locks.
	if err = c.trialGuard(ctx, scope, "session", directive.DeadlineAt.Add(time.Nanosecond)); err != nil {
		return out, err
	}
	market, err := c.trialRuntimePlan(ctx, scope, "trading-day")
	if err != nil {
		return out, err
	}
	if market == "closed" {
		out.Status, out.Reason = "skipped", "market_closed"
		return out, nil
	}
	premarket := filepath.Join(scope.inbox, scope.context.TrialDate, "premarket.json")
	if _, err = c.acceptTrialDecision(ctx, scope, "premarket", premarket); err != nil {
		return out, err
	}
	if err = c.trialGuard(ctx, scope, "session", directive.DeadlineAt.Add(time.Nanosecond)); err != nil {
		return out, err
	}
	timers, err := scope.plan.Timers()
	if err != nil {
		return out, err
	}
	var timeout time.Duration
	for _, timer := range timers {
		if timer.Action == paperday.ActionSession {
			timeout = time.Duration(timer.TimeoutSeconds) * time.Second
		}
	}
	if timeout <= 0 || timeout > 8*time.Hour {
		return out, fail("trial_session_timeout_invalid")
	}
	if remaining := scope.context.ExpiresAt.Sub(c.now()); remaining < timeout {
		timeout = remaining
	}
	if timeout <= 0 {
		return out, fail("trial_context_expired")
	}
	prefix := "/opt/aiql/workspace/automation/" + trialInboxName + "/" + scope.context.TrialDate + "/"
	args := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "session", "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", trialContextContainer, "--decision", prefix + "premarket.json", "--input-snapshot", prefix + "premarket.input.json", "--intraday-decision", prefix + "intraday.json", "--intraday-input-snapshot", prefix + "intraday.input.json"}
	admission := directive.DeadlineAt.Add(time.Nanosecond)
	if scope.context.ExpiresAt.Before(admission) {
		admission = scope.context.ExpiresAt
	}
	result, err := c.runTrackedRuntime(ctx, "trial-session", Command{Name: "docker", Args: args, Timeout: timeout, AdmissionDeadline: admission})
	var response struct {
		Session    agentpaper.SessionResult `json:"session"`
		Simulation *bool                    `json:"simulation"`
		LiveEffect string                   `json:"live_effect"`
	}
	if err != nil || result.ExitCode != 0 || DecodeLastObject(result.Stdout, &response) != nil || response.Simulation == nil || !*response.Simulation || response.LiveEffect != "none" || response.Session.TradingDate != scope.context.TrialDate || !response.Session.EndOfDayFlat || !response.Session.Reconciled || !response.Session.IntradayRechecked {
		_ = c.markUnsafe()
		_ = c.Pause(context.WithoutCancel(ctx), true)
		return out, fail("trial_session_unverified")
	}
	out.Status = "session_completed"
	if response.Session.FillCount == 0 {
		out.Status = "session_cash"
	}
	out.ObservedAt = c.now()
	return out, nil
}

type trialContextSnapshot struct {
	path string
	raw  []byte
	info os.FileInfo
}

func (c *Controller) trialContextsSnapshot() ([]trialContextSnapshot, error) {
	values := []trialContextSnapshot{}
	for _, path := range c.trialContextPaths() {
		info, err := os.Lstat(path)
		if os.IsNotExist(err) {
			values = append(values, trialContextSnapshot{path: path})
			continue
		}
		if err != nil || !info.Mode().IsRegular() {
			return nil, fail("trial_context_owner_unknown")
		}
		raw, err := readBounded(path, 32*1024)
		if err != nil {
			return nil, err
		}
		if _, err = decodeTrialHeader(raw); err != nil {
			return nil, err
		}
		values = append(values, trialContextSnapshot{path: path, raw: raw, info: info})
	}
	var expected []byte
	for _, value := range values {
		if value.info != nil {
			if expected != nil && !bytes.Equal(expected, value.raw) {
				return nil, fail("trial_context_mirror_mismatch")
			}
			expected = value.raw
		}
	}
	return values, nil
}

func (c *Controller) trialConsumersIdle(ctx context.Context, self string) error {
	names := []string{"aiql-qualified-paper-trial-decision-premarket.service", "aiql-qualified-paper-trial-decision-intraday.service", "aiql-qualified-paper-trial-session.service", "aiql-qualified-paper-trial-eod.service", "aiql-qualified-paper-trial-failure-safety.service"}
	units, err := c.recovery.units(ctx, names)
	if err != nil {
		return err
	}
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	for name, unit := range units {
		if unit["LoadState"] == "not-found" {
			continue
		}
		if unit["LoadState"] != "loaded" {
			return fail("trial_consumer_active")
		}
		// A oneshot remains activating with its start Job while this very
		// invocation is executing. Only the already-safe caller may exempt
		// itself; deactivating or a different invocation is never exempted.
		if name == self && controlInvocation(invocation) && unit["InvocationID"] == invocation && (unit["ActiveState"] == "active" || unit["ActiveState"] == "activating") {
			continue
		}
		if unit["Job"] != "" && unit["Job"] != "0" || unit["ActiveState"] != "inactive" && unit["ActiveState"] != "failed" {
			return fail("trial_consumer_active")
		}
	}
	return nil
}

func (c *Controller) retireTrialContexts(ctx context.Context, before []trialContextSnapshot, self string, beforeDelete func() error) error {
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "control.lock"), 10*time.Second)
	if err != nil {
		return fail("trial_control_busy")
	}
	defer unlock()
	if err = c.trialConsumersIdle(ctx, self); err != nil {
		return err
	}
	for _, value := range before {
		info, err := os.Lstat(value.path)
		if value.info == nil {
			if !os.IsNotExist(err) {
				return fail("trial_context_changed")
			}
			continue
		}
		if err != nil || !os.SameFile(info, value.info) || !info.Mode().IsRegular() {
			return fail("trial_context_changed")
		}
		raw, err := readBounded(value.path, 32*1024)
		if err != nil || !bytes.Equal(raw, value.raw) {
			return fail("trial_context_changed")
		}
	}
	if beforeDelete != nil {
		if err = beforeDelete(); err != nil {
			return err
		}
	}
	if recoveryExists(c.recovery.gate) {
		return fail("recovery_gate_present")
	}
	for _, value := range before {
		if value.info != nil {
			if err = os.Remove(value.path); err != nil {
				return fail("trial_context_remove_failed")
			}
		}
	}
	return nil
}

// TrialDeactivate never invents a flat proof or sends an order. An active or
// previously tradable context is retained until a separate safety proves it.
func (c *Controller) TrialDeactivate(ctx context.Context) (Outcome, error) {
	if c == nil || ctx == nil {
		return Outcome{}, fail("trial_arguments_invalid")
	}
	out := c.outcome("trial-deactivate", "paused_context_retained", "safety_unknown", Binding{})
	// Disabling timers cannot revoke a session already waiting to enter.
	// The same Broker entry Gate must be visible before the schedule changes.
	owned, gateErr := c.beginSafetyGate()
	before, snapshotErr := c.trialContextsSnapshot()
	if err := c.Pause(ctx, true); err != nil {
		return out, err
	}
	if gateErr != nil {
		return out, gateErr
	}
	if snapshotErr != nil {
		return out, snapshotErr
	}
	future := true
	for _, value := range before {
		if value.info != nil {
			header, err := decodeTrialHeader(value.raw)
			if err != nil || !c.now().Before(header.NotBefore) {
				future = false
			}
		}
	}
	if !future {
		return out, nil
	}
	if err := c.retireTrialContexts(ctx, before, "", func() error { return c.finishSafetyGate(ctx, owned) }); err != nil {
		return out, err
	}
	out.Status, out.Reason = "paused", "context_removed"
	return out, nil
}

// TrialSafety uses the retained risk-reducing Runtime path even when the Trial
// Context is expired or missing. Context/transport deletion is a later step.
func (c *Controller) TrialSafety(ctx context.Context, failure bool) (Outcome, error) {
	if c == nil || ctx == nil {
		return Outcome{}, fail("trial_arguments_invalid")
	}
	action, self := "trial-eod-safety", "aiql-qualified-paper-trial-eod.service"
	if failure {
		action, self = "trial-failure-safety", "aiql-qualified-paper-trial-failure-safety.service"
	}
	out := c.outcome(action, "safety_pending", "", Binding{})
	intent, _, pending, intentErr := runtimeCommandObservation(c.runtimeCommandPath())
	if !failure && !pending && intentErr == nil {
		if scope, err := c.trialScope(); err == nil && c.now().Before(scope.context.NotBefore) {
			out.Status, out.Reason = "skipped", "trial_not_before"
			return out, nil
		}
	}
	before, snapshotErr := c.trialContextsSnapshot()
	owned, gateErr := c.beginSafetyGate()
	// A dead Host client does not establish that Docker's exec process stopped.
	// Keep this evidence even if the current Broker snapshot is flat: the old
	// producer must be proved stopped by Recovery before this Context is retired.
	if intentErr != nil {
		gateErr = fail("runtime_command_intent_invalid")
	} else if pending {
		_ = c.markRuntimeUnknown(intent, "service_killed")
		gateErr = fail("runtime_command_terminal_unknown")
	}
	// Setup failure cannot suppress an already available reduce-only Runtime.
	_ = c.ensureSafetyBroker(ctx)
	day := c.now().Format(time.DateOnly)
	prefix := "/opt/aiql/workspace/automation/" + trialInboxName + "/" + day + "/"
	args := []string{"--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", trialContextContainer, "--decision", prefix + "premarket.json", "--intraday-decision", prefix + "intraday.json"}
	if failure {
		args = append(args, "--failure-triggered")
	}
	result, runErr := c.runtime(ctx, "paper-day", "eod-safety", nil, args...)
	pauseErr := c.Pause(context.WithoutCancel(ctx), true)
	var response struct {
		Ready       *bool  `json:"execution_cleanup_ready"`
		TradingDate string `json:"trading_date"`
		WasOpen     *bool  `json:"was_open"`
		Flattened   *bool  `json:"flattened"`
		Reconciled  *bool  `json:"reconciled"`
		Simulation  *bool  `json:"simulation"`
		LiveEffect  string `json:"live_effect"`
	}
	valid := DecodeLastObject(result.Stdout, &response) == nil && response.Ready != nil && *response.Ready && response.TradingDate == day && response.WasOpen != nil && response.Flattened != nil && (!*response.WasOpen || *response.Flattened) && response.Reconciled != nil && *response.Reconciled && response.Simulation != nil && *response.Simulation && response.LiveEffect == "none"
	err := runErr
	if err == nil && !valid {
		err = fail("trial_safety_terminal_unverified")
	}
	if err == nil {
		err = pauseErr
	}
	if err == nil {
		err = gateErr
	}
	if err == nil {
		err = snapshotErr
	}
	if err == nil {
		err = c.retireTrialContexts(context.WithoutCancel(ctx), before, self, func() error {
			// Read service state before taking the short file/producer locks;
			// no Broker or Docker call is made while holding the safety mutex.
			owner, err := trialSnapshotOwner(before)
			if err != nil {
				return err
			}
			producer, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
			if err != nil {
				return fail("safety_producer_in_flight")
			}
			defer producer()
			// The cleanup helper's only external read is systemd; it precedes
			// safety-lock acquisition and all cleanup targets are owner-checked.
			current, err := c.recovery.gateObservation()
			if err != nil || owned == nil || !recoveryGateEqual(owned, current) {
				return fail("safety_gate_changed")
			}
			if err = c.trialExecutionCleanup(ctx, day, owner); err != nil {
				return err
			}
			return c.finishSafetyGate(ctx, owned)
		})
	}
	if err != nil {
		_ = c.markUnsafe()
		out.Reason = safeReason(err, "trial_safety_failed")
		return out, err
	}
	out.Status = "paused_after_single_trial_day"
	if failure {
		out.Status = "paused_after_trial_failure_safety"
	}
	out.TradingDate, out.Session = day, "day"
	if err = c.cleanTrialDay(day); err != nil {
		out.Reason = "transient_cleanup_failed"
		c.recovery.emit("trial.cleanup", "trial_cleanup_failed", 1, nil)
	}
	return out, nil
}

func (c *Controller) cleanTrialDay(day string) error {
	if !recoveryDate.MatchString(day) {
		return fail("trial_cleanup_date_invalid")
	}
	for _, base := range []string{filepath.Join(c.cfg.Root, "paper/workspace/automation", trialInboxName), filepath.Join(c.cfg.Root, "qualified-paper-trial-decisions")} {
		path := filepath.Join(base, day)
		if _, err := os.Lstat(path); os.IsNotExist(err) {
			continue
		}
		root, err := filepath.EvalSymlinks(base)
		if err != nil {
			return fail("trial_cleanup_path_invalid")
		}
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil || resolved != filepath.Join(root, day) || !strings.HasPrefix(resolved, root+string(filepath.Separator)) {
			return fail("trial_cleanup_path_invalid")
		}
		if err = os.RemoveAll(path); err != nil {
			return fail("trial_cleanup_failed")
		}
	}
	return nil
}
