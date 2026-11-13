package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"time"
)

func (r *Recovery) snapshot(ctx context.Context) (recoveryObject, error) {
	nonce := recoveryNonce()
	if nonce == "" {
		return nil, fail("broker_snapshot_invalid")
	}
	nonce = nonce[:24] // The Host Broker observation contract uses a 24-hex nonce.
	now := r.now()
	contextContainer := "/opt/aiql/workspace/automation/agent-paper-observation-" + nonce + ".json"
	outputContainer := "/opt/aiql/workspace/risk/snapshots/agent-paper-" + now.Format("20060102") + "-observation-" + nonce + "-simulation-" + now.Format("20060102T150405.000000") + ".json"
	contextPath, outputPath := r.containerPath(contextContainer), r.containerPath(outputContainer)
	for _, parent := range []string{filepath.Dir(contextPath), filepath.Dir(outputPath)} {
		if !recoveryExists(parent) {
			if err := os.MkdirAll(parent, 0770); err != nil {
				return nil, fail("observation_path_invalid")
			}
			if err := r.cfg.ShareFile(parent); err != nil {
				return nil, fail("observation_path_invalid")
			}
		}
		info, err := os.Lstat(parent)
		if err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
			return nil, fail("observation_path_invalid")
		}
	}
	if recoveryExists(outputPath) {
		return nil, fail("observation_path_collision")
	}
	f, err := os.OpenFile(contextPath, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return nil, fail("broker_snapshot_invalid")
	}
	defer os.Remove(contextPath)
	defer os.Remove(outputPath)
	raw := recoveryCanonical(recoveryObject{"task_id": "agent-paper-recovery-status", "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": false, "execution_authorization_ttl_minutes": 15})
	_, writeErr := f.Write(raw)
	closeErr := f.Close()
	if writeErr != nil || closeErr != nil {
		return nil, fail("broker_snapshot_invalid")
	}
	if err = r.cfg.ShareFile(contextPath); err != nil {
		return nil, fail("broker_snapshot_invalid")
	}
	envelope, err := r.objectCommand(ctx, []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", "simulation-snapshot", "--context", contextContainer, "--output", outputContainer, "--check-orders", "--format", "json"}, "broker_snapshot_failed", 170*time.Second)
	if err != nil {
		return nil, err
	}
	data := recoveryMap(envelope["data"])
	if envelope["status"] == "error" {
		e := recoveryMap(envelope["error"])
		if recoveryHas(recoveryBrokerCodes, recoveryString(e, "code")) {
			return nil, &Failure{Code: recoveryString(e, "code"), Details: recoveryFailureDetails(recoveryMap(e["details"]))}
		}
	}
	if envelope["schema_version"] != "1" || envelope["tool"] != "broker" || envelope["command"] != "simulation-snapshot" || envelope["status"] != "ok" {
		return nil, fail("broker_envelope_invalid")
	}
	raw, err = recoveryRead(outputPath, 128*1024)
	if err != nil {
		return nil, fail("broker_artifact_mismatch")
	}
	absolute, _ := filepath.Abs(outputPath)
	accepted := []string{outputPath, absolute, outputContainer}
	// The host Broker gateway resolves the /srv/aiql/paper alias before it
	// runs the tool, so it reports the canonical path of this same file.
	if resolved, err := filepath.EvalSymlinks(outputPath); err == nil {
		accepted = append(accepted, resolved)
	}
	if !recoveryHas(accepted, recoveryString(data, "artifact")) || data["sha256"] != recoveryHash(raw) {
		return nil, fail("broker_artifact_mismatch")
	}
	snapshot, err := recoveryJSON(raw)
	if err != nil {
		return nil, fail("broker_snapshot_invalid")
	}
	schema, ok := recoveryInt(snapshot["schema_version"])
	if !ok || schema != 1 || snapshot["verified"] != true || snapshot["source_tool"] != "broker" || snapshot["test_fixture"] != false || snapshot["environment"] != "simulation" {
		return nil, fail("broker_snapshot_invalid")
	}
	for _, source := range []recoveryObject{data, snapshot} {
		if source["simulation"] != true || source["production_accessed"] != false || source["identifiers_redacted"] != true || source["orders_verified"] != true {
			return nil, fail("broker_snapshot_isolation_unknown")
		}
	}
	result := recoveryObject{"orders_verified": true, "as_of": data["as_of"], "position_observation": recoveryPositionObservation(snapshot["positions"]), "safe_for_resume": true}
	for _, key := range []string{"current_total_contracts", "position_count", "order_count", "active_order_count", "unknown_order_count"} {
		v, ok := recoveryInt(data[key])
		w, good := recoveryInt(snapshot[key])
		if !ok || !good || v < 0 || v != w {
			return nil, fail("broker_snapshot_counts_invalid")
		}
		result[key] = v
		if key != "order_count" && v != 0 {
			result["safe_for_resume"] = false
		}
	}
	positions, ok := snapshot["positions"].([]any)
	if result["position_count"] == int64(0) && (!ok || len(positions) != 0) {
		return nil, fail("broker_snapshot_positions_invalid")
	}
	if snapshot["as_of"] != data["as_of"] {
		return nil, fail("broker_snapshot_not_fresh")
	}
	if err = recoveryFresh(data, r.now()); err != nil {
		return nil, err
	}
	return result, nil
}

func (r *Recovery) Inspect(ctx context.Context) (RecoveryResult, error) {
	return r.execute(ctx, "inspect", "")
}

// CompleteCarriedRecovery is CompleteRecovery for an account that still holds
// the ledger's multi-day lots (Owner plan
// workspace/plans/2026-11-12-batch1-stop-self-locking.md, step 2). It is the
// command `complete-recovery carried`; the Agent's command document accepts no
// argument for complete-recovery, so only the Owner on the Host can run it.
func (r *Recovery) CompleteCarriedRecovery(ctx context.Context) (RecoveryResult, error) {
	r.carriedUnlock = true
	defer func() { r.carriedUnlock = false }()
	return r.CompleteRecovery(ctx)
}
func (r *Recovery) CompleteRecovery(ctx context.Context) (RecoveryResult, error) {
	if !recoveryExists(r.gate) && !recoveryExists(filepath.Join(r.host, "runtime-command.pending.json")) {
		return nil, fail("recovery_gate_missing")
	}
	binding, _, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	request := recoveryObject{"portfolio_recovery_schema_version": 1, "mode": "complete", "issued_at": r.now().Format(time.RFC3339Nano), "expires_at": r.now().Add(5 * time.Minute).Format(time.RFC3339Nano)}
	for _, key := range repairBindingKeys {
		request[key] = binding[key]
	}
	result, err := r.execute(ctx, "complete", base64.RawURLEncoding.EncodeToString(recoveryCanonical(request)))
	if err != nil {
		return result, err
	}
	if _, err = r.command(ctx, []string{"systemctl", "start", "aiql-watchdog.timer"}, "watchdog_restore_failed", 3*time.Second); err != nil {
		return result, err
	}
	result["watchdog_started"] = true
	return result, nil
}
func (r *Recovery) Execute(ctx context.Context, encoded string) (RecoveryResult, error) {
	body, err := recoveryDecode(encoded)
	if err != nil {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	mode := recoveryString(body, "mode")
	if mode == "repair" {
		return r.repair(ctx, encoded)
	}
	if mode == "recover-repair" {
		return r.recoverRepair(ctx, encoded)
	}
	if mode == "verify-no-context" || mode == "complete-no-context" {
		return r.executeWithoutContext(ctx, mode, encoded)
	}
	if mode != "verify" && mode != "resume" {
		return nil, fail("recovery_mode_invalid")
	}
	return r.execute(ctx, mode, encoded)
}
func (r *Recovery) execute(ctx context.Context, mode, encoded string) (RecoveryResult, error) {
	if (mode == "resume" || mode == "complete") && recoveryExists(filepath.Join(r.host, "portfolio-repair.pending.json")) {
		return nil, fail("portfolio_repair_pending")
	}
	if (mode == "resume" || mode == "complete") && !r.approvedDeploymentResume {
		if recoveryExists(filepath.Join(r.host, "host-control-install.pending.json")) {
			return nil, fail("paper_deployment_pending")
		}
		path := filepath.Join(r.host, "paper-switch.pending.json")
		if recoveryExists(path) {
			pending, err := repairObject(path)
			if err != nil {
				return nil, fail("paper_deployment_pending")
			}
			if pending["host_upgrade"] != nil || pending["release_target"] != nil {
				return nil, fail("paper_deployment_pending")
			}
		}
	}
	control, err := r.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	runtime, err := r.lock(ctx, "portfolio-runtime.lock")
	if err != nil {
		return nil, err
	}
	defer runtime()
	before, status, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if mode != "inspect" {
		if _, err = r.request(encoded, mode, before); err != nil {
			return nil, err
		}
	}
	var verifyGate *recoveryGateStamp
	var interrupted recoveryObject
	if mode == "verify" {
		verifyGate, err = r.gateObservation()
	} else if mode == "resume" || mode == "complete" {
		if mode == "complete" {
			if err = r.paused(ctx); err != nil {
				return nil, err
			}
		}
		r.completingRecovery = mode == "complete"
		interrupted, err = r.resumeIntent(ctx, before)
		r.completingRecovery = false
	}
	if err != nil {
		return nil, err
	}
	if interrupted != nil && mode != "complete" {
		if err = r.toggle(ctx, false); err != nil {
			return nil, err
		}
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	services, err := r.serviceState(ctx, false)
	if err != nil {
		return nil, err
	}
	snapshot, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	after, status, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if err = recoverySame(before, after); err != nil {
		return nil, err
	}
	if err = r.unchangedServices(ctx, services, false); err != nil {
		return nil, err
	}
	result := RecoveryResult{"status": "verified", "simulation": true, "production_accessed": false, "live_effect": "none", "gate_present": recoveryExists(r.gate)}
	for _, key := range []string{"release_id", "context_sha256", "program_sha256", "image_digest", "context_not_before", "context_expires_at"} {
		result[key] = before[key]
	}
	for k, v := range snapshot {
		result[k] = v
	}
	if mode == "inspect" {
		result["safe_for_resume"] = snapshot["safe_for_resume"] == true && !recoveryExists(r.gate) && recoveryFlat(status) == nil
		r.projectRuntimeTerminal(result)
		return result, nil
	}
	carried := false
	if snapshot["safe_for_resume"] != true {
		if !r.mayCarry(mode) || !r.carriedMultiDayOnly(ctx, snapshot) {
			return nil, fail("broker_not_flat_or_orders_unknown")
		}
		carried = true
	}
	if err = recoveryLanes(status, carried); err != nil {
		return nil, err
	}
	session := "day"
	if r.now().Hour() >= 15 || r.now().Hour() < 5 {
		session = "night"
	}
	date, err := r.exchangeDate(ctx, session)
	if err != nil {
		return nil, err
	}
	tradingDate := r.now().Format(time.DateOnly)
	if date["status"] == "resolved" {
		tradingDate = recoveryString(date, "trading_date")
	}
	reconciled, err := r.runtimeCode(ctx, "reconcile", "canonical_reconcile_failed", "--trading-date", tradingDate)
	if err != nil {
		return nil, err
	}
	if reconciled["status"] != "reconciled" || reconciled["simulation"] != true || reconciled["live_effect"] != "none" {
		return nil, fail("canonical_reconcile_failed")
	}
	if err = recoveryLanes(reconciled, carried); err != nil {
		return nil, err
	}
	after, status, err = r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if err = recoverySame(before, after); err != nil {
		return nil, err
	}
	if err = recoveryLanes(status, carried); err != nil {
		return nil, err
	}
	if _, err = r.request(encoded, mode, after); err != nil {
		return nil, err
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	if err = r.unchangedServices(ctx, services, false); err != nil {
		return nil, err
	}
	if mode == "verify" {
		unlock, err := r.lock(ctx, "agent-paper-safety.lock")
		if err != nil {
			return nil, err
		}
		defer unlock()
		if _, err = r.request(encoded, mode, before); err != nil {
			return nil, err
		}
		if err = r.staticSame(ctx, before); err != nil {
			return nil, err
		}
		if err = r.paused(ctx); err != nil {
			return nil, err
		}
		if err = r.unchangedServices(ctx, services, false); err != nil {
			return nil, err
		}
		observed, err := r.gateObservation()
		if err != nil {
			return nil, err
		}
		if !recoveryGateEqual(verifyGate, observed) {
			return nil, fail("safety_gate_changed")
		}
		if err = recoveryFresh(snapshot, r.now()); err != nil {
			return nil, err
		}
		if _, err = r.request(encoded, mode, before); err != nil {
			return nil, err
		}
		result["status"] = "verified_not_resumed"
		result["gate_present"] = verifyGate != nil
		result["safe_for_resume"] = verifyGate == nil
		result["reconciled"] = true
		result["timers_enabled_active"] = false
		result["orders_submitted"] = 0
		r.projectRuntimeTerminal(result)
		return result, nil
	}
	if mode == "complete" {
		if len(r.runtimeUnknownIDs) > 0 {
			generation, err := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
			if err != nil {
				return nil, err
			}
			if generation != r.runtimeGeneration {
				return nil, fail("runtime_generation_changed")
			}
		}
		unlock, err := r.lock(ctx, "agent-paper-safety.lock")
		if err != nil {
			return nil, err
		}
		defer unlock()
		if _, err = r.request(encoded, mode, before); err != nil {
			return nil, err
		}
		if err = r.staticSame(ctx, before); err != nil {
			return nil, err
		}
		if err = r.paused(ctx); err != nil {
			return nil, err
		}
		if err = r.unchangedServices(ctx, services, false); err != nil {
			return nil, err
		}
		if err = recoveryFresh(snapshot, r.now()); err != nil {
			return nil, err
		}
		if interrupted != nil {
			if !r.gateMatches(interrupted) {
				return nil, fail("safety_gate_changed")
			}
		} else if recoveryExists(r.gate) {
			return nil, fail("safety_gate_changed")
		}
		if err = r.checkRuntimeCommand(true); err != nil {
			return nil, err
		}
		if interrupted != nil {
			if !r.gateMatches(interrupted) {
				return nil, fail("safety_gate_changed")
			}
			if err = os.Remove(r.gate); err != nil {
				return nil, fail("safety_gate_remove_failed")
			}
		}
		result["status"] = "recovery_completed_paused"
		result["timers_enabled_active"] = false
		result["gate_present"] = false
		result["reconciled"] = true
		result["orders_submitted"] = 0
		result["transaction_authority"] = false
		result["runtime_terminal"] = "verified"
		return result, nil
	}
	if err = r.entryWindow(); err != nil {
		return nil, err
	}
	if len(r.runtimeUnknownIDs) > 0 {
		generation, proofErr := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
		if proofErr != nil {
			return nil, proofErr
		}
		if generation != r.runtimeGeneration {
			return nil, fail("runtime_generation_changed")
		}
	}
	if err = r.prepareResume(ctx, encoded, before, services, snapshot, interrupted); err != nil {
		return nil, err
	}
	if err = r.commitResume(ctx, encoded, before, services, snapshot); err != nil {
		aborted := true
		if r.abortGateRemoval != nil {
			aborted = r.abortGateRemoval() == nil
		}
		rollbackCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 15*time.Second)
		defer cancel()
		if r.toggle(rollbackCtx, false) == nil && r.paused(rollbackCtx) == nil {
			unlock, lockErr := r.lock(rollbackCtx, "agent-paper-safety.lock")
			if lockErr == nil {
				if aborted && len(r.runtimeUnknownIDs) == 0 && r.runtimeCommandStamp == nil && !recoveryExists(filepath.Join(r.host, "runtime-command.pending.json")) && r.unchangedServices(rollbackCtx, services, false) == nil && r.ownedGate != nil && r.gateMatches(r.ownedGate) {
					_ = os.Remove(r.gate)
					r.ownedGate = nil
				}
				unlock()
			}
		}
		return nil, err
	}
	result["status"] = "portfolio_resumed"
	result["reconciled"] = true
	result["timers_enabled_active"] = true
	result["gate_present"] = false
	result["orders_submitted"] = 0
	result["transaction_authority"] = false
	result["missed_entries_replayed"] = false
	return result, nil
}

// mayCarry reports whether this unlock or resume may leave multi-day lots in
// place (Owner plan workspace/plans/2026-11-12-batch1-stop-self-locking.md,
// steps 1 and 2). Only commands the Owner runs on the Host may: portfolio-recover
// verify and resume, and `complete-recovery carried`, so a Gate over a carried
// lot no longer needs the lot closed first. A plain complete-recovery, the one
// the Agent can send, stays strictly flat. Inside a deployment only the
// release switch's own resume may; its recovery and an image-only release
// stay strictly flat. The lots themselves are proved by carriedMultiDayOnly
// and the reconcile.
func (r *Recovery) mayCarry(mode string) bool {
	if r.approvedDeploymentResume {
		return mode == "resume" && r.carriedResume
	}
	return mode == "verify" || mode == "resume" || (mode == "complete" && r.carriedUnlock)
}
func (r *Recovery) prepareResume(ctx context.Context, encoded string, before recoveryObject, services recoveryUnits, snapshot recoveryObject, interrupted recoveryObject) error {
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	defer unlock()
	if _, err = r.request(encoded, "resume", before); err != nil {
		return err
	}
	if err = r.staticSame(ctx, before); err != nil {
		return err
	}
	if err = r.unchangedServices(ctx, services, false); err != nil {
		return err
	}
	if err = r.paused(ctx); err != nil {
		return err
	}
	if err = recoveryFresh(snapshot, r.now()); err != nil {
		return err
	}
	if err = r.checkRuntimeCommand(false); err != nil {
		return err
	}
	if interrupted != nil {
		if !r.gateMatches(interrupted) {
			return fail("safety_gate_changed")
		}
		if err = os.Remove(r.gate); err != nil {
			return fail("safety_gate_changed")
		}
	}
	return r.createGate(before)
}
func (r *Recovery) commitResume(ctx context.Context, encoded string, before recoveryObject, services recoveryUnits, snapshot recoveryObject) error {
	if err := r.entryWindow(); err != nil {
		return err
	}
	if err := r.toggle(ctx, true); err != nil {
		return err
	}
	if err := r.enabled(ctx); err != nil {
		return err
	}
	// A timer may awaken while the owned Gate is present. Only the exact tick
	// that durably records no work/no authority may replace its prior service
	// invocation. All waits and the SQLite read happen outside the safety lock.
	accepted, err := r.waitResumeServices(ctx, before, services)
	if err != nil {
		return err
	}
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	defer unlock()
	if err := r.staticSame(ctx, before); err != nil {
		return err
	}
	if err := r.entryWindow(); err != nil {
		return err
	}
	if _, err := r.request(encoded, "resume", before); err != nil {
		return err
	}
	if err := r.unchangedServices(ctx, accepted, false); err != nil {
		return err
	}
	if err := r.enabled(ctx); err != nil {
		return err
	}
	if err := recoveryFresh(snapshot, r.now()); err != nil {
		return err
	}
	if err := r.entryWindow(); err != nil {
		return err
	}
	if !r.gateMatches(r.ownedGate) {
		return fail("safety_gate_changed")
	}
	if err := r.checkRuntimeCommand(true); err != nil {
		return err
	}
	if !r.gateMatches(r.ownedGate) {
		return fail("safety_gate_changed")
	}
	if r.beforeGateRemoval != nil {
		if err := r.beforeGateRemoval(before, r.ownedGateStamp); err != nil {
			return err
		}
	}
	if err := os.Remove(r.gate); err != nil {
		return fail("safety_gate_changed")
	}
	r.ownedGate = nil
	return nil
}
func (r *Recovery) unchangedServices(ctx context.Context, want recoveryUnits, cash bool) error {
	got, err := r.serviceState(ctx, cash)
	if err != nil {
		return err
	}
	if !reflect.DeepEqual(got, want) {
		return fail("portfolio_service_changed")
	}
	return nil
}
func (r *Recovery) toggle(ctx context.Context, enable bool) error {
	action, code, timeout := "disable", "recovery_command_failed", 10*time.Second
	if enable {
		action, code, timeout = "enable", "portfolio_timer_enable_failed", 2*time.Second
	}
	_, err := r.command(ctx, append([]string{"systemctl", action, "--now"}, recoveryPortfolioTimers...), code, timeout)
	return err
}
func (r *Recovery) exchangeDate(ctx context.Context, session string) (recoveryObject, error) {
	return r.objectCommand(ctx, []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "exchange-date", "--repository-root", "/opt/aiql", "--session", session}, "recovery_command_failed", 170*time.Second)
}
func (r *Recovery) InputCash(ctx context.Context, tradingDate string) (RecoveryResult, error) {
	if !recoveryDate.MatchString(tradingDate) {
		return nil, fail("cash_trading_date_invalid")
	}
	owned, ok := r.cfg.Locks.(interface{ Owned(string) bool })
	if !ok || !owned.Owned(filepath.Join(r.host, "portfolio-runtime.lock")) {
		return nil, fail("cash_runtime_lock_missing")
	}
	runtime, err := r.lock(ctx, "portfolio-runtime.lock")
	if err != nil {
		return nil, err
	}
	defer runtime()
	control, err := r.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	if recoveryExists(r.gate) {
		return nil, fail("recovery_gate_present")
	}
	before, status, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if err = recoveryFlat(status); err != nil {
		return nil, err
	}
	if err = r.enabled(ctx); err != nil {
		return nil, err
	}
	timers, err := r.units(ctx, recoveryAllTimers())
	if err != nil {
		return nil, err
	}
	services, err := r.serviceState(ctx, true)
	if err != nil {
		return nil, err
	}
	date, err := r.exchangeDate(ctx, "night")
	if err != nil {
		return nil, err
	}
	if date["status"] != "resolved" || date["trading_date"] != tradingDate {
		return nil, fail("cash_session_not_current")
	}
	reconciled, err := r.runtimeCode(ctx, "reconcile", "canonical_reconcile_failed", "--session", "night", "--trading-date", tradingDate)
	if err != nil {
		return nil, err
	}
	if reconciled["status"] != "reconciled" || reconciled["simulation"] != true || reconciled["live_effect"] != "none" {
		return nil, fail("canonical_reconcile_failed")
	}
	if err = recoveryFlat(reconciled); err != nil {
		return nil, err
	}
	snapshot, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if snapshot["safe_for_resume"] != true {
		return nil, fail("broker_not_flat_or_orders_unknown")
	}
	after, status, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if err = recoverySame(before, after); err != nil {
		return nil, err
	}
	if err = recoveryFlat(status); err != nil {
		return nil, err
	}
	unlock, err := r.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	if recoveryExists(r.gate) {
		return nil, fail("recovery_gate_present")
	}
	if err = r.staticSame(ctx, before); err != nil {
		return nil, err
	}
	if err = r.unchangedServices(ctx, services, true); err != nil {
		return nil, err
	}
	current, err := r.units(ctx, recoveryAllTimers())
	if err != nil {
		return nil, err
	}
	if !reflect.DeepEqual(current, timers) {
		return nil, fail("portfolio_service_changed")
	}
	if err = recoveryFresh(snapshot, r.now()); err != nil {
		return nil, err
	}
	if recoveryExists(r.gate) {
		return nil, fail("recovery_gate_present")
	}
	return RecoveryResult{"status": "cash", "cash_only_reason": "night_market_input_unavailable", "trading_date": tradingDate, "release_id": before["release_id"], "program_sha256": before["program_sha256"], "broker_order_created": false, "transaction_authority": false, "future_timers_preserved": true, "simulation": true, "live_effect": "none"}, nil
}

// RuntimeCall preserves successful stdout separately from diagnostics. Failed
// commands expose only the registered classification, never raw stderr.
func (r *Recovery) RuntimeCall(ctx context.Context, arguments []string) (CommandResult, error) {
	if len(arguments) != 4 && len(arguments) != 6 {
		return CommandResult{}, fail("portfolio_runtime_arguments_invalid")
	}
	action, session, date, program := arguments[0], arguments[1], arguments[2], arguments[3]
	prefix := "/opt/aiql/workspace/automation/runtime-control/contexts/"
	if !recoveryHas([]string{"poll-risk", "reconcile", "close-day", "close-session"}, action) || !recoveryHas([]string{"day", "night"}, session) || !recoveryDate.MatchString(date) || !strings.HasPrefix(program, prefix) || !strings.HasSuffix(program, "-portfolio-program.json") || !recoveryID.MatchString(strings.TrimSuffix(strings.TrimPrefix(program, prefix), "-portfolio-program.json")) {
		return CommandResult{}, fail("portfolio_runtime_arguments_invalid")
	}
	if len(arguments) == 6 && (action != "close-day" || arguments[4] != "--close-reason" || len(arguments[5]) > 64 || strings.Trim(arguments[5], "abcdefghijklmnopqrstuvwxyz_") != "" || arguments[5] == "") {
		return CommandResult{}, fail("portfolio_runtime_arguments_invalid")
	}
	args := []string{"exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", action, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", program, "--session", session, "--trading-date", date}
	args = append(args, arguments[4:]...)
	result, err := r.cfg.Runner.Run(ctx, Command{Name: "docker", Args: args, Timeout: 170 * time.Second})
	if err != nil {
		r.emit("portfolio.runtime."+action, "portfolio_runtime_launch_failed", 1, nil)
		return CommandResult{}, fail("portfolio_runtime_launch_failed")
	}
	if result.ExitCode != 0 {
		code := recoveryRuntimeFailure(action, string(result.Stderr), string(result.Stdout))
		r.emit("portfolio.runtime."+action, code, result.ExitCode, stderrDiagnostics(result.Stderr))
		return CommandResult{ExitCode: result.ExitCode}, fail(code)
	}
	return result, nil
}
func recoveryRuntimeFailure(action, stderr, stdout string) string {
	raw := stderr[:min(len(stderr), 16384)] + stdout[:min(len(stdout), 16384)]
	code := "portfolio_" + strings.ReplaceAll(action, "-", "_") + "_failed"
	if m := brokerFailurePattern.FindStringSubmatch(raw); len(m) > 1 && recoveryHas(recoveryBrokerCodes, m[1]) {
		return m[1]
	}
	for _, item := range [][2]string{{"host Broker Tool unavailable:", "host_broker_transport_error"}, {"simulation snapshot artifact", "broker_snapshot_artifact_invalid"}, {"simulation snapshot timestamp invalid", "broker_snapshot_timestamp_invalid"}, {"portfolio order is pending", "portfolio_order_pending"}} {
		if strings.Contains(raw, item[0]) {
			return item[1]
		}
	}
	return code
}
