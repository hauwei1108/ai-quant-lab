package papercontrol

import (
	"context"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

type migrationRequest struct {
	Release, RepairDate, NightInputDate string
	PausedRepair, KeepPaused            bool
	Deadline                            time.Time
}

var migrationRequestPattern = regexp.MustCompile(`^([A-Za-z0-9._-]{1,128})(?:/(paused-repair|paused-night-repair|paused-validation)-([0-9]{4}-[0-9]{2}-[0-9]{2}))?$`)

func (d *Deployment) migrationRequest(value string) (migrationRequest, error) {
	var result migrationRequest
	match := migrationRequestPattern.FindStringSubmatch(value)
	if len(match) != 4 || match[1] == "." || match[1] == ".." {
		return result, fail("paper_migration_request_invalid")
	}
	now := d.recovery.now()
	result.Release = match[1]
	if match[3] != "" {
		day, err := time.ParseInLocation(time.DateOnly, match[3], now.Location())
		if err != nil {
			return result, fail("paper_migration_request_invalid")
		}
		today := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, now.Location())
		if match[2] == "paused-night-repair" {
			age := int(today.Sub(day) / (24 * time.Hour))
			if age < 0 || age > 7 {
				return result, fail("paper_migration_rehearsal_date_invalid")
			}
			result.NightInputDate = match[3]
		} else if match[3] != now.Format(time.DateOnly) {
			return result, fail("paper_migration_repair_expired")
		}
		result.RepairDate = match[3]
		result.PausedRepair = true
		result.KeepPaused = match[2] == "paused-validation"
		return result, nil
	}
	// No clock window: the Owner decided on 2026-10-29 that a daily migration
	// may run at any time (workspace/decisions/2026-10-29-paper-migration-window-removed.md).
	// Safety stays with the flat, no-order, no-Gate and no-pending checks.
	return result, nil
}
func (d *Deployment) dailyMetadata(release string) (recoveryObject, error) {
	if !repairIdent.MatchString(release) {
		return nil, fail("paper_candidate_release_invalid")
	}
	raw, err := deploymentRead(filepath.Join(d.dailyCandidates, release, "prepared.json"), 4*1024*1024)
	if err != nil {
		return nil, err
	}
	metadata, err := recoveryJSON(raw)
	schema, ok := recoveryInt(metadata["portfolio_candidate_schema_version"])
	if err != nil || !ok || schema != 2 || metadata["release_id"] != release || !recoveryImage.MatchString(recoveryString(metadata, "image_digest")) {
		return nil, fail("paper_daily_candidate_invalid")
	}
	refs, ok := metadata["artifacts"].([]any)
	if !ok || len(refs) < 1 || len(refs) > 32 {
		return nil, fail("paper_daily_artifacts_invalid")
	}
	seen := map[string]bool{}
	for _, value := range refs {
		ref := recoveryMap(value)
		path := recoveryString(ref, "path")
		if seen[path] {
			return nil, fail("paper_daily_artifacts_invalid")
		}
		seen[path] = true
		if _, err = d.dailyReference(metadata, ref); err != nil {
			return nil, err
		}
	}
	for _, key := range []string{"context_reference", "portfolio_program_reference"} {
		ref := recoveryMap(metadata[key])
		if !seen[recoveryString(ref, "path")] {
			return nil, fail("paper_daily_artifacts_invalid")
		}
	}
	if !seen[recoveryString(metadata, "manifest_path")] || !seen[recoveryString(metadata, "entry_path")] {
		return nil, fail("paper_daily_artifacts_invalid")
	}
	return metadata, nil
}
func (d *Deployment) dailyReference(metadata, ref recoveryObject) ([]byte, error) {
	path, sha := recoveryString(ref, "path"), recoveryString(ref, "sha256")
	if !repairReferencePattern.MatchString(path) || !recoverySHA.MatchString(sha) {
		return nil, fail("paper_daily_reference_invalid")
	}
	source := filepath.Join(d.dailyCandidates, recoveryString(metadata, "release_id"), "runtime-control", filepath.FromSlash(strings.TrimPrefix(path, "workspace/automation/runtime-control/")))
	raw, err := deploymentRead(source, 4*1024*1024)
	if err != nil || recoveryHash(raw) != sha {
		return nil, fail("paper_daily_reference_changed")
	}
	return raw, nil
}
func (d *Deployment) Migrate(ctx context.Context, value string) (DeploymentResult, error) {
	request, err := d.migrationRequest(value)
	if err != nil {
		return nil, err
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return nil, unsafeDeployment("runtime_terminal_unknown")
	}
	if recoveryExists(filepath.Join(d.cfg.StateDir, "host-control-install.pending.json")) || recoveryExists(filepath.Join(d.cfg.StateDir, "portfolio-repair.pending.json")) {
		return nil, unsafeDeployment("paper_other_operation_pending")
	}
	if err = d.canonicalize(); err != nil {
		return nil, err
	}
	metadata, err := d.dailyMetadata(request.Release)
	if err != nil {
		return nil, err
	}
	target := recoveryObject{"release_id": request.Release, "image_digest": metadata["image_digest"]}
	if request.KeepPaused {
		target["keep_paused"] = true
	}
	if request.NightInputDate != "" {
		target["night_input_date"] = request.NightInputDate
	}
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	if pending != nil {
		operation := recoveryMap(pending["release_target"])
		if pending["host_upgrade"] != nil || operation["kind"] != "migration" || operation["request"] != value {
			return nil, unsafeDeployment("paper_other_operation_pending")
		}
		if !recoveryEqual(pending["daily_target"], target) {
			return nil, unsafeDeployment("paper_other_operation_pending")
		}
		if d.committed(pending) {
			return d.cleanupCommitted(ctx, pending, nil, "", metadata, nil)
		}
		_ = d.holdOperation(context.WithoutCancel(ctx))
		return nil, unsafeDeployment("paper_recovery_required")
	}
	if recoveryExists(d.gate) {
		return nil, unsafeDeployment("paper_recovery_required")
	}
	before, err := d.snapshot(ctx, true)
	if err != nil {
		return nil, err
	}
	if d.migrationMatches(metadata, before, request.KeepPaused) {
		if request.KeepPaused {
			if err = d.verifyPausedTerminal(ctx, metadata); err != nil {
				_ = d.hold(context.WithoutCancel(ctx))
				return nil, err
			}
		}
		return deploymentMigrationResult(metadata, before, true, request.KeepPaused), nil
	}
	if request.PausedRepair {
		if err = deploymentRequirePausedRepair(before); err != nil {
			return nil, err
		}
	}
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	if err = d.requireSettledBeforePause(ctx); err != nil {
		return nil, err
	}
	saved := repairWithout(before)
	saved["daily_target"] = target
	process, err := deploymentCurrentProcess()
	if err != nil {
		return nil, err
	}
	saved["release_target"] = recoveryObject{"kind": "migration", "request": value, "image_digest": metadata["image_digest"], "process": process}
	if err = d.savePending(saved); err != nil {
		return nil, err
	}
	err = d.applyMigration(ctx, metadata, request, value, before)
	if err == nil {
		if err = d.clearPending(); err == nil {
			return deploymentMigrationResult(metadata, before, false, request.KeepPaused), nil
		}
	}
	cause := err
	if pending, _ := d.pending(); d.committed(pending) {
		return committedCleanupResult("portfolio_paper_committed_cleanup_required"), fail("paper_committed_cleanup_required")
	}
	restored := false
	cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Minute)
	defer cancel()
	if !deploymentUnsafeError(cause) {
		pending, _ := d.pending()
		if restoreErr := d.restoreMigration(cleanupCtx, before, recoveryMap(pending["installed_units"])); restoreErr == nil {
			restored = true
		} else {
			_ = d.holdOperation(cleanupCtx)
		}
	} else {
		_ = d.holdOperation(cleanupCtx)
	}
	return DeploymentResult{"status": "daily_release_failed", "original_restored": restored, "live_effect": "none"}, cause
}
func (d *Deployment) applyMigration(ctx context.Context, metadata recoveryObject, request migrationRequest, encoded string, before recoveryObject) error {
	if !request.Deadline.IsZero() && !d.recovery.now().Before(request.Deadline) {
		return fail("paper_upgrade_request_expired")
	}
	if err := d.pause(ctx); err != nil {
		return err
	}
	if err := d.verifySettled(ctx); err != nil {
		return err
	}
	var err error
	if err = d.removeContexts(recoveryMap(before["contexts"])); err != nil {
		return err
	}
	if _, err = d.migrationRequest(encoded); err != nil {
		return err
	}
	if err = d.release(ctx, recoveryString(metadata, "image_digest")); err != nil {
		return err
	}
	if err = d.rememberInstalledUnits(); err != nil {
		return err
	}
	if !request.Deadline.IsZero() && !d.recovery.now().Before(request.Deadline) {
		return fail("paper_upgrade_request_expired")
	}
	if _, err = d.migrationRequest(encoded); err != nil {
		return err
	}
	if err = d.activateDaily(ctx, metadata, request); err != nil {
		return err
	}
	current, err := d.snapshot(ctx, true)
	if err != nil {
		return err
	}
	if !d.migrationMatches(metadata, current, request.KeepPaused) {
		return fail("paper_migration_terminal_mismatch")
	}
	return nil
}
func (d *Deployment) migrationMatches(metadata, state recoveryObject, keepPaused bool) bool {
	if state["image"] != metadata["image_digest"] {
		return false
	}
	contextRaw, err := deploymentRead(filepath.Join(d.runtime, deploymentContexts[0]), 128*1024)
	if err != nil {
		return false
	}
	c, err := recoveryJSON(contextRaw)
	schema, ok := recoveryInt(c["daily_context_schema_version"])
	if err != nil || !ok || schema != 1 || c["operational_release_id"] != metadata["release_id"] {
		return false
	}
	if recoveryHash(contextRaw) != recoveryMap(metadata["context_reference"])["sha256"] {
		return false
	}
	ref := recoveryMap(metadata["portfolio_program_reference"])
	path := recoveryString(ref, "path")
	if !repairReferencePattern.MatchString(path) {
		return false
	}
	raw, err := deploymentRead(filepath.Join(d.paper, filepath.FromSlash(path)), 128*1024)
	if err != nil || recoveryHash(raw) != ref["sha256"] {
		return false
	}
	program, err := recoveryJSON(raw)
	if err != nil || program["operational_release_id"] != metadata["release_id"] || program["exact_image_digest"] != metadata["image_digest"] {
		return false
	}
	for name, timer := range recoveryMap(state["timers"]) {
		file, active := "disabled", "inactive"
		if recoveryHas(recoveryPortfolioTimers, name+".timer") && !keepPaused {
			file, active = "enabled", "active"
		}
		if !recoveryEqual(timer, recoveryObject{"UnitFileState": file, "ActiveState": active}) {
			return false
		}
	}
	return true
}
func (d *Deployment) restoreMigration(ctx context.Context, before, owned recoveryObject) error {
	if recoveryExists(d.gate) {
		return unsafeDeployment("paper_recovery_required")
	}
	if err := d.liveStopped(ctx); err != nil {
		return err
	}
	if err := d.validateUnitOwnership(before, owned); err != nil {
		return err
	}
	if err := d.pause(ctx); err != nil {
		return err
	}
	if err := d.verifySettled(ctx); err != nil {
		return err
	}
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
	if err = d.restoreConfiguration(ctx, before, owned, true); err != nil {
		return err
	}
	return d.clearPending()
}
func deploymentRequirePausedRepair(state recoveryObject) error {
	timers := recoveryMap(state["timers"])
	if state["paper_was_active"] != false || len(timers) == 0 {
		return unsafeDeployment("paper_paused_repair_requires_paused_baseline")
	}
	for _, timer := range timers {
		if !recoveryEqual(timer, recoveryObject{"UnitFileState": "disabled", "ActiveState": "inactive"}) {
			return unsafeDeployment("paper_paused_repair_requires_paused_baseline")
		}
	}
	return nil
}
func deploymentMigrationResult(metadata, before recoveryObject, replayed, paused bool) DeploymentResult {
	status := "portfolio_paper_configured"
	if paused {
		status = "portfolio_paper_configured_paused"
	}
	strategies, _ := recoveryMap(metadata["portfolio_program"])["strategy_contexts"].([]any)
	return DeploymentResult{"status": status, "release_id": metadata["release_id"], "image_digest": metadata["image_digest"], "paper_was_active": before["paper_was_active"], "timers_enabled_active": !paused, "safe_paused": paused, "strategy_count": len(strategies), "idempotent_replay": replayed, "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "live_effect": "none"}
}
func (d *Deployment) verifyPausedTerminal(ctx context.Context, metadata recoveryObject) error {
	if err := d.idle(ctx); err != nil {
		return err
	}
	lots, err := d.settledLots(ctx)
	if err != nil {
		return err
	}
	release, err := d.ops(ctx, nil, "release", "verify", "--release-id", recoveryString(metadata, "release_id"))
	if err != nil || release["state"] != "canary" {
		return unsafeDeployment("paper_paused_candidate_not_admitted")
	}
	if _, err = d.runtimeCall(ctx, "paper-day", "rehearse-control", "--task-context", "/var/lib/aiql/"+deploymentContexts[0]); err != nil {
		return err
	}
	program := "/opt/aiql/" + recoveryString(recoveryMap(metadata["portfolio_program_reference"]), "path")
	for _, action := range []string{"reconcile", "status"} {
		args := []string{"--task-context", program}
		if action == "reconcile" {
			args = append(args, "--trading-date", d.recovery.now().Format(time.DateOnly))
		}
		value, err := d.runtimeCall(ctx, "paper-portfolio", action, args...)
		expected := "observed"
		if action == "reconcile" {
			expected = "reconciled"
		}
		if err != nil {
			return err
		}
		if value["status"] != expected || value["release_id"] != metadata["release_id"] || value["program_sha256"] != recoveryMap(metadata["portfolio_program_reference"])["sha256"] || recoveryLanes(value, len(lots) > 0) != nil || value["simulation"] != true || value["live_effect"] != "none" {
			return unsafeDeployment("paper_paused_reconcile_terminal_unknown")
		}
	}
	if err = d.carriedLotsOwned(ctx, program, lots); err != nil {
		return err
	}
	return d.idle(ctx)
}

// carriedLotsOwned requires every carried multi-day lot to belong to a
// multi-day strategy of the Program that is about to run: only that
// strategy's Context can poll the lot's stop and close it. A Program without
// it is a known failure, so the switch restores the release that owns the lot.
func (d *Deployment) carriedLotsOwned(ctx context.Context, program string, lots []multidaypaper.Position) error {
	if len(lots) == 0 {
		return nil
	}
	listing, err := d.runtimeCall(ctx, "paper-portfolio", "multi-day-strategies", "--task-context", program, "--trading-date", d.recovery.now().Format(time.DateOnly))
	if err != nil {
		return err
	}
	rows, ok := listing["strategies"].([]any)
	if listing["status"] != "observed" || !ok || listing["simulation"] != true || listing["live_effect"] != "none" {
		return fail("paper_carried_lot_strategy_unknown")
	}
	owned := map[[2]string]bool{}
	for _, row := range rows {
		item := recoveryMap(row)
		owned[[2]string{recoveryString(item, "strategy_id"), recoveryString(item, "strategy_version")}] = true
	}
	for _, lot := range lots {
		if lot.StrategyID == "" || !owned[[2]string{lot.StrategyID, lot.StrategyVersion}] {
			return fail("paper_carried_lot_strategy_absent")
		}
	}
	return nil
}

// Prepare materializes the daily candidate (candidate_daily.go). It cannot
// install a Context, mutate timers, admit a release, or grant trading authority.
func (d *Deployment) Prepare(ctx context.Context, encoded string) (DeploymentResult, error) {
	return d.prepareDailyCandidate(ctx, encoded)
}
