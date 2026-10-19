package papercontrol

import (
	"context"
	"path/filepath"
)

// ReviewEnable is the only path that turns on the independent 07:45 review
// timer after a Migrate or an active paired Upgrade left it off. It reads the
// active binding and the ledger but never changes a trading timer, Risk,
// Broker, Execution or Live. Every precondition from the retired Host handler
// holds first: exact release and Program, healthy Paper on the exact image,
// no pending order and Live stopped. A failed enable leaves the timer off.
func (d *Deployment) ReviewEnable(ctx context.Context, release string) (DeploymentResult, error) {
	if !repairIdent.MatchString(release) {
		return nil, fail("paper_review_enable_request_invalid")
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = d.reviewEnableQuiet(); err != nil {
		return nil, err
	}
	if d.recovery.enabled(ctx) != nil {
		return nil, fail("paper_review_requires_active_paper")
	}
	// bindings proves the active Context, exact image, running and healthy
	// Paper, Host Broker, Live stopped and an observed Simulation ledger.
	binding, status, err := d.recovery.bindings(ctx)
	if err != nil {
		return nil, err
	}
	image := recoveryString(binding, "image_digest")
	if binding["release_id"] != release {
		return nil, fail("paper_review_release_mismatch")
	}
	if status["program_sha256"] != binding["program_file_sha256"] {
		return nil, fail("paper_review_program_mismatch")
	}
	raw, err := recoveryRead(d.recovery.containerPath(d.recovery.program), 128*1024)
	if err != nil || recoveryHash(raw) != binding["program_file_sha256"] {
		return nil, fail("paper_review_program_mismatch")
	}
	program, err := recoveryJSON(raw)
	if err != nil || program["operational_release_id"] != release || program["exact_image_digest"] != image {
		return nil, fail("paper_review_program_mismatch")
	}
	if status["pending_order"] != false {
		return nil, fail("paper_review_pending_order")
	}
	unit, err := d.unit(ctx, repairReview)
	if err != nil {
		return nil, err
	}
	if unit["LoadState"] != "loaded" {
		return nil, fail("paper_review_timer_unavailable")
	}
	result := DeploymentResult{"status": "review_timer_enabled", "release_id": release, "program_sha256": status["program_sha256"], "image_digest": image, "enabled": true, "active": true, "idempotent_replay": true, "trading_timers_changed": false, "transaction_authority": false, "simulation": true, "live_effect": "none"}
	if unit["UnitFileState"] == "enabled" && unit["ActiveState"] == "active" {
		return result, nil
	}
	// A safety path never waits for the control lock; refuse if one began.
	if err = d.reviewEnableQuiet(); err != nil {
		return nil, err
	}
	if err = d.restoreReview(ctx, recoveryObject{"UnitFileState": "enabled", "ActiveState": "active"}); err != nil {
		// The review timer carries no trading authority, so a failure never
		// creates the Recovery Gate; it only returns the timer to off.
		rollbackErr := d.pauseReview(context.WithoutCancel(ctx))
		return DeploymentResult{"status": "review_enable_failed", "release_id": release, "enabled": false, "rollback_completed": rollbackErr == nil, "recovery_required": rollbackErr != nil, "trading_timers_changed": false, "transaction_authority": false, "live_effect": "none"}, fail("paper_review_enable_failed")
	}
	result["idempotent_replay"] = false
	return result, nil
}

// reviewEnableQuiet refuses while a Recovery Gate, an unknown Runtime command
// or any other Host operation is pending.
func (d *Deployment) reviewEnableQuiet() error {
	if recoveryExists(d.gate) {
		return fail("paper_recovery_required")
	}
	if recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return fail("runtime_command_terminal_unknown")
	}
	return d.noPendingControl()
}
