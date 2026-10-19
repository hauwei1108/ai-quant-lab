package papercontrol

import (
	"context"
	"os"
	"path/filepath"
)

func (d *Deployment) removeOperationGate(ctx context.Context) error {
	if d.operationGate == nil {
		if recoveryExists(d.gate) {
			return fail("foreign_safety_gate")
		}
		return nil
	}
	unlock, err := d.recovery.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	defer unlock()
	if !d.operationGateMatches() || recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return fail("safety_gate_changed")
	}
	if err = os.Remove(d.gate); err != nil {
		return fail("safety_gate_remove_failed")
	}
	return nil
}

func (d *Deployment) commitTrial(ctx context.Context, target recoveryObject) error {
	if err := d.verifyFlat(ctx); err != nil {
		return err
	}
	if err := d.idle(ctx); err != nil {
		return err
	}
	if !d.operationGateMatches() {
		return fail("safety_gate_changed")
	}
	c := recoveryMap(target["context"])
	binding := recoveryObject{"release_id": c["operational_release_id"], "image_digest": c["exact_image_digest"], "context_sha256": target["context_sha256"], "program_sha256": ""}
	if err := d.recordResumeCommit(binding, d.operationGate); err != nil {
		return err
	}
	if err := d.removeOperationGate(ctx); err != nil {
		_ = d.abortResumeCommit()
		return unsafeDeployment("safety_gate_changed")
	}
	return nil
}

// This path only discards a completed operation's own intent. It never rotates,
// pauses, re-admits, clears a later Gate, or restarts an Owner-paused schedule.
func (d *Deployment) cleanupCommittedTrial(ctx context.Context, pending recoveryObject) (DeploymentResult, error) {
	out := committedCleanupResult("paper_trial_committed_cleanup_required")
	proof := recoveryMap(pending["commit_proof"])
	stopped, err := d.processStopped(recoveryMap(proof["process"]))
	if err != nil {
		return out, err
	}
	if !stopped {
		return out, fail("paper_operation_process_running")
	}
	operation := recoveryMap(pending["release_target"])
	target, err := d.resolve(recoveryMap(operation["request"]))
	if err != nil || target["request_sha256"] != operation["request_sha256"] {
		return out, fail("paper_committed_pair_changed")
	}
	state, err := d.snapshot(ctx, true)
	if err != nil {
		return out, err
	}
	paused := state["paper_was_active"] == false
	match, err := d.switchMatchesState(ctx, state, target, paused)
	if err != nil || !match {
		return out, fail("paper_committed_pair_changed")
	}
	gate, err := d.recovery.gateObservation()
	if err != nil {
		return out, err
	}
	snapshot, err := d.recovery.snapshot(ctx)
	if err != nil || snapshot["safe_for_resume"] != true {
		return out, fail("paper_committed_state_unknown")
	}
	after, err := d.snapshot(ctx, true)
	if err != nil || !recoveryEqual(state, after) {
		return out, fail("paper_committed_pair_changed")
	}
	currentGate, err := d.recovery.gateObservation()
	if err != nil || !recoveryGateEqual(gate, currentGate) {
		return out, fail("safety_gate_changed")
	}
	if err = d.clearPending(); err != nil {
		return out, err
	}
	out["status"], out["cleanup_required"], out["timers_enabled_active"] = "paper_commit_cleanup_completed", false, !paused
	return out, nil
}
