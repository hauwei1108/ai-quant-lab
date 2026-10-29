package papercontrol

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// Execute is the fixed Host command surface. No command accepts shell code,
// a database path, a container identity or arbitrary Runtime arguments.
func (c *Controller) Execute(ctx context.Context, args []string) (any, error) {
	if ctx == nil || len(args) == 0 || len(args) > 10 {
		return nil, fail("control_arguments_invalid")
	}
	action, values := args[0], args[1:]
	for _, value := range values {
		if len(value) > 192*1024 || strings.ContainsAny(value, "\x00\r\n") {
			return nil, fail("control_arguments_invalid")
		}
	}
	count := func(n int) bool { return len(values) == n }
	switch action {
	case "refresh-secrets":
		// Runs from aiql-boot-secrets.service before docker and the Host Broker
		// start, and by the Owner after changing a secret file. It takes no
		// control lock and ignores a Recovery Gate because it only rewrites the
		// tmpfs secret copies, never a Gate, timer or image.
		if count(0) {
			return RefreshSecrets(c.cfg)
		}
	case "portfolio-tick":
		if count(0) {
			return c.Tick(ctx)
		}
	case "decide-premarket", "decide-intraday":
		if count(0) {
			return c.Decide(ctx, strings.TrimPrefix(action, "decide-"))
		}
	case "trial-decide-premarket", "trial-decide-intraday":
		if count(0) {
			return c.TrialDecide(ctx, strings.TrimPrefix(action, "trial-decide-"))
		}
	case "trial-run-session":
		if count(0) {
			return c.TrialSession(ctx)
		}
	case "trial-eod-safety", "trial-failure-safety":
		if count(0) {
			return c.TrialSafety(ctx, action == "trial-failure-safety")
		}
	case "trial-deactivate":
		if count(0) {
			return c.TrialDeactivate(ctx)
		}
	case "cleanup-worker":
		if count(1) {
			return c.CleanupWorker(ctx, values[0])
		}
	case "finish-service":
		if count(2) {
			return c.FinishService(ctx, values[0], values[1])
		}
	case "collect-service":
		if count(2) {
			return c.CollectService(ctx, values[0], values[1])
		}
	case "portfolio-recover":
		if count(1) {
			return c.recovery.Execute(ctx, values[0])
		}
	case "recovery-status":
		if count(0) {
			return c.recovery.Inspect(ctx)
		}
	case "complete-recovery":
		if count(0) {
			return c.recovery.CompleteRecovery(ctx)
		}
	case "replay-entry":
		if count(1) {
			return c.ReplayEntry(ctx, values[0])
		}
	case "recovery-order":
		if count(1) {
			return c.RecoveryOrder(ctx, values[0])
		}
	case "release", "recover-release", "update-selector", "select-strategy":
		if count(1) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			switch action {
			case "release":
				return d.Release(ctx, values[0])
			case "recover-release":
				return d.RecoverRelease(ctx, values[0])
			case "update-selector":
				return d.UpdateSelector(ctx, values[0])
			default:
				return d.SelectStrategy(ctx, values[0])
			}
		}
	case "activate-daily":
		if count(1) || count(2) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			option := ""
			if count(2) {
				option = values[1]
			}
			return d.ActivateDaily(ctx, values[0], option)
		}
	case "review-enable":
		if count(1) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			return d.ReviewEnable(ctx, values[0])
		}
	case "recover-stale-context":
		if count(0) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			return d.RecoverStaleContext(ctx)
		}
	case "status":
		if count(0) {
			return c.Status(ctx)
		}
	case "portfolio-safety":
		if count(0) {
			return c.Safety(ctx)
		}
	case "safe-close":
		if count(0) {
			return c.ManualSafeClose(ctx)
		}
	case "deactivate":
		if count(0) {
			_, gateErr := c.beginSafetyGate()
			err := c.Pause(ctx, false)
			if err == nil {
				err = gateErr
			}
			return c.outcome(action, "paused", "", Binding{}), err
		}
	case "assert-healthy":
		if count(0) {
			image, err := c.assertRuntimeHealthy(ctx)
			return map[string]any{"image_digest": image, "transaction_authority": false, "live_effect": "none"}, err
		}
	case "assert-paused":
		if count(0) {
			return c.validationPaused(ctx)
		}
	case "validation-snapshot":
		if count(0) {
			return c.validationSnapshot(ctx)
		}
	case "install":
		if count(0) {
			return c.installUnits(ctx)
		}
	case "prepare-daily", "migrate-daily", "switch-paper":
		if count(1) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			switch action {
			case "prepare-daily":
				return d.Prepare(ctx, values[0])
			case "migrate-daily":
				return d.Migrate(ctx, values[0])
			default:
				raw, err := base64.RawURLEncoding.DecodeString(values[0])
				if err != nil {
					return nil, fail("paper_switch_request_invalid")
				}
				return d.Switch(ctx, raw)
			}
		}
	case "regime-shadow":
		if count(0) {
			return c.dayObject(ctx, "regime-shadow", "--trading-date", c.now().Format(time.DateOnly))
		}
	case "daily-review":
		if count(0) {
			if _, err := c.programPath(); err != nil {
				return nil, err
			}
			return c.recovery.runtime(ctx, "daily-review")
		}
	case "timeline":
		if count(1) {
			return c.timeline(ctx, values[0])
		}
	case "resume-strategy":
		// Owner-approved lift of a per-strategy auto-suspension (the Owner names
		// the strategy each time; the agent may send it through the allowlist); the Runtime
		// appends the resume record and the next roster can select the
		// strategy again. No Program is needed and nothing else changes.
		if count(2) {
			if !repairIdent.MatchString(values[0]) || !repairIdent.MatchString(values[1]) {
				return nil, fail("control_arguments_invalid")
			}
			r, err := c.runtime(ctx, "paper-portfolio", "resume-strategy", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--strategy-id", values[0], "--strategy-version", values[1])
			if err != nil {
				return nil, err
			}
			var value recoveryObject
			if DecodeLastObject(r.Stdout, &value) != nil {
				return nil, fail("runtime_response_invalid")
			}
			return value, nil
		}
	case "rehearse":
		if count(1) {
			if sha := strings.TrimPrefix(values[0], "portfolio-validation-"); sha != values[0] && recoverySHA.MatchString(sha) {
				return c.capabilityObject(ctx, "rehearse-batch", 25*time.Minute, sha)
			}
			if day := strings.TrimPrefix(values[0], "night-input-"); day != values[0] && recoveryDate.MatchString(day) {
				date, err := time.ParseInLocation(time.DateOnly, day, c.now().Location())
				today := c.now()
				today = time.Date(today.Year(), today.Month(), today.Day(), 0, 0, 0, 0, today.Location())
				if err != nil || date.After(today) || date.Before(today.AddDate(0, 0, -7)) {
					return nil, fail("rehearsal_date_invalid")
				}
				return c.capabilityObject(ctx, "rehearse-night", 10*time.Minute, day)
			}
		}
	case "portfolio-rehearse":
		if count(1) {
			// Like the retired wrapper: exclusive control and a verified
			// safe pause before the isolated rehearsal adapter runs.
			unlock, err := c.recovery.lock(ctx, "control.lock")
			if err != nil {
				return nil, err
			}
			defer unlock()
			if _, err = c.validationPaused(ctx); err != nil {
				return nil, err
			}
			return c.capabilityObject(ctx, "rehearse-portfolio", 15*time.Minute, values[0])
		}
	case "run-model":
		if len(values) >= 6 && len(values) <= 7 {
			_, err := c.capability(ctx, "run-model", 8*time.Minute, values...)
			return c.outcome(action, "completed", "", Binding{}), err
		}
	case "prepare-input":
		if count(1) && (values[0] == "premarket" || values[0] == "intraday") {
			_, err := c.capability(ctx, "prepare-input", 4*time.Minute, values[0], "/var/lib/aiql/agent-paper-runtime-context.json", filepath.Join(c.cfg.Root, "paper/workspace/automation/agent-paper-inbox"))
			return c.outcome(action, "completed", "", Binding{}), err
		}
	case "notify":
		if count(2) {
			return c.Notify(ctx, values[0], values[1])
		}
	case "alert":
		if count(1) && recoveryHas([]string{"premarket", "intraday", "session", "eod", "review"}, values[0]) {
			return c.Alert(ctx, values[0])
		}
	case "heal":
		if count(0) {
			return c.Heal(ctx)
		}
	case "install-host-broker":
		if count(1) {
			return c.hostBrokerCommand(ctx, values[0])
		}
	case "validate-shioaji":
		if count(1) {
			return c.shioajiValidationCommand(ctx, values[0])
		}
	case "bootstrap":
		// The Owner's first install on a prepared host: `bootstrap <image>
		// <daily-context-path>`. The first daily Context is required: every
		// later candidate derives its scope and validity from the active one,
		// and bootstrap refuses a host that already has a Paper, so a host
		// installed without it could never be activated.
		if count(2) {
			if values[1] == "" {
				return nil, fail("bootstrap_context_required")
			}
			unlock, err := c.recovery.lock(ctx, "control.lock")
			if err != nil {
				return nil, err
			}
			defer unlock()
			return Bootstrap(ctx, c.cfg, values[0], values[1])
		}
		if count(1) {
			return nil, fail("bootstrap_context_required")
		}
	case "logs":
		if count(2) {
			return c.ContainerLogs(ctx, values[0], values[1])
		}
	case "start":
		if count(1) {
			return c.ContainerStart(ctx, values[0])
		}
	case "stop":
		if count(1) {
			return c.ContainerStop(ctx, values[0])
		}
	case "run-tool":
		if count(1) {
			return c.RunTool(ctx, values[0])
		}
	case "run-host-tool":
		if count(1) {
			return c.RunHostTool(ctx, values[0])
		}
	case "release-development", "release-dashboard", "verify-runtime":
		if count(1) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			switch action {
			case "release-development":
				return d.ReleaseDevelopment(ctx, values[0])
			case "release-dashboard":
				return d.ReleaseDashboard(ctx, values[0])
			default:
				return d.VerifyRuntime(ctx, values[0])
			}
		}
	case "verify-trial-candidate":
		if count(1) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			return d.VerifyTrialCandidate(ctx, values[0])
		}
	case "finalize-trial-candidate":
		if count(3) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			return d.FinalizeTrialCandidate(ctx, values[0], values[1], values[2])
		}
	case "stage-live":
		if count(0) {
			d, err := NewDeployment(c.cfg)
			if err != nil {
				return nil, err
			}
			return d.StageLive(ctx)
		}
	case "acknowledge-alerts":
		if count(0) {
			return c.AcknowledgeAlerts(ctx, "")
		}
		if count(1) {
			return c.AcknowledgeAlerts(ctx, values[0])
		}
	}
	return nil, fail("control_arguments_invalid")
}

func (c *Controller) installUnits(ctx context.Context) (InstallResult, error) {
	daily, err := readBounded(InstalledDailyPlan, 128*1024)
	if err != nil {
		return InstallResult{}, err
	}
	trial, err := readBounded(InstalledTrialPlan, 128*1024)
	if err != nil {
		return InstallResult{}, err
	}
	i, err := NewInstaller(c.cfg)
	if err != nil {
		return InstallResult{}, err
	}
	return i.InstallUnits(ctx, daily, trial)
}

func (c *Controller) dayObject(ctx context.Context, action string, args ...string) (recoveryObject, error) {
	base := []string{"--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3"}
	result, err := c.runtime(ctx, "paper-day", action, nil, append(base, args...)...)
	if err != nil {
		return nil, err
	}
	var value recoveryObject
	if DecodeLastObject(result.Stdout, &value) != nil {
		return nil, fail("runtime_response_invalid")
	}
	return value, nil
}

func (c *Controller) capabilityObject(ctx context.Context, action string, timeout time.Duration, args ...string) (any, error) {
	result, err := c.capability(ctx, action, timeout, args...)
	var raw json.RawMessage
	decodeErr := DecodeLastObject(result.Stdout, &raw)
	value, objectErr := recoveryJSON(raw)
	if decodeErr == nil {
		decodeErr = objectErr
	}
	if err != nil {
		return nil, &Failure{Code: safeReason(err, "capability_failed"), Details: map[string]any{"validation_groups": rehearsalGroups(recoveryMap(value["groups"]))}}
	}
	if decodeErr != nil || !validRehearsalResult(action, value) {
		return nil, fail("rehearsal_result_invalid")
	}
	return value, nil
}

var timelineArgument = regexp.MustCompile(`^([0-9]{4}-[0-9]{2}-[0-9]{2})(?:/([0-9]{1,9}|report|signal|shadow))?$`)

func (c *Controller) timeline(ctx context.Context, argument string) (any, error) {
	m := timelineArgument.FindStringSubmatch(argument)
	if m == nil {
		return nil, fail("timeline_arguments_invalid")
	}
	if m[2] == "report" {
		return c.dayObject(ctx, "trade-report", "--task-context", "/var/lib/aiql/agent-paper-runtime-context.json", "--trading-date", m[1])
	}
	if m[2] == "shadow" {
		// Read-only per-strategy shadow ledger for the day plus the cumulative
		// per-strategy summary through that day; it needs no active Program.
		r, err := c.runtime(ctx, "paper-portfolio", "shadow-ledger", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--trading-date", m[1])
		if err != nil {
			return nil, err
		}
		var value recoveryObject
		if DecodeLastObject(r.Stdout, &value) != nil {
			return nil, fail("shadow_ledger_response_invalid")
		}
		return value, nil
	}
	if m[2] == "signal" {
		raw, err := readBounded("/usr/local/bin/paper_signal_evidence.py", 128*1024)
		if err != nil {
			return nil, err
		}
		r, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"exec", "-i", c.cfg.Paper, "/opt/venv/bin/python", "-I", "-", m[1]}, Input: raw, Timeout: 15 * time.Second})
		if err != nil || r.ExitCode != 0 {
			return nil, fail("signal_evidence_unavailable")
		}
		var value json.RawMessage
		if DecodeLastObject(r.Stdout, &value) != nil {
			return nil, fail("signal_evidence_invalid")
		}
		return value, nil
	}
	offset := m[2]
	if offset == "" {
		offset = "0"
	}
	r, err := c.runtime(ctx, "paper-day", "timeline", nil, "--operation-log-db", "/var/lib/aiql/operation-log.sqlite3", "--trading-date", m[1], "--mode", "paper", "--page-offset", offset)
	if err != nil {
		return nil, err
	}
	var v json.RawMessage
	if DecodeLastObject(r.Stdout, &v) != nil {
		return nil, fail("timeline_response_invalid")
	}
	return v, nil
}

// NotifyCommandResult reports only a decision/workflow fact, not the systemd
// terminal. The independent ExecStopPost collector owns final service evidence.
func (c *Controller) NotifyCommandResult(args []string, value any, resultErr error) {
	if len(args) == 0 || !controlInvocation(c.cfg.Configuration["INVOCATION_ID"]) {
		return
	}
	if component, status := notificationForResult(args[0], value, resultErr); component != "" {
		c.dispatchNotification(component, status)
	}
}

// markUnsafe never replaces a foreign Gate. Even a pre-existing malformed
// Gate remains authoritative until explicit recovery proves safety.
func (c *Controller) markUnsafe() error {
	_, err := c.beginSafetyGate()
	return err
}

func (c *Controller) Pause(ctx context.Context, trial bool) error {
	names := append(append([]string{}, recoveryPortfolioTimers...), recoveryLegacyTimers...)
	if trial {
		names = append([]string{}, recoveryTrialTimers...)
	}
	units, err := c.recovery.units(ctx, names)
	if err != nil {
		_ = c.markUnsafe()
		return err
	}
	loaded := []string{}
	for _, name := range names {
		if units[name]["LoadState"] == "loaded" {
			loaded = append(loaded, name)
		} else if units[name]["LoadState"] != "not-found" {
			_ = c.markUnsafe()
			return fail("paper_timer_state_unknown")
		}
	}
	if len(loaded) > 0 {
		r, err := c.cfg.Runner.Run(ctx, Command{Name: "systemctl", Args: append([]string{"disable", "--now"}, loaded...), Timeout: 10 * time.Second})
		if err != nil || r.ExitCode != 0 {
			_ = c.markUnsafe()
			return fail("paper_pause_failed")
		}
	}
	units, err = c.recovery.units(ctx, names)
	if err != nil {
		_ = c.markUnsafe()
		return err
	}
	for _, unit := range units {
		if unit["LoadState"] == "not-found" {
			continue
		}
		if unit["UnitFileState"] != "disabled" || unit["ActiveState"] != "inactive" {
			_ = c.markUnsafe()
			return fail("paper_pause_unverified")
		}
	}
	return nil
}

// Safety never consults model decisions, logs, review workers or the normal
// tick mutex. Runtime close-day owns Broker/Risk serialization and reconciliation.
func (c *Controller) Safety(ctx context.Context) (Outcome, error) {
	out := c.outcome("portfolio-safety", "safety_verified", "", Binding{})
	ownedGate, gateErr := c.beginSafetyGate()
	intent, _, found, intentErr := runtimeCommandObservation(c.runtimeCommandPath())
	if intentErr != nil {
		gateErr = fail("runtime_command_intent_invalid")
	} else if found {
		_ = c.markRuntimeUnknown(intent, "service_killed")
		gateErr = fail("runtime_command_terminal_unknown")
	}
	// Without a readable daily Context, the program that owns the stored
	// ledger still flattens every held lot; the Gate then stays and trading
	// stays paused because nothing can reopen the schedule.
	ledgerOwned := false
	if _, err := c.programPath(); err != nil {
		path, _, found, ledgerErr := c.ledgerProgram(ctx)
		if ledgerErr != nil || !found {
			return c.safetyWithoutActiveProgram(ctx, gateErr)
		}
		c.recovery.program, ledgerOwned = path, true
	}
	session := "day"
	clock := c.now().Format("15:04")
	if clock >= "15:00" || clock < "05:00" {
		session = "night"
	}
	dayResult, err := c.recovery.exchangeDate(ctx, session)
	day := recoveryString(dayResult, "trading_date")
	if err == nil && !recoveryDate.MatchString(day) {
		err = fail("safety_trading_date_unknown")
	}
	if err == nil {
		_, err = c.recovery.runtime(ctx, "close-day", "--session", session, "--trading-date", day, "--close-reason", "safety_flatten")
	}
	// A close response can be lost; reconciliation is the next safe action.
	var reconcileErr error
	if recoveryDate.MatchString(day) {
		var result recoveryObject
		result, reconcileErr = c.recovery.runtime(ctx, "reconcile", "--session", session, "--trading-date", day)
		if reconcileErr == nil && (result["day_lane_flat"] != true || result["pending_order"] != false || result["simulation"] != true || result["live_effect"] != "none") {
			reconcileErr = fail("safety_terminal_unverified")
		}
	}
	if err == nil {
		err = reconcileErr
	}
	if err == nil && ledgerOwned {
		out.Session, out.TradingDate = session, day
		if pauseErr := c.Pause(context.WithoutCancel(ctx), false); pauseErr != nil {
			_ = c.markUnsafe()
			out.Status, out.Reason = "safety_pending", safeReason(pauseErr, "safety_failed")
			return out, pauseErr
		}
		if gateErr != nil {
			out.Status, out.Reason = "safety_pending", safeReason(gateErr, "safety_failed")
			return out, gateErr
		}
		out.Status, out.Reason = "safety_verified_paused", "active_program_unavailable"
		return out, nil
	}
	if err == nil {
		err = gateErr
	}
	if err == nil {
		err = c.finishSafetyGate(ctx, ownedGate)
	}
	if err != nil {
		out.Status = "safety_pending"
		out.Reason = safeReason(err, "safety_failed")
		_ = c.markUnsafe()
		// A cancelled or expired safety context must still pause trading.
		_ = c.Pause(context.WithoutCancel(ctx), false)
	}
	out.Session, out.TradingDate = session, day
	return out, err
}

// The existing Runtime emergency path can reduce Simulation exposure even
// when the active Context is missing. It cannot create new order authority.
func (c *Controller) safetyWithoutActiveProgram(ctx context.Context, gateErr error) (Outcome, error) {
	out := c.outcome("portfolio-safety", "safety_pending", "active_program_unavailable", Binding{})
	day := c.now().Format(time.DateOnly)
	base := "/opt/aiql/workspace/automation/agent-paper-inbox/" + day
	result, err := c.dayObject(ctx, "eod-safety", "--task-context", "/var/lib/aiql/agent-paper-runtime-context.json", "--decision", base+"/premarket.json", "--intraday-decision", base+"/intraday.json", "--failure-triggered")
	pauseErr := c.Pause(context.WithoutCancel(ctx), false)
	if err != nil {
		return out, err
	}
	if result["execution_cleanup_ready"] != true || result["reconciled"] != true || result["simulation"] != true || result["live_effect"] != "none" {
		return out, fail("safety_terminal_unverified")
	}
	if pauseErr != nil {
		return out, pauseErr
	}
	if gateErr != nil {
		return out, gateErr
	}
	// With no current Program there is no basis to reopen the schedule. Keep
	// the Gate even after verified flatness and report that distinction.
	out.Status = "safety_verified_paused"
	out.TradingDate = day
	return out, nil
}

// Creating the single Host Gate precedes every Broker operation. A concurrent
// safety attempt touches an existing regular Gate to invalidate prior owners.
func (c *Controller) beginSafetyGate() (*recoveryGateStamp, error) {
	u, lockErr := c.cfg.Locks.Lock(context.Background(), filepath.Join(c.cfg.StateDir, "agent-paper-safety.lock"), 0)
	if lockErr != nil {
		return nil, fail("safety_concurrent_control")
	}
	defer u()
	if err := os.MkdirAll(filepath.Dir(c.recovery.gate), 0700); err != nil {
		return nil, fail("safety_gate_write_failed")
	}
	f, err := os.OpenFile(c.recovery.gate, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if os.IsExist(err) {
		if info, e := os.Lstat(c.recovery.gate); e == nil && info.Mode().IsRegular() {
			_ = os.Chtimes(c.recovery.gate, c.now(), c.now())
		}
		return nil, nil
	}
	if err != nil {
		return nil, fail("safety_gate_write_failed")
	}
	_, e1 := f.WriteString("go_paper_safety_in_progress\n")
	e2 := f.Sync()
	info, e3 := f.Stat()
	e4 := f.Close()
	if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
		return nil, fail("safety_gate_write_failed")
	}
	stamp, err := c.recovery.gateObservation()
	if err != nil || stamp == nil || !os.SameFile(info, stamp.info) {
		return nil, fail("safety_gate_changed")
	}
	return stamp, nil
}

func (c *Controller) finishSafetyGate(ctx context.Context, owned *recoveryGateStamp) error {
	if owned == nil {
		return fail("recovery_gate_present")
	}
	// Never wait for a producer or hold the safety mutex across the network.
	// A producer still in flight keeps the Gate until explicit recovery.
	u, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
	if err != nil {
		return fail("safety_producer_in_flight")
	}
	defer u()
	if _, _, found, err := runtimeCommandObservation(c.runtimeCommandPath()); err != nil || found {
		return fail("runtime_command_terminal_unknown")
	}
	s, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "agent-paper-safety.lock"), 0)
	if err != nil {
		return fail("safety_concurrent_control")
	}
	defer s()
	current, err := c.recovery.gateObservation()
	if err != nil || !recoveryGateEqual(owned, current) {
		return fail("safety_gate_changed")
	}
	if err = os.Remove(c.recovery.gate); err != nil {
		return fail("safety_gate_remove_failed")
	}
	return nil
}
