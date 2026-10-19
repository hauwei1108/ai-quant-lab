package papercontrol

import (
	"context"
	"time"
)

// This fact is durable before the owned admission Gate can disappear. Gate
// disappearance (or a later distinct Safety Gate) separates a committed pair
// from a crash while enablement was still deferred. Cleanup never grants risk.
func (d *Deployment) recordResumeCommit(binding recoveryObject, gate *recoveryGateStamp) error {
	pending, err := d.pending()
	if err != nil {
		return err
	}
	if pending == nil {
		return fail("paper_pending_operation_required")
	}
	exact := recoveryObject{}
	for _, key := range repairBindingKeys {
		exact[key] = binding[key]
	}
	process, err := deploymentCurrentProcess()
	if err != nil {
		return err
	}
	pending["commit_proof"] = recoveryObject{"binding": exact, "gate": deploymentGateProof(gate), "process": process, "prepared_at": d.recovery.now().Format(time.RFC3339Nano)}
	key, operation := deploymentOperation(pending)
	if key != "" {
		operation["owned_gate"] = deploymentGateProof(gate)
		pending[key] = operation
	}
	return d.savePending(pending)
}
func (d *Deployment) committed(pending recoveryObject) bool {
	proof := recoveryMap(pending["commit_proof"])
	if len(proof) != 4 || len(recoveryMap(proof["binding"])) != 4 || proof["gate"] == nil {
		return false
	}
	current, err := d.recovery.gateObservation()
	if err != nil {
		return true
	} // unreadable is never permission to roll back a possibly active pair
	return !recoveryEqual(proof["gate"], deploymentGateProof(current))
}
func (d *Deployment) abortResumeCommit() error {
	pending, err := d.pending()
	if err != nil {
		return err
	}
	proof := recoveryMap(pending["commit_proof"])
	if len(proof) == 0 {
		return nil
	}
	proof["aborted"] = true
	pending["commit_proof"] = proof
	return d.savePending(pending)
}
func committedCleanupResult(status string) DeploymentResult {
	return DeploymentResult{"status": status, "committed": true, "cleanup_required": true, "requires_recovery": false, "transaction_authority": false, "live_effect": "none"}
}
func (d *Deployment) cleanupCommitted(ctx context.Context, pending recoveryObject, installer *Installer, requestSHA string, metadata recoveryObject, expectedHost map[string]UnitReplacement) (DeploymentResult, error) {
	if recoveryMap(pending["release_target"])["kind"] == "trial_switch" {
		return d.cleanupCommittedTrial(ctx, pending)
	}
	proof := recoveryMap(pending["commit_proof"])
	binding := recoveryMap(proof["binding"])
	stopped, err := d.processStopped(recoveryMap(proof["process"]))
	if err != nil {
		return nil, err
	}
	if !stopped {
		return nil, fail("paper_operation_process_running")
	}
	outcome := DeploymentResult{"status": "paper_commit_cleanup_required", "committed": true, "cleanup_required": true, "transaction_authority": false, "live_effect": "none"}
	observed, err := d.recovery.Observe(ctx)
	if err != nil {
		return outcome, err
	}
	if observed["status"] != "observed" || !upgradeBindingMatches(binding, recoveryObject(observed)) || observed["orders_verified"] != true || !deploymentZero(observed["unknown_order_count"]) {
		return outcome, fail("paper_committed_state_unknown")
	}
	contracts, ok := recoveryInt(observed["current_total_contracts"])
	dayFlat, dayOK := observed["day_lane_flat"].(bool)
	multiHeld, multiOK := observed["multi_day_held"].(bool)
	if !ok || !dayOK || !multiOK || observed["pending_order"] != false || (contracts > 0) != (!dayFlat || multiHeld) {
		return outcome, fail("paper_committed_state_unknown")
	}
	if installer != nil && !installer.filesMatch(expectedHost) {
		return outcome, fail("paper_committed_host_changed")
	}
	current, err := d.snapshot(ctx, true)
	if err != nil {
		return outcome, err
	}
	paused := current["paper_was_active"] == false
	if metadata != nil && !d.migrationMatches(metadata, current, paused) {
		return outcome, fail("paper_committed_pair_changed")
	}
	// The caller may have paused Paper after the commit. No timer, Gate, Broker
	// or Context mutation belongs to this cleanup path.
	if installer != nil && recoveryExists(installer.pending) {
		if err = installer.finishPaired(requestSHA); err != nil {
			return outcome, err
		}
	}
	if err = d.clearPending(); err != nil {
		return outcome, err
	}
	outcome["status"], outcome["cleanup_required"], outcome["timers_enabled_active"], outcome["gate_present"] = "paper_commit_cleanup_completed", false, !paused, observed["gate_present"]
	return outcome, nil
}
