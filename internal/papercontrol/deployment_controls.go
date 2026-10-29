package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"time"
)

var staleTaskPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

func (d *Deployment) noPendingControl() error {
	for _, name := range []string{"paper-switch.pending.json", "portfolio-repair.pending.json", "host-control-install.pending.json"} {
		if recoveryExists(filepath.Join(d.cfg.StateDir, name)) {
			return fail("paper_other_operation_pending")
		}
	}
	return nil
}

func (d *Deployment) ActivateDaily(ctx context.Context, release, option string) (DeploymentResult, error) {
	if !repairIdent.MatchString(release) {
		return nil, fail("paper_candidate_release_invalid")
	}
	request := release + "/paused-repair-" + d.recovery.now().Format(time.DateOnly)
	switch {
	case option == "":
	case option == "keep-paused":
		request = release + "/paused-validation-" + d.recovery.now().Format(time.DateOnly)
	case strings.HasPrefix(option, "night-input-"):
		request = release + "/paused-night-repair-" + strings.TrimPrefix(option, "night-input-")
	default:
		return nil, fail("paper_activation_option_invalid")
	}
	return d.Migrate(ctx, request)
}
func (d *Deployment) UpdateSelector(ctx context.Context, encoded string) (DeploymentResult, error) {
	if len(encoded) < 1 || len(encoded) > 44000 || !recoveryEncoded.MatchString(encoded) {
		return nil, fail("paper_selector_request_invalid")
	}
	raw, err := base64.RawURLEncoding.Strict().DecodeString(encoded)
	if err != nil || len(raw) > 32768 {
		return nil, fail("paper_selector_request_invalid")
	}
	if _, err = recoveryJSON(raw); err != nil {
		return nil, fail("paper_selector_request_invalid")
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = d.selectorWindow(); err != nil {
		return nil, err
	}
	if err = d.noPendingControl(); err != nil {
		return nil, err
	}
	if err = d.canonicalize(); err != nil {
		return nil, err
	}
	path := filepath.Join(d.runtime, "selector.pending.json")
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return nil, fail("paper_selector_pending_busy")
	}
	defer func() { _ = os.Chmod(path, 0600); _ = os.Remove(path) }()
	_, err = file.Write(raw)
	if err == nil {
		err = file.Sync()
	}
	if err == nil && runtime.GOOS != "windows" && os.Geteuid() == 0 {
		err = file.Chown(0, 10001)
	}
	if err == nil {
		err = file.Chmod(0440)
	}
	closeErr := file.Close()
	if err == nil {
		err = closeErr
	}
	if err != nil {
		return nil, fail("paper_selector_stage_failed")
	}
	result, err := d.object(ctx, []string{"docker", "exec", d.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "selector-config", "--db", "/var/lib/aiql/runtime.sqlite3", "--selector-file", "/var/lib/aiql/selector.pending.json"}, nil, "paper_selector_rejected", false)
	if err != nil {
		return nil, err
	}
	if result["status"] != "validated" || result["version"] != "2.0.0" || result["sha256"] != recoveryHash(raw) || result["live_effect"] != "none" {
		return nil, fail("paper_selector_validation_invalid")
	}
	current, err := deploymentRead(path, 32768)
	if err != nil || recoveryHash(current) != recoveryHash(raw) {
		return nil, fail("paper_selector_stage_changed")
	}
	if err = d.selectorWindow(); err != nil {
		return nil, err
	}
	if err = d.write(d.selector, current); err != nil {
		return nil, err
	}
	return DeploymentResult{"status": "validated", "version": result["version"], "sha256": result["sha256"], "live_effect": "none"}, nil
}

// selectorWindow keeps selector data changes out of the day session: the
// premarket decision reads the selector, so it may only change before 08:15 or
// after the session. Daily migrations no longer carry this window (see
// workspace/decisions/2026-10-29-paper-migration-window-removed.md).
func (d *Deployment) selectorWindow() error {
	clock := d.recovery.now().Format("15:04")
	if !(clock < "08:15" || clock > "13:59") {
		return fail("paper_selector_window_invalid")
	}
	return nil
}

// SelectStrategy preserves the existing bounded daily selection-source
// contract. It does not switch to a Trial context or select a strategy itself.
func (d *Deployment) SelectStrategy(ctx context.Context, encoded string) (DeploymentResult, error) {
	if len(encoded) < 1 || len(encoded) > 2800 || !recoveryEncoded.MatchString(encoded) {
		return nil, fail("paper_selection_request_invalid")
	}
	raw, err := base64.RawURLEncoding.Strict().DecodeString(encoded)
	if err != nil {
		return nil, fail("paper_selection_request_invalid")
	}
	request, err := recoveryJSON(raw)
	if err != nil || len(request) != 4 || !recoveryHas([]string{"manual", "ai"}, recoveryString(request, "selection_mode")) {
		return nil, fail("paper_selection_request_invalid")
	}
	strategy, version, day := recoveryString(request, "strategy_id"), recoveryString(request, "strategy_version"), recoveryString(request, "trial_date")
	_, strategyString := request["strategy_id"].(string)
	_, versionString := request["strategy_version"].(string)
	validSource := request["selection_mode"] == "ai" && strategy == "" && version == "" || request["selection_mode"] == "manual" && (strategy == "cash" && version == "" || deploymentStrategyID.MatchString(strategy) && deploymentVersion.MatchString(version))
	if !strategyString || !versionString || !validSource {
		return nil, fail("paper_selection_request_invalid")
	}
	if parsed, err := time.Parse(time.DateOnly, day); err != nil || parsed.Format(time.DateOnly) != day {
		return nil, fail("paper_selection_request_invalid")
	}
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = d.noPendingControl(); err != nil {
		return nil, err
	}
	result, err := d.runtimeCall(ctx, "paper-day", "selection-source", "--task-context", "/var/lib/aiql/"+deploymentContexts[0], "--trading-date", day, "--selection-mode", recoveryString(request, "selection_mode"), "--strategy-id", strategy, "--strategy-version", version)
	if err != nil {
		return nil, err
	}
	if result["status"] != "selection_requested" || result["trading_date"] != day || result["live_effect"] != "none" {
		return nil, unsafeDeployment("paper_selection_terminal_unknown")
	}
	if _, ok := result["idempotent_replay"].(bool); !ok {
		return nil, unsafeDeployment("paper_selection_terminal_unknown")
	}
	return DeploymentResult{"status": result["status"], "trading_date": day, "idempotent_replay": result["idempotent_replay"], "live_effect": "none"}, nil
}
func (d *Deployment) RecoverStaleContext(ctx context.Context) (DeploymentResult, error) {
	unlock, err := d.lock(ctx)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err = d.noPendingControl(); err != nil {
		return nil, err
	}
	if recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return nil, fail("runtime_terminal_unknown")
	}
	if err = d.canonicalize(); err != nil {
		return nil, err
	}
	if err = d.requirePaused(ctx); err != nil {
		return nil, err
	}
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	if err = d.liveStopped(ctx); err != nil {
		return nil, err
	}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			if recoveryExists(filepath.Join(dir, name)) {
				return nil, fail("paper_stale_cleanup_active_context_present")
			}
		}
	}
	contextPath := filepath.Join(d.paper, "workspace/automation/agent-paper-broker-context.json")
	marketPath := filepath.Join(d.paper, "workspace/automation/agent-paper-market-context.json")
	raw, err := deploymentRead(contextPath, 128*1024)
	if err != nil {
		return nil, fail("paper_stale_context_unavailable")
	}
	value, err := recoveryJSON(raw)
	products, ok := value["products"].([]any)
	ttl, good := recoveryInt(value["execution_authorization_ttl_minutes"])
	if err != nil || !staleTaskPattern.MatchString(recoveryString(value, "task_id")) || value["mode"] != "simulation" || value["status"] != "active" || value["test_only"] != true || value["trading"] != true || !ok || len(products) != 1 || products[0] != "TMF" || !good || ttl != 15 {
		return nil, fail("paper_stale_context_invalid")
	}
	marketHash := ""
	if recoveryExists(marketPath) {
		market, err := deploymentRead(marketPath, 128*1024)
		if err != nil {
			return nil, err
		}
		marketHash = recoveryHash(market)
	}
	gate, err := d.recovery.gateObservation()
	if err != nil {
		return nil, err
	}
	if err = d.verifyFlat(ctx); err != nil {
		return nil, err
	}
	safety, err := d.recovery.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return nil, err
	}
	defer safety()
	if recoveryExists(filepath.Join(d.cfg.StateDir, "runtime-command.pending.json")) {
		return nil, fail("runtime_terminal_unknown")
	}
	if err = d.requirePaused(ctx); err != nil {
		return nil, err
	}
	if err = d.idle(ctx); err != nil {
		return nil, err
	}
	currentGate, err := d.recovery.gateObservation()
	if err != nil || !recoveryGateEqual(gate, currentGate) {
		return nil, fail("safety_gate_changed")
	}
	current, err := deploymentRead(contextPath, 128*1024)
	if err != nil || recoveryHash(current) != recoveryHash(raw) {
		return nil, fail("paper_stale_context_changed")
	}
	if marketHash != "" {
		current, err = deploymentRead(marketPath, 128*1024)
		if err != nil || recoveryHash(current) != marketHash {
			return nil, fail("paper_stale_context_changed")
		}
	} else if recoveryExists(marketPath) {
		return nil, fail("paper_stale_context_changed")
	}
	for _, name := range deploymentContexts {
		for _, dir := range []string{d.runtime, d.mirror} {
			if recoveryExists(filepath.Join(dir, name)) {
				return nil, fail("paper_stale_cleanup_active_context_present")
			}
		}
	}
	if err = os.Remove(contextPath); err != nil {
		return nil, fail("paper_stale_context_remove_failed")
	}
	if marketHash != "" {
		if err = os.Remove(marketPath); err != nil {
			return nil, fail("paper_stale_context_remove_failed")
		}
	}
	return DeploymentResult{"status": "stale_context_removed", "position_contracts": 0, "simulation": true, "live_effect": "none"}, nil
}
