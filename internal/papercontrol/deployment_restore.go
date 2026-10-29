package papercontrol

import (
	"context"
	"encoding/base64"
	"errors"
	"os"
	"path/filepath"
	"strings"
)

func (d *Deployment) requirePaused(ctx context.Context) error {
	states, err := d.recovery.units(ctx, recoveryAllTimers())
	if err != nil {
		return err
	}
	for _, state := range states {
		timer, err := deploymentTimerState(state)
		if err != nil || timer["ActiveState"] != "inactive" {
			return unsafeDeployment("paper_requires_paused")
		}
	}
	return nil
}
func (d *Deployment) removeContexts(saved recoveryObject) error {
	paths := []string{}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			paths = append(paths, filepath.Join(dir, name))
		}
	}
	if saved != nil {
		for path := range saved {
			if !recoveryHas(paths, path) {
				return unsafeDeployment("paper_saved_context_path_invalid")
			}
		}
	}
	for _, path := range paths {
		if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
			return fail("paper_context_remove_failed")
		}
	}
	return nil
}
func (d *Deployment) restoreConfiguration(ctx context.Context, before, owned recoveryObject, daily bool) error {
	if recoveryExists(d.gate) && !d.operationGateMatches() {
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
	if err := d.validateSavedContexts(before); err != nil {
		return err
	}
	contextPath := filepath.Join(d.runtime, deploymentContexts[0])
	image, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil || strings.TrimSpace(string(image)) != before["image"] {
		return unsafeDeployment("paper_restore_image_changed")
	}
	if err = d.applyConfiguration(ctx); err != nil {
		return err
	}
	if err = d.verifyFlat(ctx); err != nil {
		return err
	}
	for path, value := range recoveryMap(before["contexts"]) {
		if value == nil {
			if err = os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
				return err
			}
		} else {
			raw, err := base64.StdEncoding.Strict().DecodeString(value.(string))
			if err != nil {
				return err
			}
			if err = d.write(path, raw); err != nil {
				return err
			}
		}
	}
	if err = d.restoreUnitFiles(ctx, before, owned); err != nil {
		return err
	}
	schedule, err := deploymentFixedSchedule(before)
	if err != nil {
		return err
	}
	if schedule == "legacy" {
		if _, err = d.runtimeCall(ctx, "paper-day", "rehearse-control", "--task-context", "/var/lib/aiql/"+deploymentContexts[0]); err != nil {
			return err
		}
	} else if schedule == "portfolio" || schedule == "portfolio_legacy" {
		raw, _ := base64.StdEncoding.DecodeString(recoveryString(recoveryMap(before["contexts"]), contextPath))
		c, err := recoveryJSON(raw)
		if err != nil {
			return err
		}
		program := "/opt/aiql/workspace/automation/runtime-control/contexts/" + recoveryString(c, "operational_release_id") + "-portfolio-program.json"
		if _, err = d.runtimeCall(ctx, "paper-portfolio", "status", "--task-context", program); err != nil {
			return err
		}
	}
	if err = d.idle(ctx); err != nil {
		return err
	}
	for name, value := range recoveryMap(before["timers"]) {
		if recoveryMap(value)["ActiveState"] == "active" {
			if _, err = d.call(ctx, []string{"systemctl", "enable", "--now", name + ".timer"}, nil, "paper_timer_restore_failed", false); err != nil {
				return err
			}
		}
	}
	after, err := d.snapshot(ctx, daily)
	if err != nil {
		return err
	}
	wanted := repairWithout(before, "review_timer", "installed_units", "daily_target", "commit_proof")
	if !recoveryEqual(after, wanted) {
		return unsafeDeployment("paper_restore_terminal_mismatch")
	}
	return nil
}
func (d *Deployment) validateSavedContexts(before recoveryObject) error {
	saved := recoveryMap(before["contexts"])
	if len(saved) != 2*len(deploymentContexts) {
		return unsafeDeployment("paper_saved_context_invalid")
	}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			key := filepath.Join(dir, name)
			value, ok := saved[key]
			if !ok {
				return unsafeDeployment("paper_saved_context_path_invalid")
			}
			if value != nil {
				encoded, ok := value.(string)
				raw, err := base64.StdEncoding.Strict().DecodeString(encoded)
				if !ok || err != nil || len(raw) > 128*1024 {
					return unsafeDeployment("paper_saved_context_invalid")
				}
			}
		}
	}
	return nil
}
