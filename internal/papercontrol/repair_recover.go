package papercontrol

import (
	"bytes"
	"context"
	"encoding/base64"
	"path/filepath"
	"time"
)

func (r *Recovery) saveRepairOperation() error {
	if r.repairOperation == nil {
		return fail("repair_mutation_intent_invalid")
	}
	return repairWrite(filepath.Join(r.host, "portfolio-repair.pending.json"), recoveryCanonical(r.repairOperation))
}
func (r *Recovery) repairImage(ctx context.Context, image string) error {
	if r.repairOperation == nil {
		return fail("repair_mutation_intent_invalid")
	}
	d, err := NewDeployment(r.cfg)
	if err != nil {
		return err
	}
	id, err := d.imageContainerID(ctx)
	if err != nil {
		return err
	}
	r.repairOperation["image_container_id"], r.repairOperation["image_mutation_pending"] = id, true
	if err = r.saveRepairOperation(); err != nil {
		return fail("repair_release_terminal_unknown")
	}
	applyCtx, cancel := context.WithTimeout(ctx, 600*time.Second)
	err = applyPaper(d, applyCtx, image, false)
	cancel()
	if err != nil {
		// Any failure keeps the saved intent for the Owner's recovery path.
		return fail("repair_release_terminal_unknown")
	}
	r.repairOperation["image_mutation_pending"] = false
	if err = r.saveRepairOperation(); err != nil {
		return fail("repair_release_terminal_unknown")
	}
	return nil
}

// Recovery takes a new bounded lease over the exact saved request. It may stop
// an uncertain generation and continue the original reduce-only order scope;
// it never replays create, admission, Context activation, or entry.
func (r *Recovery) recoverRepair(ctx context.Context, encoded string) (RecoveryResult, error) {
	body, err := r.repairRequest(encoded)
	if err != nil {
		return nil, err
	}
	body["mode"] = "repair"
	control, err := r.lock(ctx, "control.lock")
	if err != nil {
		return nil, err
	}
	defer control()
	producer, err := r.lock(ctx, "portfolio-runtime.lock")
	if err != nil {
		return nil, err
	}
	defer producer()
	for _, name := range []string{"paper-switch.pending.json", "host-control-install.pending.json"} {
		if recoveryExists(filepath.Join(r.host, name)) {
			return nil, fail("repair_other_operation_pending")
		}
	}
	path := filepath.Join(r.host, "portfolio-repair.pending.json")
	saved, err := repairObject(path)
	if err != nil {
		return nil, err
	}
	schema, valid := recoveryInt(saved["schema"])
	if !valid || schema != 1 || !recoveryEqual(saved["request"], repairWithout(body, "issued_at", "expires_at")) {
		return nil, fail("repair_pending_binding_changed")
	}
	stopped := r.repairProcessStopped
	if stopped == nil {
		stopped = deploymentProcessStopped
	}
	dead, err := stopped(recoveryMap(saved["process"]))
	if err != nil || !dead {
		return nil, fail("repair_original_process_running")
	}
	gate, err := r.gateObservation()
	if err != nil || gate == nil || saved["gate_proof"] == nil || !recoveryEqual(deploymentGateProof(gate), saved["gate_proof"]) {
		return nil, fail("repair_state_changed")
	}
	if err = r.paused(ctx); err != nil {
		return nil, err
	}
	services, err := r.serviceState(ctx, false)
	if err != nil {
		return nil, err
	}
	source, err := base64.StdEncoding.Strict().DecodeString(recoveryString(saved, "context"))
	if err != nil || recoveryHash(source) != body["context_sha256"] {
		return nil, fail("repair_source_binding_changed")
	}
	selected, err := r.repairPlan(body, source)
	if err != nil || selected.metadataSHA != saved["metadata_sha256"] {
		return nil, fail("repair_candidate_binding_invalid")
	}
	current, err := repairRead(r.contextPath)
	if err != nil || !bytes.Equal(current, source) && !bytes.Equal(current, selected.contextRaw) {
		return nil, fail("repair_active_context_changed")
	}
	image, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.Image}}", r.cfg.Paper}, "repair_image_changed", 3*time.Second)
	if err != nil || string(image) != body["image_digest"] && string(image) != body["target_image_digest"] {
		return nil, fail("repair_image_changed")
	}
	ids := []string{}
	for _, key := range []string{"container_id", "image_container_id"} {
		if id := recoveryString(saved, key); id != "" {
			if !recoverySHA.MatchString(id) {
				return nil, fail("repair_container_invalid")
			}
			if !recoveryHas(ids, id) {
				ids = append(ids, id)
			}
		}
	}
	deployment, err := NewDeployment(r.cfg)
	if err != nil {
		return nil, err
	}
	currentID, err := deployment.imageContainerID(ctx)
	if err != nil {
		return nil, err
	}
	if !recoveryHas(ids, currentID) {
		ids = append(ids, currentID)
	}
	process, err := deploymentCurrentProcess()
	if err != nil {
		return nil, err
	}
	saved["process"], saved["recovery_action"] = process, "rotate"
	r.repairOperation = saved
	defer func() { r.repairOperation = nil }()
	if err = r.saveRepairOperation(); err != nil {
		return nil, err
	}
	if err = r.repairImage(ctx, string(image)); err != nil {
		return nil, err
	}
	if _, err = r.proveRuntimeGeneration(ctx, ids); err != nil {
		return nil, err
	}
	if err = r.repairGuardState(ctx, services, saved["gate"]); err != nil {
		return nil, err
	}
	stamp, err := r.gateObservation()
	if err != nil || !recoveryGateEqual(gate, stamp) {
		return nil, fail("repair_state_changed")
	}
	saved["runtime_mutation_pending"], saved["image_mutation_pending"], saved["release_terminal_unknown"] = false, false, false
	saved["recovery_action"] = "verified"
	if err = r.saveRepairOperation(); err != nil {
		return nil, err
	}
	if err = r.repairExistingOrderTerminal(ctx, body); err != nil {
		return nil, err
	}
	ledger, err := r.repairLedger(ctx)
	if err != nil {
		return nil, err
	}
	if err = repairOrderScope(ledger, recoveryMap(saved["entry_identity"])); err != nil {
		return nil, err
	}
	current, err = repairRead(r.contextPath)
	if err != nil {
		return nil, err
	}
	paired := string(image) == body["target_image_digest"] && bytes.Equal(current, selected.contextRaw)
	guard := func() error {
		if _, err := r.repairRequest(encoded); err != nil {
			return err
		}
		if err := r.paused(ctx); err != nil {
			return err
		}
		if err := r.repairGuardState(ctx, services, saved["gate"]); err != nil {
			return err
		}
		stamp, err := r.gateObservation()
		if err != nil || !recoveryGateEqual(gate, stamp) {
			return fail("repair_state_changed")
		}
		return nil
	}
	phase := func(value string) error { saved["phase"] = value; return r.saveRepairOperation() }
	if !paired {
		return r.repairRecoverOriginal(ctx, body, saved, path, source, current, ledger, guard, phase)
	}
	if err = r.repairVerifyAdmission(ctx, recoveryString(body, "target_release_id")); err != nil {
		return nil, err
	}
	saved["phase"] = "paired"
	if err = r.saveRepairOperation(); err != nil {
		return nil, err
	}
	return r.repairTransition(ctx, body, saved, selected, path, guard, phase)
}

func (r *Recovery) repairRecoverOriginal(ctx context.Context, body, saved recoveryObject, pendingPath string, source, current []byte, ledger recoveryObject, guard func() error, phase func(string) error) (RecoveryResult, error) {
	blocked := func() (RecoveryResult, error) {
		return RecoveryResult{"status": "repair_recovery_blocked", "reason": "source_restore_not_proven", "gate_present": true, "timers_enabled_active": false, "transaction_authority": false, "live_effect": "none"}, fail("repair_source_restore_not_proven")
	}
	if !bytes.Equal(source, current) || saved["source_restore_verified"] != true && recoveryHash(recoveryCanonical(ledger)) != saved["ledger_sha256"] {
		return blocked()
	}
	authorization, err := repairRead(filepath.Join(r.paper, "workspace/execution/authorizations", recoveryString(body, "client_order_id")+".json"))
	if err != nil || !recoverySHA.MatchString(recoveryString(saved, "authorization_sha256")) || recoveryHash(authorization) != saved["authorization_sha256"] {
		return blocked()
	}
	if err = r.repairVerifyAdmission(ctx, recoveryString(body, "release_id")); err != nil {
		return blocked()
	}
	if err = guard(); err != nil {
		return nil, err
	}
	saved["source_restore_verified"] = true
	if err = r.saveRepairOperation(); err != nil {
		return nil, err
	}
	if err = r.repairImage(ctx, recoveryString(body, "image_digest")); err != nil {
		return nil, err
	}
	// The mechanical image adapter preserves Context. A changed file is not
	// repaired by overwriting it, even when its replacement is known beforehand.
	actual, err := repairRead(r.contextPath)
	if err != nil || !bytes.Equal(actual, source) {
		return nil, fail("repair_active_context_changed")
	}
	binding, _, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	for _, key := range repairBindingKeys {
		if binding[key] != body[key] {
			return nil, fail("repair_source_binding_changed")
		}
	}
	return r.repairCompleteSafety(ctx, body, saved, pendingPath, binding, guard, phase, "portfolio_repair_original_restored_paused")
}

func (r *Recovery) repairVerifyAdmission(ctx context.Context, release string) error {
	value, err := r.objectCommand(ctx, []string{"docker", "exec", r.cfg.Paper, "/opt/venv/bin/python", "-B", "/opt/aiql/tools/ops/bin/ops.py", "--db", "/var/lib/aiql/runtime.sqlite3", "release", "verify", "--release-id", release}, "repair_admission_unverified", 170*time.Second)
	if err != nil {
		return err
	}
	d := recoveryMap(value["data"])
	if value["status"] != "ok" || d["release_id"] != release || d["state"] != "canary" || d["passed"] != true || d["manifest_match"] != true || d["fingerprint_match"] != true || recoveryMap(d["semantic_cross_bindings"])["passed"] != true {
		return fail("repair_admission_unverified")
	}
	return nil
}
func (r *Recovery) repairExistingOrderTerminal(ctx context.Context, body recoveryObject) error {
	for _, action := range []string{"execution-status", "execution-reconcile"} {
		value, err := r.objectCommand(ctx, []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", action, "--context", "/opt/aiql/workspace/automation/agent-paper-broker-context.json", "--client-order-id", recoveryString(body, "client_order_id"), "--refresh", "--format", "json"}, "repair_existing_order_unverified", 170*time.Second)
		if err != nil {
			return err
		}
		data := recoveryMap(value["data"])
		if value["status"] != "ok" || value["tool"] != "broker" || value["command"] != action || data["mode"] != "simulation" || data["client_order_id"] != body["client_order_id"] || data["state"] != "filled" || data["external_state_verified"] != true || data["production_accessed"] != false || action == "execution-reconcile" && data["matched"] != true {
			return fail("repair_existing_order_unverified")
		}
	}
	return nil
}
