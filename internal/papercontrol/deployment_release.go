package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// Release keeps the existing image-only entrypoint bounded by the current
// approved Context. New daily images require one explicit, scope-equal prepared
// candidate; Trial changes continue through their candidate/switch contract.
func (d *Deployment) Release(ctx context.Context, image string) (DeploymentResult, error) {
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = d.noPendingControl(); err != nil {
		return nil, err
	}
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	if pending != nil || recoveryExists(filepath.Join(d.cfg.StateDir, "portfolio-repair.pending.json")) {
		return nil, unsafeDeployment("paper_other_operation_pending")
	}
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	before, err := d.snapshot(ctx, true)
	if err != nil {
		return nil, err
	}
	contexts := recoveryMap(before["contexts"])
	daily := contexts[filepath.Join(d.runtime, deploymentContexts[0])] != nil
	trial := contexts[filepath.Join(d.runtime, deploymentContexts[1])] != nil
	if before["image"] != image && (daily || trial) {
		if trial {
			return nil, fail("paper_trial_candidate_required")
		}
		binding, _, err := d.recovery.bindings(ctx)
		if err != nil {
			return nil, err
		}
		release, err := d.releaseCandidate(image, binding)
		if err != nil {
			return nil, err
		}
		request := release
		if before["paper_was_active"] != true {
			request += "/paused-validation-" + d.recovery.now().Format(time.DateOnly)
		}
		return d.Migrate(ctx, request)
	}
	if !daily && !trial && before["paper_was_active"] == true {
		return nil, fail("paper_context_required")
	}
	gate, err := d.recovery.gateObservation()
	if err != nil {
		return nil, err
	}
	if gate != nil && before["paper_was_active"] == true {
		return nil, unsafeDeployment("paper_recovery_requires_paused")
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
	saved["release_target"] = recoveryObject{"image_digest": image, "process": process}
	if err = d.savePending(saved); err != nil {
		return nil, err
	}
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
		if err := d.verifyFlat(ctx); err != nil {
			return err
		}
		if err := d.release(ctx, image); err != nil {
			return err
		}
		if err := d.verifyFlat(ctx); err != nil {
			return err
		}
		currentGate, err := d.recovery.gateObservation()
		if err != nil || !recoveryGateEqual(gate, currentGate) {
			return unsafeDeployment("safety_gate_changed")
		}
		current, err := d.snapshot(ctx, true)
		if err != nil {
			return err
		}
		if !recoveryEqual(current["contexts"], before["contexts"]) || current["image"] != image || current["paper_was_active"] != false {
			return unsafeDeployment("paper_release_pair_changed")
		}
		if before["paper_was_active"] == true {
			schedule, err := deploymentFixedSchedule(before)
			if err != nil {
				return err
			}
			if schedule == "portfolio" {
				if err = d.resumeApproved(ctx); err != nil {
					return err
				}
			} else if err = d.restoreConfiguration(ctx, before, recoveryMap(saved["installed_units"]), true); err != nil {
				return err
			}
		}
		return d.restoreReview(ctx, review)
	}
	err = apply()
	if err == nil {
		if err = d.clearPending(); err == nil {
			return DeploymentResult{"status": "deployed", "target": "paper", "image": image, "paper_was_active": before["paper_was_active"], "recovery_gate_retained": gate != nil, "transaction_authority": false, "live_effect": "none"}, nil
		}
	}
	cause := err
	if pending, _ := d.pending(); d.committed(pending) {
		return committedCleanupResult("paper_release_committed_cleanup_required"), fail("paper_committed_cleanup_required")
	}
	restored := false
	cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 20*time.Minute)
	defer cancel()
	if !deploymentUnsafeError(cause) && gate == nil {
		saved, _ := d.pending()
		restored = d.restoreMigration(cleanup, before, recoveryMap(saved["installed_units"])) == nil
	}
	if !restored {
		_ = d.holdOperation(cleanup)
	}
	return DeploymentResult{"status": "paper_release_failed", "original_restored": restored, "recovery_required": !restored, "live_effect": "none"}, cause
}
func (d *Deployment) releaseCandidate(image string, binding recoveryObject) (string, error) {
	entries, err := os.ReadDir(d.dailyCandidates)
	if err != nil {
		return "", fail("paper_release_prepared_candidate_required")
	}
	found := ""
	for _, entry := range entries {
		if !entry.IsDir() || entry.Type()&os.ModeSymlink != 0 || !repairIdent.MatchString(entry.Name()) {
			continue
		}
		metadata, err := d.dailyMetadata(entry.Name())
		if err != nil || metadata["image_digest"] != image {
			continue
		}
		body := repairWithout(binding)
		body["target_release_id"], body["target_image_digest"] = entry.Name(), image
		if _, err = d.recovery.repairPlan(body, nil); err != nil {
			continue
		}
		if found != "" {
			return "", fail("paper_release_prepared_candidate_ambiguous")
		}
		found = entry.Name()
	}
	if strings.TrimSpace(found) == "" {
		return "", fail("paper_release_prepared_candidate_required")
	}
	return found, nil
}
