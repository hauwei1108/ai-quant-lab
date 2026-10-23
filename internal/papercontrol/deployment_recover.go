package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func (d *Deployment) freshRecoveryLock(ctx context.Context) (Unlock, error) {
	if owner, ok := d.cfg.Locks.(interface{ Owned(string) bool }); ok && owner.Owned(filepath.Join(d.cfg.StateDir, "control.lock")) {
		return nil, fail("paper_recovery_requires_new_invocation")
	}
	return d.lock(ctx)
}

// RecoverUpgrade uses the exact original request only as identity for an
// existing operation. Its expired apply lease cannot authorize new admission
// or timers: recovery ends with every trading timer paused.
func (d *Deployment) RecoverUpgrade(ctx context.Context, bundleRoot, configSource string, raw []byte) (DeploymentResult, error) {
	request, err := d.parseUpgradeRequest(raw, true)
	if err != nil {
		return nil, err
	}
	installer, err := d.installer()
	if err != nil {
		return nil, err
	}
	expectedHost, _, _, err := installer.bundleReplacementFiles(ctx, bundleRoot, configSource)
	if err != nil {
		return nil, err
	}
	configuration, err := ReadHostConfiguration(configSource)
	if err != nil || configuration["CONTROL_BUNDLE_SHA256"] != request.bundle {
		return nil, fail("paper_upgrade_bundle_mismatch")
	}
	unlock, err := d.freshRecoveryLock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	operation := recoveryMap(pending["host_upgrade"])
	if len(operation) == 0 || operation["request_sha256"] != request.sha || operation["host_bundle_sha256"] != request.bundle {
		return nil, fail("paper_upgrade_recovery_identity_invalid")
	}
	metadata, target, err := d.upgradeTarget(request)
	if err != nil {
		return nil, err
	}
	var result DeploymentResult
	if d.committed(pending) {
		result, err = d.cleanupCommitted(ctx, pending, installer, request.sha, metadata, expectedHost)
	} else {
		result, err = d.recoverOperation(ctx, pending, installer, bundleRoot, configSource, request.sha, metadata, expectedHost)
	}
	if err != nil {
		return result, err
	}
	return upgradeEcho(result, target), nil
}
func (d *Deployment) RecoverRelease(ctx context.Context, image string) (DeploymentResult, error) {
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	unlock, err := d.freshRecoveryLock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	operation := recoveryMap(pending["release_target"])
	if len(operation) == 0 || operation["image_digest"] != image || pending["host_upgrade"] != nil {
		return nil, fail("paper_release_recovery_identity_invalid")
	}
	var metadata recoveryObject
	if operation["kind"] == "migration" {
		metadata, err = d.dailyMetadata(recoveryString(recoveryMap(pending["daily_target"]), "release_id"))
		if err != nil || metadata["image_digest"] != image {
			return nil, fail("paper_release_recovery_identity_invalid")
		}
	} else if operation["kind"] == "trial_switch" {
		target, e := d.resolve(recoveryMap(operation["request"]))
		if e != nil || target["request_sha256"] != operation["request_sha256"] || recoveryMap(target["context"])["exact_image_digest"] != image {
			return nil, fail("paper_release_recovery_identity_invalid")
		}
	}
	if d.committed(pending) {
		return d.cleanupCommitted(ctx, pending, nil, "", metadata, nil)
	}
	return d.recoverOperation(ctx, pending, nil, "", "", "", metadata, nil)
}
func (d *Deployment) recoverOperation(ctx context.Context, pending recoveryObject, installer *Installer, bundleRoot, configSource, requestSHA string, metadata recoveryObject, expectedHost map[string]UnitReplacement) (result DeploymentResult, err error) {
	key, operation := deploymentOperation(pending)
	stopped, err := d.processStopped(recoveryMap(operation["process"]))
	if err != nil {
		return nil, err
	}
	if !stopped {
		return nil, fail("paper_operation_process_running")
	}
	// Never acquire ownership of a Gate that replaced this operation's Gate.
	savedGate := operation["owned_gate"]
	if savedGate == nil && recoveryExists(d.gate) {
		return nil, fail("foreign_safety_gate")
	}
	if savedGate != nil {
		current, e := d.recovery.gateObservation()
		if e != nil || !recoveryEqual(deploymentGateProof(current), savedGate) {
			return nil, fail("safety_gate_changed")
		}
	}
	if err = d.holdOperation(ctx); err != nil {
		return nil, err
	}
	d.operationGate, err = d.recovery.gateObservation()
	if err != nil || d.operationGate == nil {
		return nil, fail("paper_recovery_gate_failed")
	}
	owned, readErr := d.pending()
	_, ownOperation := deploymentOperation(owned)
	if readErr != nil || !recoveryEqual(ownOperation["owned_gate"], deploymentGateProof(d.operationGate)) {
		return nil, fail("foreign_safety_gate")
	}
	defer func() {
		if err != nil {
			_ = d.holdOperation(context.WithoutCancel(ctx))
		}
	}()
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	pending, err = d.pending()
	if err != nil {
		return nil, err
	}
	key, operation = deploymentOperation(pending)
	process, err := deploymentCurrentProcess()
	if err != nil {
		return nil, err
	}
	operation["process"] = process
	pending[key] = operation
	if err = d.savePending(pending); err != nil {
		return nil, err
	}
	before := repairWithout(pending, "host_upgrade", "release_target", "daily_target", "installed_units", "commit_proof")
	if installer != nil {
		if recoveryExists(installer.pending) {
			intent, e := installer.pairedIntent(requestSHA)
			if e != nil {
				return nil, e
			}
			if intent.Phase == "rolled_back" {
				return d.finishRestoredRollback(ctx, installer, intent, before, operation)
			}
		}
		if !recoveryExists(installer.pending) {
			if installer.matchesSavedFiles(operation["before_host_files"]) {
				installer.pairedRequest = requestSHA
				if _, err = installer.InstallBundle(ctx, bundleRoot, configSource); err != nil {
					return nil, err
				}
			} else if !installer.filesMatch(expectedHost) {
				return nil, fail("install_paired_backup_missing")
			}
		}
		if recoveryExists(installer.pending) {
			if err = installer.ensurePairedAdapter(requestSHA); err != nil {
				return nil, err
			}
		}
	}
	ids := []string{}
	for _, field := range []string{"container_id", "image_container_id"} {
		if id := recoveryString(operation, field); id != "" {
			if !recoverySHA.MatchString(id) {
				return nil, fail("paper_operation_container_invalid")
			}
			if !recoveryHas(ids, id) {
				ids = append(ids, id)
			}
		}
	}
	currentID, err := d.imageContainerID(ctx)
	absent := false
	if err != nil {
		// The image mutation removes the container before it creates the next
		// one. A Paper that is simply gone while that mutation was pending is a
		// stopped generation; the rebuild below recreates the prior image.
		names, listErr := d.recovery.command(ctx, []string{"docker", "ps", "-a", "--filter", "name=^/" + d.cfg.Paper + "$", "--format", "{{.Names}}"}, "runtime_generation_unknown", 10*time.Second)
		if listErr != nil || strings.TrimSpace(string(names)) != "" || operation["image_mutation_pending"] != true {
			return nil, err
		}
		absent = true
	}
	if !absent && !recoveryHas(ids, currentID) {
		ids = append(ids, currentID)
	}
	currentImage := recoveryString(before, "image")
	if !absent {
		imageRaw, err := d.recovery.command(ctx, []string{"docker", "inspect", "--format", "{{.Image}}", d.cfg.Paper}, "paper_image_unknown", 3*time.Second)
		if err != nil {
			return nil, err
		}
		currentImage = strings.TrimSpace(string(imageRaw))
	}
	targetImage := recoveryString(recoveryMap(pending["daily_target"]), "image_digest")
	if key == "release_target" {
		targetImage = recoveryString(operation, "image_digest")
	}
	if currentImage != before["image"] && currentImage != targetImage {
		return nil, fail("paper_operation_image_changed")
	}
	// Rebuilding is a bounded stop of the uncertain generation, not replay of
	// release/admit/activate. Both source and target were fixed before mutation.
	if err = d.release(ctx, currentImage); err != nil {
		// A target that never starts or never becomes healthy on this host fails
		// its rebuild as a known failure every time; the recovery then rebuilds
		// the original image directly, which is what the rollback below does
		// after a healthy target. An unknown generation still holds.
		if deploymentUnsafeError(err) || currentImage == before["image"] {
			return nil, err
		}
		if err = d.release(ctx, recoveryString(before, "image")); err != nil {
			return nil, err
		}
	}
	if _, err = d.recovery.proveRuntimeGeneration(ctx, ids); err != nil {
		return nil, err
	}
	if !d.operationGateMatches() {
		return nil, fail("safety_gate_changed")
	}
	pending, err = d.pending()
	if err != nil {
		return nil, err
	}
	key, operation = deploymentOperation(pending)
	operation["runtime_mutation_pending"], operation["image_mutation_pending"] = false, false
	pending[key] = operation
	if err = d.savePending(pending); err != nil {
		return nil, err
	}
	d.mutationContainerID = ""
	retained := false
	if installer != nil {
		current, e := d.snapshot(ctx, true)
		if e == nil && d.migrationMatches(metadata, current, true) {
			if err = d.verifyPausedTerminal(ctx, metadata); err != nil {
				return nil, err
			}
			retained = true
		} else {
			if !recoveryExists(installer.pending) {
				return nil, fail("install_paired_backup_missing")
			}
			if err = d.rollbackUpgrade(ctx, installer, requestSHA, before, false); err != nil {
				return nil, err
			}
		}
	} else {
		// The saved snapshot uses the canonical /srv/aiql/operational paths; a
		// fresh recovery process must resolve the /srv/aiql/paper alias first.
		if err = d.canonicalize(); err != nil {
			return nil, err
		}
		if err = d.rollbackReleasePaused(ctx, before, recoveryMap(pending["installed_units"])); err != nil {
			return nil, err
		}
	}
	if !d.operationGateMatches() {
		return nil, fail("safety_gate_changed")
	}
	imageOnly := installer == nil && deploymentAbsentContexts(before) && before["paper_was_active"] == false
	if imageOnly {
		err = d.clearImageOnlyGate(ctx)
	} else if installer == nil && deploymentTrialOnlyContexts(before) {
		err = d.clearPausedOperationGate(ctx, true)
	} else {
		err = d.completeOwnedDeployment(ctx)
	}
	if err != nil {
		return nil, err
	}
	if retained && recoveryExists(installer.pending) {
		if err = installer.finishPaired(requestSHA); err != nil {
			return nil, err
		}
	}
	if err = d.clearPending(); err != nil {
		return nil, err
	}
	status := "paper_release_recovered_paused"
	if installer != nil {
		status = "paper_upgrade_recovered_paused"
	}
	result = DeploymentResult{"status": status, "target_retained": retained, "original_restored": !retained, "paper_was_active": before["paper_was_active"], "resume_required": before["paper_was_active"] == true, "timers_enabled_active": false, "requires_recovery": false, "transaction_authority": false, "live_effect": "none"}
	if imageOnly {
		result["status"] = "image_only_restored_paused"
		result["current_context"] = "absent"
		result["canonical_reconciled"] = false
	}
	return result, nil
}
func (d *Deployment) finishRestoredRollback(ctx context.Context, installer *Installer, intent installIntent, before, operation recoveryObject) (DeploymentResult, error) {
	if operation["runtime_mutation_pending"] == true || operation["image_mutation_pending"] == true {
		return nil, fail("paper_rollback_terminal_unknown")
	}
	for path, want := range intent.Before {
		target, _ := installer.target(path)
		got, _, err := installReadFile(target)
		if err != nil || !installSame(got, want) {
			return nil, fail("install_foreign_file_change")
		}
	}
	directory, err := installDirectoryState(installer.state)
	if err != nil || directory != intent.BeforeDirectory {
		return nil, fail("install_state_permissions_changed")
	}
	paused := repairWithout(before)
	timers := recoveryObject{}
	for name := range recoveryMap(before["timers"]) {
		timers[name] = recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}
	}
	paused["timers"], paused["paper_was_active"] = timers, false
	current, err := d.snapshot(ctx, true)
	if err != nil || !recoveryEqual(current, repairWithout(paused, "review_timer")) {
		return nil, fail("paper_rollback_terminal_unknown")
	}
	ids := []string{}
	for _, field := range []string{"container_id", "image_container_id"} {
		id := recoveryString(operation, field)
		if id != "" && !recoveryHas(ids, id) {
			if !recoverySHA.MatchString(id) {
				return nil, fail("paper_operation_container_invalid")
			}
			ids = append(ids, id)
		}
	}
	if len(ids) > 0 {
		if _, err = d.recovery.proveRuntimeGeneration(ctx, ids); err != nil {
			return nil, err
		}
	}
	if !d.operationGateMatches() {
		return nil, fail("safety_gate_changed")
	}
	err = d.completeOwnedDeployment(ctx)
	if err != nil {
		return nil, err
	}
	if err = d.restoreReview(ctx, before["review_timer"]); err != nil {
		return nil, err
	}
	if err = installer.clear(intent); err != nil {
		return nil, err
	}
	if err = d.clearPending(); err != nil {
		return nil, err
	}
	return DeploymentResult{"status": "paper_upgrade_recovered_paused", "target_retained": false, "original_restored": true, "paper_was_active": before["paper_was_active"], "resume_required": before["paper_was_active"] == true, "timers_enabled_active": false, "requires_recovery": false, "transaction_authority": false, "live_effect": "none"}, nil
}
func (d *Deployment) completeOwnedDeployment(ctx context.Context) error {
	if !d.operationGateMatches() {
		return fail("safety_gate_changed")
	}
	d.recovery.approvedDeploymentResume = true
	d.recovery.approvedDeploymentGate = d.operationGate
	defer func() { d.recovery.approvedDeploymentResume = false; d.recovery.approvedDeploymentGate = nil }()
	_, err := d.recovery.CompleteRecovery(ctx)
	return err
}
func deploymentAbsentContexts(state recoveryObject) bool {
	values := recoveryMap(state["contexts"])
	if len(values) != 4 {
		return false
	}
	for _, value := range values {
		if value != nil {
			return false
		}
	}
	return true
}
func (d *Deployment) clearImageOnlyGate(ctx context.Context) error {
	return d.clearPausedOperationGate(ctx, false)
}
func deploymentTrialOnlyContexts(state recoveryObject) bool {
	contexts := recoveryMap(state["contexts"])
	trial := 0
	if len(contexts) != 4 {
		return false
	}
	for path, value := range contexts {
		if filepath.Base(path) == deploymentContexts[0] && value != nil {
			return false
		}
		if filepath.Base(path) == deploymentContexts[1] && value != nil {
			trial++
		}
	}
	return trial == 2
}
func (d *Deployment) clearPausedOperationGate(ctx context.Context, trial bool) error {
	marker := filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")
	if recoveryExists(marker) {
		return fail("runtime_terminal_unknown")
	}
	before, err := d.snapshot(ctx, true)
	if err != nil {
		return err
	}
	if before["paper_was_active"] != false || (!trial && !deploymentAbsentContexts(before)) || (trial && !deploymentTrialOnlyContexts(before)) {
		return fail("paper_image_only_scope_changed")
	}
	files := []manualFile{}
	for path := range recoveryMap(before["contexts"]) {
		file, err := manualReadFile(path)
		if err != nil {
			return err
		}
		if trial && filepath.Base(path) == deploymentContexts[1] {
			header, err := decodeTrialHeader(file.raw)
			if err != nil || header.ExactImageDigest != before["image"] {
				return fail("paper_trial_context_changed")
			}
		}
		files = append(files, file)
	}
	controller, err := NewController(d.cfg)
	if err != nil {
		return err
	}
	var ledger recoveryObject
	if trial {
		ledger, err = controller.manualFlatProof(ctx)
		if err != nil {
			return err
		}
	}
	services, err := d.recovery.serviceState(ctx, false)
	if err != nil {
		return err
	}
	generation, err := d.recovery.currentContainerID(ctx)
	if err != nil {
		return err
	}
	snapshot, err := d.recovery.snapshot(ctx)
	if err != nil {
		return err
	}
	if snapshot["safe_for_resume"] != true {
		return fail("broker_not_flat_or_orders_unknown")
	}
	if trial {
		afterLedger, err := controller.manualFlatProof(ctx)
		if err != nil || !recoveryEqual(ledger, afterLedger) {
			return fail("paper_ledger_changed")
		}
	}
	after, err := d.snapshot(ctx, true)
	if err != nil || !recoveryEqual(before, after) {
		return fail("paper_image_only_scope_changed")
	}
	unlock, err := d.recovery.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	defer unlock()
	if recoveryExists(marker) || !d.operationGateMatches() {
		return fail("safety_gate_changed")
	}
	pending, err := d.pending()
	if err != nil {
		return err
	}
	_, operation := deploymentOperation(pending)
	gate, err := d.recovery.gateObservation()
	if err != nil || operation["owned_gate"] == nil || !recoveryEqual(deploymentGateProof(gate), operation["owned_gate"]) {
		return fail("foreign_safety_gate")
	}
	if err = controller.manualTimersPaused(ctx); err != nil {
		return err
	}
	if err = d.recovery.unchangedServices(ctx, services, false); err != nil {
		return err
	}
	if err = recoveryFresh(snapshot, d.recovery.now()); err != nil {
		return err
	}
	for _, file := range files {
		if !manualFileUnchanged(file) {
			return fail("paper_image_only_scope_changed")
		}
	}
	image, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil || strings.TrimSpace(string(image)) != before["image"] {
		return fail("paper_image_only_scope_changed")
	}
	units, err := d.unitFiles()
	if err != nil || !recoveryEqual(units, before["unit_files"]) {
		return fail("paper_image_only_scope_changed")
	}
	for _, file := range []struct {
		path, key string
		encoded   bool
	}{{d.pointer, "configuration", false}, {d.selector, "selector", true}} {
		if before[file.key] == nil {
			if recoveryExists(file.path) {
				return fail("paper_image_only_scope_changed")
			}
			continue
		}
		want := []byte(recoveryString(before, file.key))
		if file.encoded {
			want, err = base64.StdEncoding.Strict().DecodeString(string(want))
			if err != nil {
				return fail("paper_image_only_scope_changed")
			}
		}
		actual, err := deploymentRead(file.path, 128*1024)
		if err != nil || recoveryHash(actual) != recoveryHash(want) {
			return fail("paper_image_only_scope_changed")
		}
	}
	current, err := d.recovery.currentContainerID(ctx)
	if err != nil || current != generation {
		return fail("runtime_generation_changed")
	}
	live, err := d.recovery.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "live_not_stopped", 3*time.Second)
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(live)) {
		return fail("live_not_stopped")
	}
	if !d.operationGateMatches() {
		return fail("safety_gate_changed")
	}
	if err = os.Remove(d.gate); err != nil {
		return fail("safety_gate_remove_failed")
	}
	return nil
}
func (d *Deployment) rollbackReleasePaused(ctx context.Context, before, owned recoveryObject) error {
	raw, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil {
		return err
	}
	if strings.TrimSpace(string(raw)) != before["image"] {
		if err = d.release(ctx, recoveryString(before, "image")); err != nil {
			return err
		}
	}
	paused := repairWithout(before)
	timers := recoveryObject{}
	for name := range recoveryMap(before["timers"]) {
		timers[name] = recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}
	}
	paused["timers"], paused["paper_was_active"] = timers, false
	if err = d.restoreConfiguration(ctx, paused, owned, true); err != nil {
		return err
	}
	return d.restoreReview(ctx, before["review_timer"])
}
