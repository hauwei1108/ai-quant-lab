package papercontrol

import (
	"context"
	"path/filepath"
	"strings"
	"time"
)

// upgradeRequestValidityCap bounds expires_at-issued_at. The whole apply,
// including the final check before resume, must finish inside it; an overrun
// is a known failure that restores the original pair.
const upgradeRequestValidityCap = 30 * time.Minute

type upgradeRequest struct {
	before, target     recoveryObject
	bundle, night, sha string
	expires            time.Time
}

func (d *Deployment) upgradeRequest(raw []byte) (upgradeRequest, error) {
	return d.parseUpgradeRequest(raw, false)
}
func (d *Deployment) parseUpgradeRequest(raw []byte, recoveryOnly bool) (upgradeRequest, error) {
	var request upgradeRequest
	body, err := recoveryJSON(raw)
	version, ok := recoveryInt(body["paper_upgrade_schema_version"])
	if err != nil || len(body) != 7 || !ok || version != 1 || len(raw) > 8192 {
		return request, fail("paper_upgrade_request_invalid")
	}
	// expected_before is the exact active binding. target names only the
	// prepared Release and image: its Context and Program are derived from the
	// SHA-verified prepared.json (upgradeTarget), never taken from the request.
	request.before, request.target = recoveryMap(body["expected_before"]), recoveryMap(body["target"])
	b := request.before
	if len(b) != 4 || !recoveryID.MatchString(recoveryString(b, "release_id")) || !recoverySHA.MatchString(recoveryString(b, "context_sha256")) || !recoverySHA.MatchString(recoveryString(b, "program_sha256")) || !recoveryImage.MatchString(recoveryString(b, "image_digest")) {
		return request, fail("paper_upgrade_binding_invalid")
	}
	if len(request.target) != 2 || !repairIdent.MatchString(recoveryString(request.target, "release_id")) || !recoveryImage.MatchString(recoveryString(request.target, "image_digest")) {
		return request, fail("paper_upgrade_binding_invalid")
	}
	request.bundle = recoveryString(body, "host_bundle_sha256")
	if !recoverySHA.MatchString(request.bundle) {
		return request, fail("paper_upgrade_bundle_invalid")
	}
	issued, e1 := time.Parse(time.RFC3339Nano, recoveryString(body, "issued_at"))
	expires, e2 := time.Parse(time.RFC3339Nano, recoveryString(body, "expires_at"))
	if e1 != nil || e2 != nil || d.recovery.now().Before(issued) || (!recoveryOnly && !d.recovery.now().Before(expires)) || expires.Sub(issued) <= 0 || expires.Sub(issued) > upgradeRequestValidityCap {
		return request, fail("paper_upgrade_request_expired")
	}
	request.expires = expires
	night, good := body["night_input_date"].(string)
	if !good {
		return request, fail("paper_upgrade_request_invalid")
	}
	request.night = night
	if night != "" && !recoveryOnly {
		if _, err := d.migrationRequest(recoveryString(request.target, "release_id") + "/paused-night-repair-" + night); err != nil {
			return request, err
		}
	}
	request.sha = recoveryHash(raw)
	return request, nil
}

// upgradeTarget derives the exact four-field target binding from the prepared
// candidate. dailyMetadata verifies every artifact; the Context and Program
// references are re-read here so both Upgrade and RecoverUpgrade (which has no
// repairPlan) bind and echo only hashes of the bytes on disk.
func (d *Deployment) upgradeTarget(request upgradeRequest) (recoveryObject, recoveryObject, error) {
	metadata, err := d.dailyMetadata(recoveryString(request.target, "release_id"))
	if err != nil {
		return nil, nil, err
	}
	for _, key := range []string{"context_reference", "portfolio_program_reference"} {
		if _, err = d.dailyReference(metadata, recoveryMap(metadata[key])); err != nil {
			return nil, nil, err
		}
	}
	target := recoveryObject{"release_id": metadata["release_id"], "image_digest": metadata["image_digest"], "context_sha256": recoveryMap(metadata["context_reference"])["sha256"], "program_sha256": recoveryMap(metadata["portfolio_program_reference"])["sha256"]}
	if target["release_id"] != request.target["release_id"] || target["image_digest"] != request.target["image_digest"] {
		return nil, nil, fail("paper_upgrade_target_mismatch")
	}
	return metadata, target, nil
}

// upgradeEcho is the derived binding returned to the Owner, so the observed
// Context and Program can be compared with the active binding after apply.
func upgradeEcho(result DeploymentResult, target recoveryObject) DeploymentResult {
	if result != nil {
		echo := recoveryObject{}
		for _, key := range repairBindingKeys {
			echo[key] = target[key]
		}
		result["target"] = echo
	}
	return result
}
func upgradeBindingMatches(expected, actual recoveryObject) bool {
	for _, key := range repairBindingKeys {
		if expected[key] != actual[key] {
			return false
		}
	}
	return true
}

// Upgrade owns the existing deployment transaction across Host and Runtime.
// A partial attempt is never replayed: its durable before state and executable
// backup remain available for a deliberate recovery operation.
func (d *Deployment) Upgrade(ctx context.Context, bundleRoot, configSource string, raw []byte) (DeploymentResult, error) {
	request, err := d.upgradeRequest(raw)
	if err != nil {
		return nil, err
	}
	configuration, err := ReadHostConfiguration(configSource)
	if err != nil {
		return nil, err
	}
	if configuration["CONTROL_BUNDLE_SHA256"] != request.bundle {
		return nil, fail("paper_upgrade_bundle_mismatch")
	}
	installer, err := d.installer()
	if err != nil {
		return nil, err
	}
	// Validate the candidate executable and complete fixed bundle before pause.
	expectedHost, _, _, err := installer.bundleReplacementFiles(ctx, bundleRoot, configSource)
	if err != nil {
		return nil, err
	}
	metadata, target, err := d.upgradeTarget(request)
	if err != nil {
		return nil, err
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if recoveryExists(filepath.Join(d.cfg.StateDir, "portfolio-repair.pending.json")) {
		return nil, unsafeDeployment("paper_other_operation_pending")
	}
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	if pending != nil || recoveryExists(installer.pending) {
		return DeploymentResult{"status": "paper_upgrade_pending", "requires_recovery": true, "recovery_required": true, "live_effect": "none"}, unsafeDeployment("paper_upgrade_pending_recovery_required")
	}
	binding, _, err := d.recovery.bindings(ctx)
	if err != nil {
		return nil, err
	}
	if upgradeBindingMatches(target, binding) {
		installedPath, _ := installer.target("/etc/aiql/host-control.conf")
		installed, readErr := ReadHostConfiguration(installedPath)
		if readErr != nil || installed["CONTROL_BUNDLE_SHA256"] != request.bundle || !installer.filesMatch(expectedHost) {
			return nil, fail("paper_upgrade_host_binding_mismatch")
		}
		return upgradeEcho(DeploymentResult{"status": "already_applied", "idempotent_replay": true, "transaction_authority": false, "live_effect": "none"}, target), nil
	}
	if !upgradeBindingMatches(request.before, binding) {
		return nil, fail("paper_upgrade_source_mismatch")
	}
	scope := repairWithout(binding)
	scope["target_release_id"], scope["target_image_digest"] = target["release_id"], target["image_digest"]
	if _, err = d.recovery.repairPlan(scope, nil); err != nil {
		return nil, err
	}
	if recoveryExists(d.gate) || recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return nil, unsafeDeployment("paper_recovery_required")
	}
	if _, err = d.migrationRequest(recoveryString(target, "release_id")); err != nil {
		return nil, err
	}
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	before, err := d.snapshot(ctx, true)
	if err != nil {
		return nil, err
	}
	if _, err = deploymentFixedSchedule(before); err != nil {
		return nil, err
	}
	// A retired Trial timer still active on an old host is not part of the
	// daily schedule, so a takeover would otherwise mistake it for daily Paper.
	for _, unit := range recoveryLegacyTimers {
		if strings.HasPrefix(unit, "aiql-qualified-paper-trial-") && recoveryMap(recoveryMap(before["timers"])[strings.TrimSuffix(unit, ".timer")])["ActiveState"] == "active" {
			return nil, fail("paper_upgrade_trial_active")
		}
	}
	review, err := d.reviewState(ctx)
	if err != nil {
		return nil, err
	}
	before["review_timer"] = review
	if err = d.requireFlatBeforePause(ctx); err != nil {
		return nil, err
	}
	saved := repairWithout(before)
	process, err := deploymentCurrentProcess()
	if err != nil {
		return nil, err
	}
	beforeHost, err := installer.snapshotFiles()
	if err != nil {
		return nil, err
	}
	saved["daily_target"] = recoveryObject{"release_id": target["release_id"], "image_digest": target["image_digest"]}
	saved["host_upgrade"] = recoveryObject{"request_sha256": request.sha, "host_bundle_sha256": request.bundle, "process": process, "before_host_files": beforeHost}
	if err = d.savePending(saved); err != nil {
		return nil, err
	}
	installer.pairedRequest = request.sha
	apply := func() error {
		if err := d.pauseReview(ctx); err != nil {
			return err
		}
		if err := d.pause(ctx); err != nil {
			return err
		}
		if err := d.idle(ctx); err != nil {
			return err
		}
		after, _, err := d.recovery.bindings(ctx)
		if err != nil {
			return err
		}
		if !upgradeBindingMatches(request.before, after) {
			return unsafeDeployment("paper_upgrade_source_changed")
		}
		if err = d.verifyFlat(ctx); err != nil {
			return err
		}
		if _, err = installer.InstallBundle(ctx, bundleRoot, configSource); err != nil {
			return err
		}
		migration := migrationRequest{Release: recoveryString(target, "release_id"), KeepPaused: before["paper_was_active"] != true, NightInputDate: request.night, Deadline: request.expires}
		return d.applyMigration(ctx, metadata, migration, migration.Release, before)
	}
	err = apply()
	if err == nil {
		if err = installer.finishPaired(request.sha); err == nil {
			err = d.clearPending()
		}
		if err == nil {
			return upgradeEcho(DeploymentResult{"status": "paper_upgrade_applied", "paper_was_active": before["paper_was_active"], "timers_enabled_active": before["paper_was_active"], "host_bundle_sha256": request.bundle, "release_id": target["release_id"], "image_digest": target["image_digest"], "idempotent_replay": false, "transaction_authority": false, "live_effect": "none"}, target), nil
		}
		if pending, _ := d.pending(); d.committed(pending) {
			return committedCleanupResult("paper_upgrade_committed_cleanup_required"), fail("paper_committed_cleanup_required")
		}
		_ = d.holdOperation(context.WithoutCancel(ctx))
		return DeploymentResult{"status": "paper_upgrade_finalize_incomplete", "requires_recovery": true, "recovery_required": true, "live_effect": "none"}, unsafeDeployment("paper_upgrade_finalize_incomplete")
	}
	if pending, _ := d.pending(); d.committed(pending) {
		return committedCleanupResult("paper_upgrade_committed_cleanup_required"), fail("paper_committed_cleanup_required")
	}
	cause := err
	restored := false
	recoveryCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Minute)
	defer cancel()
	if !deploymentUnsafeError(cause) && !recoveryExists(d.gate) {
		restored = d.rollbackUpgrade(recoveryCtx, installer, request.sha, before, true) == nil
	}
	if !restored {
		_ = d.holdOperation(recoveryCtx)
	}
	return DeploymentResult{"status": "paper_upgrade_failed", "original_restored": restored, "recovery_required": !restored, "requires_recovery": !restored, "live_effect": "none"}, cause
}
func (d *Deployment) rollbackUpgrade(ctx context.Context, installer *Installer, requestSHA string, before recoveryObject, resume bool) error {
	if err := d.pause(ctx); err != nil {
		return err
	}
	if err := d.idle(ctx); err != nil {
		return err
	}
	if err := d.verifyFlat(ctx); err != nil {
		return err
	}
	pending, err := d.pending()
	if err != nil {
		return err
	}
	owned := recoveryMap(pending["installed_units"])
	image, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil {
		return err
	}
	if strings.TrimSpace(string(image)) != before["image"] {
		if err = d.removeContexts(recoveryMap(before["contexts"])); err != nil {
			return err
		}
		if err = d.release(ctx, recoveryString(before, "image")); err != nil {
			return err
		}
	}
	// Restore the pair and unit definitions with every trading clock still off.
	paused := repairWithout(before)
	timers := recoveryObject{}
	for name := range recoveryMap(before["timers"]) {
		timers[name] = recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}
	}
	paused["timers"], paused["paper_was_active"] = timers, false
	if err = d.restoreConfiguration(ctx, paused, owned, true); err != nil {
		return err
	}
	if recoveryExists(installer.pending) {
		if err = installer.rollbackPaired(ctx, requestSHA); err != nil {
			return err
		}
	}
	if err = d.restoreReview(ctx, before["review_timer"]); err != nil {
		return err
	}
	// Old timers can run only after the original Host executable/wrappers exist.
	if resume {
		for name, value := range recoveryMap(before["timers"]) {
			if recoveryMap(value)["ActiveState"] == "active" {
				if _, err = d.call(ctx, []string{"systemctl", "enable", "--now", name + ".timer"}, nil, "paper_timer_restore_failed", false); err != nil {
					return err
				}
			}
		}
	}
	after, err := d.snapshot(ctx, true)
	if err != nil {
		return err
	}
	want := before
	if !resume {
		want = paused
	}
	if !recoveryEqual(after, repairWithout(want, "review_timer")) {
		return unsafeDeployment("paper_restore_terminal_mismatch")
	}
	if resume {
		return d.clearPending()
	}
	return nil
}
