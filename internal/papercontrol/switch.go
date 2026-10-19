package papercontrol

import (
	"context"
	"encoding/base64"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func deploymentSwitchRequest(raw []byte) (recoveryObject, error) {
	request, err := recoveryJSON(raw)
	if err != nil || len(request) != 3 || !deploymentStrategyID.MatchString(recoveryString(request, "strategy_id")) || !deploymentVersion.MatchString(recoveryString(request, "strategy_version")) {
		return nil, fail("paper_switch_request_invalid")
	}
	day := recoveryString(request, "trial_date")
	parsed, err := time.Parse(time.DateOnly, day)
	if err != nil || parsed.Format(time.DateOnly) != day {
		return nil, fail("paper_switch_request_invalid")
	}
	return request, nil
}
func (d *Deployment) switchWindow(day string) error {
	now := d.recovery.now()
	today, tomorrow := now.Format(time.DateOnly), now.AddDate(0, 0, 1).Format(time.DateOnly)
	if !(day == today && now.Format("15:04") < "08:15") && !(day == tomorrow && now.Hour() >= 14) {
		return fail("paper_switch_window_invalid")
	}
	return nil
}
func (d *Deployment) Switch(ctx context.Context, raw []byte) (DeploymentResult, error) {
	request, err := deploymentSwitchRequest(raw)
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
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	if pending != nil {
		operation := recoveryMap(pending["release_target"])
		if pending["host_upgrade"] != nil || operation["kind"] != "trial_switch" || !recoveryEqual(operation["request"], request) {
			return nil, unsafeDeployment("paper_other_operation_pending")
		}
		if _, daily := pending["daily_target"]; daily {
			return nil, unsafeDeployment("paper_other_operation_pending")
		}
		if d.committed(pending) {
			return d.cleanupCommitted(ctx, pending, nil, "", nil, nil)
		}
		_ = d.holdOperation(context.WithoutCancel(ctx))
		return nil, unsafeDeployment("paper_recovery_required")
	}
	target, err := d.resolve(request)
	if err != nil {
		return nil, err
	}
	before, err := d.snapshot(ctx, true)
	if err != nil {
		return nil, err
	}
	matches, err := d.switchMatches(ctx, before, target)
	if err != nil {
		return nil, err
	}
	if matches {
		return deploymentSwitchResult(target, true), nil
	}
	if err = d.switchPrecheck(ctx, target, before); err != nil {
		return nil, err
	}
	review, err := d.reviewState(ctx)
	if err != nil {
		return nil, err
	}
	before["review_timer"] = review
	if err = d.requireFlatBeforePause(ctx); err != nil {
		return nil, err
	}
	process, err := deploymentCurrentProcess()
	if err != nil {
		return nil, err
	}
	saved := repairWithout(before)
	saved["release_target"] = recoveryObject{"kind": "trial_switch", "request": request, "request_sha256": target["request_sha256"], "image_digest": recoveryMap(target["context"])["exact_image_digest"], "process": process}
	if err = d.savePending(saved); err != nil {
		return nil, err
	}
	result, err := d.switchApply(ctx, target)
	if err == nil {
		if err = d.clearPending(); err == nil {
			return result, nil
		}
	}
	cause := err
	if saved, _ := d.pending(); d.committed(saved) {
		return committedCleanupResult("paper_trial_committed_cleanup_required"), fail("paper_committed_cleanup_required")
	}
	restored := false
	if !deploymentUnsafeError(cause) {
		saved, _ := d.pending()
		restoreErr := d.abortResumeCommit()
		if restoreErr == nil {
			restoreErr = d.restoreConfiguration(ctx, before, recoveryMap(saved["installed_units"]), true)
		}
		if restoreErr == nil {
			restored = d.removeOperationGate(ctx) == nil
		} else {
			_ = d.holdOperation(context.WithoutCancel(ctx))
		}
	} else {
		_ = d.holdOperation(context.WithoutCancel(ctx))
	}
	failure := d.switchFailure(request, cause, restored)
	if recordErr := d.recordSwitch(ctx, failure); recordErr != nil {
		return failure, cause
	}
	if restored {
		_ = d.clearPending()
	}
	return failure, cause
}
func (d *Deployment) switchApply(ctx context.Context, target recoveryObject) (DeploymentResult, error) {
	if err := d.pause(ctx); err != nil {
		return nil, err
	}
	if err := d.verifyFlat(ctx); err != nil {
		return nil, err
	}
	if err := d.installSwitch(ctx, target); err != nil {
		return nil, err
	}
	if _, err := d.ops(ctx, nil, "paper-trial", "admit", "--receipt", recoveryString(target, "receipt"), "--qa-decision", recoveryString(target, "qa_decision")); err != nil {
		return nil, err
	}
	if err := d.activateTrial(ctx, target); err != nil {
		return nil, err
	}
	state, err := d.snapshot(ctx, false)
	if err != nil {
		return nil, err
	}
	match, err := d.switchMatches(ctx, state, target)
	if err != nil {
		return nil, err
	}
	if !match {
		return nil, fail("paper_switch_terminal_mismatch")
	}
	result := deploymentSwitchResult(target, false)
	if err = d.recordSwitch(ctx, result); err != nil {
		return nil, err
	}
	if err = d.commitTrial(ctx, target); err != nil {
		return nil, err
	}
	return result, nil
}
func (d *Deployment) switchPrecheck(ctx context.Context, target, before recoveryObject) error {
	if recoveryExists(d.gate) {
		return unsafeDeployment("paper_recovery_required")
	}
	c := recoveryMap(target["context"])
	if err := d.switchWindow(recoveryString(c, "trial_date")); err != nil {
		return err
	}
	if err := d.idle(ctx); err != nil {
		return err
	}
	schedule, err := deploymentFixedSchedule(before)
	if err != nil {
		return err
	}
	contexts := recoveryMap(before["contexts"])
	groups := 0
	if schedule != "paused" {
		if contexts[filepath.Join(d.runtime, deploymentContexts[0])] == nil {
			return unsafeDeployment("paper_schedule_without_context")
		}
		groups++
	}
	trial := 0
	for _, name := range recoveryTrialTimers {
		if recoveryMap(recoveryMap(before["timers"])[strings.TrimSuffix(name, ".timer")])["ActiveState"] == "active" {
			trial++
		}
	}
	if trial > 0 {
		if trial != len(recoveryTrialTimers) || contexts[filepath.Join(d.runtime, deploymentContexts[1])] == nil {
			return unsafeDeployment("paper_trial_schedule_partial")
		}
		groups++
	}
	if groups > 1 {
		return unsafeDeployment("paper_mixed_active_schedules")
	}
	if _, err = d.loadCandidate(filepath.Join(d.candidates, filepath.FromSlash(recoveryString(target, "candidate")))); err != nil {
		return err
	}
	capability, err := d.ops(ctx, nil, "paper-trial", "switch-capability")
	if err != nil {
		return err
	}
	version, vok := recoveryInt(capability["configuration_switch_version"])
	files, fok := recoveryInt(capability["configuration_files"])
	if !vok || version != 1 || !fok || files != 5 || capability["image_digest"] != before["image"] {
		return fail("paper_switch_capability_unavailable")
	}
	return nil
}
func (d *Deployment) switchMatches(ctx context.Context, state, target recoveryObject) (bool, error) {
	if recoveryExists(d.gate) && !d.operationGateMatches() {
		return false, nil
	}
	return d.switchMatchesState(ctx, state, target, false)
}
func (d *Deployment) switchMatchesState(ctx context.Context, state, target recoveryObject, paused bool) (bool, error) {
	c := recoveryMap(target["context"])
	if state["image"] != c["exact_image_digest"] || state["configuration"] == nil {
		return false, nil
	}
	pointer, err := recoveryJSON([]byte(recoveryString(state, "configuration")))
	if err != nil || !recoveryEqual(pointer, recoveryObject{"candidate": target["candidate"], "request_sha256": target["request_sha256"]}) {
		return false, nil
	}
	for name, value := range recoveryMap(state["timers"]) {
		expected := "inactive"
		file := "disabled"
		if recoveryHas(recoveryTrialTimers, name+".timer") && !paused {
			expected, file = "active", "enabled"
		}
		if !recoveryEqual(value, recoveryObject{"UnitFileState": file, "ActiveState": expected}) {
			return false, nil
		}
	}
	for path, value := range recoveryMap(state["contexts"]) {
		if strings.HasSuffix(path, deploymentContexts[0]) && value != nil {
			return false, nil
		}
		if strings.HasSuffix(path, deploymentContexts[1]) {
			encoded, ok := value.(string)
			raw, err := base64.StdEncoding.Strict().DecodeString(encoded)
			if !ok || err != nil || recoveryHash(raw) != target["context_sha256"] {
				return false, nil
			}
		}
	}
	release, err := d.ops(ctx, nil, "release", "verify", "--release-id", recoveryString(c, "operational_release_id"))
	if err != nil {
		return false, err
	}
	return release["state"] == "canary", nil
}
func (d *Deployment) installSwitch(ctx context.Context, target recoveryObject) error {
	directory := filepath.Join(d.candidates, filepath.FromSlash(recoveryString(target, "candidate")))
	reloaded, err := d.loadCandidate(directory)
	if err != nil {
		return err
	}
	if !recoveryEqual(reloaded, target) {
		return fail("paper_candidate_changed")
	}
	for _, pair := range [][2]string{{"runtime-control", "workspace/automation/runtime-control"}, {"qa", "workspace/qa"}, {"finalize-results", "workspace/qa/results"}, {"finalize-decisions", "workspace/qa/decisions"}} {
		if err = d.copyTree(filepath.Join(directory, pair[0]), filepath.Join(d.paper, pair[1])); err != nil {
			return err
		}
	}
	if err = d.write(d.pointer, recoveryCanonical(recoveryObject{"candidate": target["candidate"], "request_sha256": target["request_sha256"]})); err != nil {
		return err
	}
	if err = d.applyConfiguration(ctx); err != nil {
		return err
	}
	if err = d.rememberInstalledUnits(); err != nil {
		return err
	}
	return d.removeContexts(nil)
}
func (d *Deployment) activateTrial(ctx context.Context, target recoveryObject) error {
	c := recoveryMap(target["context"])
	release := recoveryString(c, "operational_release_id")
	if err := d.switchWindow(recoveryString(c, "trial_date")); err != nil {
		return err
	}
	if err := d.idle(ctx); err != nil {
		return err
	}
	if err := d.requirePaused(ctx); err != nil {
		return err
	}
	admitted, err := d.ops(ctx, nil, "release", "verify", "--release-id", release)
	if err != nil || admitted["state"] != "canary" {
		return fail("paper_trial_not_admitted")
	}
	source := filepath.Join(d.paper, "workspace/automation/runtime-control/contexts", release+".json")
	raw, err := deploymentRead(source, 128*1024)
	if err != nil || recoveryHash(raw) != target["context_sha256"] {
		return fail("paper_trial_context_changed")
	}
	temporary := filepath.Join(d.runtime, "qualified-single-day-paper-trial-control-context.pending.json")
	if err = d.write(temporary, raw); err != nil {
		return err
	}
	defer os.Remove(temporary)
	if _, err = d.runtimeCall(ctx, "paper-day", "rehearse-control", "--task-context", "/var/lib/aiql/"+filepath.Base(temporary)); err != nil {
		return err
	}
	if err = d.switchWindow(recoveryString(c, "trial_date")); err != nil {
		return err
	}
	for _, dir := range []string{d.runtime, d.mirror} {
		if err = d.write(filepath.Join(dir, deploymentContexts[1]), raw); err != nil {
			return err
		}
	}
	// Persistent timers may wake immediately. Keep the existing admission Gate
	// closed until the exact configured pair and its final audit are confirmed.
	if err = d.claimOperationGate(ctx); err != nil {
		return err
	}
	if _, err = d.call(ctx, append([]string{"systemctl", "enable", "--now"}, recoveryTrialTimers...), nil, "paper_trial_enable_failed", false); err != nil {
		return err
	}
	for _, name := range recoveryTrialTimers {
		unit, err := d.unit(ctx, name)
		if err != nil || unit["UnitFileState"] != "enabled" || unit["ActiveState"] != "active" {
			return fail("paper_trial_enable_unverified")
		}
	}
	return nil
}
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
	hidden := contextPath + ".switch-probe"
	if recoveryExists(hidden) {
		raw, err := deploymentRead(hidden, 128*1024)
		expected, decodeErr := base64.StdEncoding.Strict().DecodeString(recoveryString(recoveryMap(before["contexts"]), contextPath))
		if err != nil || decodeErr != nil || recoveryExists(contextPath) || string(raw) != string(expected) {
			return unsafeDeployment("paper_interrupted_probe_changed")
		}
		if err = os.Rename(hidden, contextPath); err != nil {
			return err
		}
	}
	image, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil || strings.TrimSpace(string(image)) != before["image"] {
		return unsafeDeployment("paper_restore_image_changed")
	}
	if daily {
		if before["selector"] == nil {
			_ = os.Remove(d.selector)
		} else {
			raw, err := base64.StdEncoding.Strict().DecodeString(recoveryString(before, "selector"))
			if err != nil {
				return err
			}
			if err = d.write(d.selector, raw); err != nil {
				return err
			}
		}
	}
	if before["configuration"] == nil {
		_ = os.Remove(d.pointer)
	} else if err = d.write(d.pointer, []byte(recoveryString(before, "configuration"))); err != nil {
		return err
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
	trialActive := false
	for _, name := range recoveryTrialTimers {
		trialActive = trialActive || recoveryMap(recoveryMap(before["timers"])[strings.TrimSuffix(name, ".timer")])["ActiveState"] == "active"
	}
	if trialActive {
		if _, err = d.runtimeCall(ctx, "paper-day", "rehearse-control", "--task-context", "/var/lib/aiql/"+deploymentContexts[1]); err != nil {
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
	if len(saved) != 4 {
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
func deploymentSwitchResult(target recoveryObject, replayed bool) DeploymentResult {
	c := recoveryMap(target["context"])
	return DeploymentResult{"status": "configured_for_one_trial_day", "configured": true, "strategy_id": c["eligible_strategy_id"], "strategy_version": c["eligible_strategy_version"], "trial_date": c["trial_date"], "image_digest": c["exact_image_digest"], "configuration_sha256": target["request_sha256"], "idempotent_replay": replayed, "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "live_effect": "none"}
}
func (d *Deployment) switchFailure(request recoveryObject, cause error, restored bool) DeploymentResult {
	status := "recovery_required"
	if restored {
		status = "switch_failed_original_restored"
	}
	return DeploymentResult{"status": status, "configured": false, "original_restored": restored, "strategy_id": request["strategy_id"], "strategy_version": request["strategy_version"], "trial_date": request["trial_date"], "reason": deploymentCode(cause), "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "live_effect": "none"}
}
