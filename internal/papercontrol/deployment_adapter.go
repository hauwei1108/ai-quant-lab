package papercontrol

import (
	"context"
	"path/filepath"
)

// AuthorizeImage is a process-bound adapter guard, not an operation entrypoint.
// The caller must inherit the exact Go-owned control lock and already have a
// durable transaction naming this image. It never acquires authority itself.
func (d *Deployment) AuthorizeImage(ctx context.Context, image string) (DeploymentResult, error) {
	owned, ok := d.cfg.Locks.(interface{ Owned(string) bool })
	if !ok || !owned.Owned(filepath.Join(d.cfg.StateDir, "control.lock")) {
		return nil, fail("paper_adapter_lock_required")
	}
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	repairPath := filepath.Join(d.cfg.StateDir, "portfolio-repair.pending.json")
	if pending != nil && recoveryExists(repairPath) {
		return nil, fail("paper_adapter_ambiguous_intent")
	}
	allowed := false
	if pending != nil {
		if pending["release_terminal_unknown"] == true {
			return nil, fail("paper_release_terminal_unknown")
		}
		allowed = pending["image"] == image || recoveryMap(pending["daily_target"])["image_digest"] == image || recoveryMap(pending["release_target"])["image_digest"] == image
		_, operation := deploymentOperation(pending)
		if operation["image_mutation_pending"] == true {
			actual, err := d.imageContainerID(ctx)
			if err != nil || operation["image_container_id"] != actual {
				return nil, fail("paper_operation_container_changed")
			}
		}
	} else if recoveryExists(repairPath) {
		saved, err := repairObject(repairPath)
		if err != nil {
			return nil, err
		}
		schema, valid := recoveryInt(saved["schema"])
		recovering := recoveryHas([]string{"rotate", "verified"}, recoveryString(saved, "recovery_action"))
		if !valid || schema != 1 || !recoveryHas([]string{"prepared", "image_started", "paired", "safety_started"}, recoveryString(saved, "phase")) || saved["release_terminal_unknown"] == true && !recovering {
			return nil, fail("paper_adapter_intent_invalid")
		}
		if saved["image_mutation_pending"] == true {
			actual, err := d.imageContainerID(ctx)
			if err != nil || saved["image_container_id"] != actual {
				return nil, fail("paper_operation_container_changed")
			}
		} else if recovering {
			return nil, fail("paper_adapter_intent_invalid")
		}
		request := recoveryMap(saved["request"])
		allowed = request["image_digest"] == image || request["target_image_digest"] == image
	}
	if !allowed {
		return nil, fail("paper_adapter_intent_required")
	}
	return DeploymentResult{"status": "image_intent_verified", "transaction_authority": false, "live_effect": "none"}, nil
}
