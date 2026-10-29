package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

type ManualSafeCloseResult struct {
	Status               string `json:"status"`
	Reason               string `json:"reason,omitempty"`
	AllLanesFlat         bool   `json:"all_lanes_flat"`
	AccountFlat          bool   `json:"account_flat"`
	OrdersVerified       bool   `json:"orders_verified"`
	ConsumersStopped     bool   `json:"consumers_stopped"`
	ContextsRetired      bool   `json:"contexts_retired"`
	Simulation           bool   `json:"simulation"`
	TransactionAuthority bool   `json:"transaction_authority"`
	LiveEffect           string `json:"live_effect"`
}

type manualFile struct {
	path    string
	aliases []string
	raw     []byte
	info    os.FileInfo
}
type manualScope struct {
	contexts                       []manualFile
	program, broker                manualFile
	programContainer, owner, image string
	trial                          bool
}

func manualEntryPath(path string) (string, error) {
	absolute, err := filepath.Abs(path)
	if err != nil {
		return "", fail("manual_context_unverified")
	}
	parent, err := filepath.EvalSymlinks(filepath.Dir(absolute))
	if os.IsNotExist(err) {
		return absolute, nil
	}
	if err != nil {
		return "", fail("manual_context_unverified")
	}
	return filepath.Join(parent, filepath.Base(absolute)), nil
}
func manualReadFile(source string) (manualFile, error) {
	path, err := manualEntryPath(source)
	value := manualFile{path: path, aliases: []string{source}}
	if err != nil {
		return value, err
	}
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return value, nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return value, fail("manual_context_unverified")
	}
	raw, err := readBounded(path, 128*1024)
	if err != nil {
		return value, err
	}
	value.raw, value.info = raw, info
	return value, nil
}
func manualFileUnchanged(value manualFile) bool {
	for _, alias := range value.aliases {
		path, err := manualEntryPath(alias)
		if err != nil || path != value.path {
			return false
		}
	}
	current, err := os.Lstat(value.path)
	if value.info == nil {
		return os.IsNotExist(err)
	}
	if err != nil || !current.Mode().IsRegular() || !os.SameFile(current, value.info) {
		return false
	}
	raw, err := readBounded(value.path, 128*1024)
	return err == nil && bytes.Equal(raw, value.raw)
}
func (c *Controller) manualScope() (manualScope, error) {
	var scope manualScope
	mirror := c.cfg.Configuration["runtime_state_dir"]
	if mirror == "" {
		mirror = "/var/lib/aiql"
	}
	paths := []string{c.recovery.contextPath, filepath.Join(mirror, "agent-paper-runtime-context.json")}
	paths = append(paths, c.trialContextPaths()...)
	seen := map[string]int{}
	var normal, trial []byte
	for i, path := range paths {
		value, err := manualReadFile(path)
		if err != nil {
			return scope, err
		}
		if index, duplicate := seen[value.path]; duplicate {
			scope.contexts[index].aliases = append(scope.contexts[index].aliases, value.aliases...)
			continue
		}
		seen[value.path] = len(scope.contexts)
		scope.contexts = append(scope.contexts, value)
		if value.info != nil {
			expected := &normal
			if i >= 2 {
				expected = &trial
			}
			if *expected != nil && !bytes.Equal(*expected, value.raw) {
				return scope, fail("manual_context_mirror_mismatch")
			}
			*expected = value.raw
		}
	}
	if len(normal) > 0 && len(trial) > 0 {
		return scope, fail("manual_context_scope_mixed")
	}
	active := normal
	scope.trial = len(trial) > 0
	if scope.trial {
		active = trial
	}
	if len(active) > 0 {
		var value recoveryObject
		if json.Unmarshal(active, &value) != nil {
			return scope, fail("manual_context_unverified")
		}
		if value["mode"] != "paper" || value["status"] != "active" {
			return scope, fail("manual_context_unverified")
		}
		scope.image = recoveryString(value, "exact_image_digest")
		scope.owner = recoveryString(value, "task_id")
		if !scope.trial && value["daily_context_schema_version"] == float64(1) {
			release := recoveryString(value, "operational_release_id")
			if !recoveryID.MatchString(release) {
				return scope, fail("manual_program_unverified")
			}
			scope.programContainer = "/opt/aiql/workspace/automation/runtime-control/contexts/" + release + "-portfolio-program.json"
			program, err := manualReadFile(c.recovery.containerPath(scope.programContainer))
			if err != nil || program.info == nil {
				return scope, fail("manual_program_unverified")
			}
			scope.program = program
			var p recoveryObject
			if json.Unmarshal(program.raw, &p) != nil || recoveryString(p, "operational_release_id") != release || recoveryString(p, "exact_image_digest") != scope.image {
				return scope, fail("manual_program_unverified")
			}
			scope.owner = recoveryString(p, "task_id")
		}
	}
	var err error
	scope.broker, err = manualReadFile(c.recovery.brokerContext)
	return scope, err
}

func (c *Controller) stopManualProducers(ctx context.Context) error {
	names := []string{"aiql-portfolio-paper-tick.service", "aiql-agent-paper-session.service", "aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service", "aiql-qualified-paper-trial-session.service", "aiql-qualified-paper-trial-decision-premarket.service", "aiql-qualified-paper-trial-decision-intraday.service"}
	units, err := c.recovery.units(ctx, names)
	if err != nil {
		return err
	}
	var stop []string
	for _, name := range names {
		unit := units[name]
		if unit["LoadState"] == "not-found" {
			continue
		}
		if unit["LoadState"] != "loaded" {
			return fail("manual_consumer_unknown")
		}
		if unit["ActiveState"] != "inactive" && unit["ActiveState"] != "failed" || unit["Job"] != "" && unit["Job"] != "0" {
			stop = append(stop, name)
		}
	}
	if len(stop) == 0 {
		return nil
	}
	_, err = c.recovery.command(ctx, append([]string{"systemctl", "stop", "--no-block"}, stop...), "manual_consumer_stop_failed", 3*time.Second)
	return err
}
func (c *Controller) manualConsumersStopped(ctx context.Context) error {
	bounded, cancel := context.WithTimeout(ctx, 10*time.Second)
	defer cancel()
	for {
		if _, err := c.recovery.serviceState(bounded, false); err == nil {
			return nil
		}
		if err := c.decisionSleep(bounded, 100*time.Millisecond); err != nil {
			return fail("manual_consumer_active")
		}
	}
}

func (c *Controller) manualTimersPaused(ctx context.Context) error {
	units, err := c.recovery.units(ctx, recoveryAllTimers())
	if err != nil {
		return err
	}
	for name, unit := range units {
		if !recoveryHas(recoveryPortfolioTimers, name) && unit["LoadState"] == "not-found" && unit["ActiveState"] == "inactive" && (unit["Job"] == "" || unit["Job"] == "0") {
			continue
		}
		if unit["LoadState"] != "loaded" || unit["UnitFileState"] != "disabled" || unit["ActiveState"] != "inactive" || unit["Job"] != "" && unit["Job"] != "0" {
			return fail("manual_timers_not_paused")
		}
	}
	return nil
}

func (c *Controller) manualLegacyClose(ctx context.Context, trial bool) error {
	day := c.now().Format(time.DateOnly)
	contextPath, inbox := "/var/lib/aiql/agent-paper-runtime-context.json", "agent-paper-inbox"
	if trial {
		contextPath, inbox = trialContextContainer, trialInboxName
	}
	base := "/opt/aiql/workspace/automation/" + inbox + "/" + day + "/"
	result, err := c.runtime(ctx, "paper-day", "eod-safety", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", contextPath, "--decision", base+"premarket.json", "--intraday-decision", base+"intraday.json", "--failure-triggered")
	if err != nil {
		return err
	} // A flat Broker cannot turn missing canonical evidence into exit 0.
	var proof recoveryObject
	if DecodeLastObject(result.Stdout, &proof) != nil || proof["execution_cleanup_ready"] != true || proof["reconciled"] != true || proof["simulation"] != true || proof["live_effect"] != "none" {
		return fail("manual_legacy_terminal_unverified")
	}
	wasOpen, known := proof["was_open"].(bool)
	flattened, flatKnown := proof["flattened"].(bool)
	if !known || !flatKnown || wasOpen && !flattened {
		return fail("manual_legacy_terminal_unverified")
	}
	return nil
}

func (c *Controller) manualFlatProof(ctx context.Context) (recoveryObject, error) {
	result, err := c.runtime(ctx, "paper-portfolio", "flat-proof", nil, "--environment", "paper", "--db", "/var/lib/aiql/runtime.sqlite3")
	if err != nil {
		return nil, err
	}
	proof, err := recoveryJSON(lastObject(result.Stdout))
	if err != nil || proof["status"] != "observed" || proof["day_lane_flat"] != true || proof["multi_day_held"] != false || proof["pending_order"] != false || proof["transaction_authority"] != false || proof["simulation"] != true || proof["live_effect"] != "none" {
		return nil, fail("manual_portfolio_not_flat")
	}
	if _, ok := proof["ledger_initialized"].(bool); !ok {
		return nil, fail("manual_portfolio_proof_invalid")
	}
	if revision, ok := recoveryInt(proof["ledger_revision"]); !ok || revision < 0 || proof["ledger_initialized"] == false && revision != 0 {
		return nil, fail("manual_portfolio_proof_invalid")
	}
	return proof, nil
}

// ManualSafeClose is separate from recurring day-lane safety. It blocks new
// risk, closes every confirmed owned lane, and retires Context only after the
// complete account, ledger, producer lifetime and exact file identities agree.
func (c *Controller) ManualSafeClose(ctx context.Context) (out ManualSafeCloseResult, resultErr error) {
	out = ManualSafeCloseResult{Status: "manual_safe_close_partial", Simulation: true, LiveEffect: "none"}
	if c == nil || ctx == nil {
		return out, fail("manual_safety_arguments_invalid")
	}
	owned, gateErr := c.beginSafetyGate()
	scope, scopeErr := c.manualScope()
	pauseErr := c.Pause(ctx, false)
	trialPauseErr := c.Pause(ctx, true)
	stopErr := c.stopManualProducers(ctx)
	intent, _, pending, intentErr := runtimeCommandObservation(c.runtimeCommandPath())
	if intentErr != nil {
		gateErr = fail("runtime_command_intent_invalid")
	} else if pending {
		_ = c.markRuntimeUnknown(intent, "service_killed")
		gateErr = fail("runtime_command_terminal_unknown")
	}
	_ = c.ensureSafetyBroker(ctx)
	var closeErr error
	programSHA := ""
	if scopeErr == nil && scope.programContainer != "" {
		c.recovery.program, programSHA = scope.programContainer, recoveryHash(scope.program.raw)
	} else if !scope.trial {
		// An unreadable daily Context still leaves the ledger's own program
		// to flatten every held lot; scopeErr keeps the result unsafe.
		if path, sha, found, err := c.ledgerProgram(ctx); err == nil && found {
			c.recovery.program, programSHA = path, sha
		}
	}
	if programSHA != "" {
		session := "day"
		if clock := c.now().Format("15:04"); clock >= "15:00" || clock < "05:00" {
			session = "night"
		}
		day := c.now().Format(time.DateOnly)
		if date, err := c.recovery.exchangeDate(ctx, session); err == nil && recoveryDate.MatchString(recoveryString(date, "trading_date")) {
			day = recoveryString(date, "trading_date")
		}
		var closed recoveryObject
		closed, closeErr = c.recovery.runtime(ctx, "close-all", "--session", session, "--trading-date", day)
		if closeErr == nil && (closed["status"] != "portfolio_flat" || closed["all_lanes_flat"] != true || closed["day_lane_flat"] != true || closed["multi_day_held"] != false || closed["pending_order"] != false || closed["risk_reducing_only"] != true || closed["simulation"] != true || closed["live_effect"] != "none" || closed["program_sha256"] != programSHA) {
			closeErr = fail("manual_close_terminal_unverified")
		}
	} else {
		closeErr = c.manualLegacyClose(ctx, scope.trial)
	}
	for _, err := range []error{closeErr, gateErr, pauseErr, trialPauseErr, stopErr, scopeErr} {
		if err != nil {
			_ = c.markUnsafe()
			out.Reason = safeReason(err, "manual_safety_unverified")
			return out, err
		}
	}
	if _, err := c.manualFlatProof(ctx); err != nil {
		out.Reason = safeReason(err, "manual_portfolio_unknown")
		return out, err
	}
	out.AllLanesFlat = true
	snapshot, err := c.recovery.snapshot(ctx)
	if err != nil || snapshot["safe_for_resume"] != true {
		if err == nil {
			err = fail("manual_account_not_flat")
		}
		out.Reason = safeReason(err, "manual_account_unknown")
		return out, err
	}
	out.AccountFlat, out.OrdersVerified = true, true
	if err = c.manualConsumersStopped(ctx); err != nil {
		out.Reason = safeReason(err, "manual_consumer_unknown")
		return out, err
	}
	out.ConsumersStopped = true
	image, healthErr := c.assertRuntimeHealthy(ctx)
	if healthErr != nil || scope.image != "" && scope.image != image {
		if healthErr == nil {
			healthErr = fail("manual_image_changed")
		}
		out.Reason = safeReason(healthErr, "manual_runtime_unknown")
		return out, healthErr
	}
	if err = c.retireManualScope(ctx, scope, owned, snapshot); err != nil {
		out.Reason = safeReason(err, "manual_retirement_failed")
		return out, err
	}
	out.Status, out.ContextsRetired = "manual_safe_close_verified", true
	return out, nil
}

func (c *Controller) retireManualScope(ctx context.Context, scope manualScope, owned *recoveryGateStamp, snapshot recoveryObject) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	control, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "control.lock"), 0)
	if err != nil {
		return fail("manual_control_busy")
	}
	defer control()
	producer, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
	if err != nil {
		return fail("manual_producer_active")
	}
	defer producer()
	if _, err = c.recovery.serviceState(ctx, false); err != nil {
		return err
	}
	if err = c.manualTimersPaused(ctx); err != nil {
		return err
	}
	if _, err = c.manualFlatProof(ctx); err != nil {
		return err
	}
	if err = recoveryFresh(snapshot, c.now()); err != nil {
		return err
	}
	if _, _, pending, err := runtimeCommandObservation(c.runtimeCommandPath()); err != nil || pending {
		return fail("runtime_command_terminal_unknown")
	}
	if scope.program.info != nil && !manualFileUnchanged(scope.program) {
		return fail("manual_program_changed")
	}
	files := append([]manualFile{}, scope.contexts...)
	if scope.broker.info != nil {
		var value recoveryObject
		expected := recoveryObject{"task_id": scope.owner, "mode": "simulation", "status": "active", "test_only": true, "products": []any{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": float64(15)}
		if json.Unmarshal(scope.broker.raw, &value) != nil || scope.owner == "" || !recoveryEqual(value, expected) {
			return fail("manual_broker_context_foreign")
		}
	}
	if scope.broker.path != "" {
		files = append(files, scope.broker)
	}
	safety, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "agent-paper-safety.lock"), 0)
	if err != nil {
		return fail("manual_safety_busy")
	}
	defer safety()
	current, err := c.recovery.gateObservation()
	if err != nil || owned == nil || !recoveryGateEqual(owned, current) {
		return fail("safety_gate_changed")
	}
	for _, file := range files {
		if !manualFileUnchanged(file) {
			return fail("manual_context_changed")
		}
	}
	removed := []manualFile{}
	restore := func() {
		for _, file := range removed {
			f, e := os.OpenFile(file.path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, file.info.Mode().Perm())
			if e == nil {
				_, _ = f.Write(file.raw)
				_ = f.Sync()
				_ = f.Close()
				if c.cfg.ShareFile != nil {
					_ = c.cfg.ShareFile(file.path)
				}
			}
		}
	}
	for _, file := range files {
		if file.info != nil {
			if err = os.Remove(file.path); err != nil {
				restore()
				return fail("manual_context_retirement_failed")
			}
			removed = append(removed, file)
		}
	}
	if err = c.finishSafetyGate(ctx, owned); err != nil {
		restore()
		return err
	}
	return nil
}
