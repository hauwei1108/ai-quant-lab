package papercontrol

import (
	"context"
	"crypto/rand"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// The same-runtime validation batch: the native lifecycle tests in an isolated
// container, a real read-only Broker snapshot, and the paired premarket and
// intraday input rehearsals against the running Paper's own Context, with the
// runtime binding (Context bytes, image pointer, running image, Broker
// release, pause) proven unchanged before and after. It never grants
// transaction authority and never completes a cycle.

var validationNonceAlphabet = []byte("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789")

func validationQAName() (string, error) {
	raw := make([]byte, 12)
	if _, err := rand.Read(raw); err != nil {
		return "", fail("capability_nonce_unavailable")
	}
	for i := range raw {
		raw[i] = validationNonceAlphabet[int(raw[i])%len(validationNonceAlphabet)]
	}
	return "validation-" + string(raw), nil
}

var validationPID = regexp.MustCompile(`^[1-9][0-9]*$`)

// brokerServing proves the Host Broker serves exactly the expected release:
// the current link names it and the running gateway process works in it.
func (c *Controller) brokerServing(ctx context.Context, expected string) bool {
	broker := newHostBroker(c.cfg)
	current, err := hostRun(ctx, c.cfg, "broker_image_unknown", 5*time.Second, "readlink", "-f", broker.current)
	if err != nil || filepath.Base(string(current)) != expected {
		return false
	}
	pid, err := hostRun(ctx, c.cfg, "broker_process_unknown", 5*time.Second, "systemctl", "show", hostBrokerUnit, "--property=MainPID", "--value")
	if err != nil || !validationPID.MatchString(string(pid)) {
		return false
	}
	directory, err := hostRun(ctx, c.cfg, "broker_process_unknown", 5*time.Second, "readlink", "-f", "/proc/"+string(pid)+"/cwd")
	return err == nil && string(directory) == filepath.Join(broker.releases, expected)
}

func validationContextSHA(path string) string {
	raw, err := readBounded(path, 1024*1024)
	if err != nil || len(raw) == 0 {
		return "absent"
	}
	return recoveryHash(raw)
}

func validationModelService(mode string) string {
	switch mode {
	case "runtime":
		return "observed"
	case "fallback":
		return "unavailable_fallback_used"
	}
	return "not_observed"
}

// portfolioValidationBatch runs every validation group on the running Paper,
// which must be paused and healthy and must run exactly the expected image.
// Each group's result stands on its own; the batch passes only when all do.
func (c *Controller) portfolioValidationBatch(ctx context.Context, expected string) (recoveryObject, error) {
	if !recoverySHA.MatchString(expected) {
		return nil, fail("portfolio_validation_arguments_invalid")
	}
	if _, err := c.validationPaused(ctx); err != nil {
		return nil, err
	}
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil || strings.TrimPrefix(image, "sha256:") != expected {
		return nil, fail("portfolio_validation_image_mismatch")
	}
	running, err := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.Image}}", c.cfg.Paper)
	if err != nil || string(running) != image {
		return nil, fail("portfolio_validation_image_mismatch")
	}
	if live, err := hostRun(ctx, c.cfg, "live_state_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"); err == nil && string(live) == "running" {
		return nil, fail("live_not_stopped")
	}
	if !c.brokerServing(ctx, expected) {
		return nil, fail("portfolio_validation_broker_mismatch")
	}
	contextHost := filepath.Join(c.paperRoot(), "runtime", deploymentContexts[0])
	contextBefore := validationContextSHA(contextHost)
	native := recoveryObject{"status": "failed", "reason": "native_batch_failed"}
	nativeResult, runErr := c.runContainerCommand(ctx, Command{Name: "docker", Args: []string{"run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", "512m", "--cpus", "1.5", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--env", "AIQL_VALIDATION_REPOSITORY_ROOT=" + containerRepository, "--entrypoint", "/opt/venv/bin/python", image, "-B", containerRepository + "/scripts/check-paper.py", "--native", "--json"}, Timeout: 420 * time.Second, ExtraFiles: []*os.File{}})
	if runErr == nil && nativeResult.ExitCode == 0 {
		var value recoveryObject
		if DecodeLastObject(nativeResult.Stdout, &value) == nil && value["status"] == "passed" && value["scope"] == "isolated_native_lifecycle" && value["external_orders_submitted"] == false && value["paper_changed"] == false && value["live_effect"] == "none" {
			native = value
		}
	}
	snapshot := recoveryObject{"status": "failed", "reason": "read_only_snapshot_failed"}
	if value, err := c.validationSnapshot(ctx); err == nil {
		if object, ok := value.(map[string]any); ok {
			snapshot = recoveryObject(object)
		}
	}
	premarket, intraday := "not_run", "not_run"
	premarketMode, intradayMode := "unknown", "unknown"
	inputReason := ""
	diagnostics := recoveryObject{}
	if contextBefore != "absent" {
		release := ""
		if raw, err := readBounded(contextHost, 1024*1024); err == nil {
			if value, err := recoveryJSON(raw); err == nil {
				release = recoveryString(value, "operational_release_id")
			}
		}
		qaBase := filepath.Join(c.paperRoot(), "exports", "agent-paper-inputs", "qa")
		qaID, nonceErr := validationQAName()
		qaRoot := filepath.Join(qaBase, qaID)
		setup := rehearsalReleaseID.MatchString(release) && nonceErr == nil && ownedDirectory(c.paperRoot(), qaBase, 0o770, runtimeImageUID, runtimeImageUID) == nil && ownedDirectory(c.paperRoot(), qaRoot, 0o770, runtimeImageUID, runtimeImageUID) == nil
		if setup {
			defer func() {
				if info, err := os.Lstat(qaRoot); err == nil && info.Mode()&os.ModeSymlink == 0 {
					_ = os.RemoveAll(qaRoot)
				}
			}()
			for _, phase := range []string{"premarket", "intraday"} {
				if phase == "intraday" && premarket != "passed" {
					continue
				}
				report, err := c.rehearseDecision(ctx, phase, decisionContextPath, contextHost, release, true, qaID)
				result := "passed"
				if err != nil {
					result = "failed"
				}
				diagnostics[phase] = recoveryObject{"failure_stage": report.failureStage, "error_code": report.errorCode}
				if phase == "premarket" {
					premarket, premarketMode = result, report.mode
				} else {
					intraday, intradayMode = result, report.mode
				}
			}
		} else {
			premarket, inputReason = "failed", "input_setup_failed"
		}
	}
	binding := "passed"
	if after := validationContextSHA(contextHost); after != contextBefore {
		binding = "failed"
	}
	if pointer, err := deploymentPointer(c.cfg, "paper"); err != nil || pointer != image {
		binding = "failed"
	}
	if running, err := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.Image}}", c.cfg.Paper); err != nil || string(running) != image {
		binding = "failed"
	}
	if !c.brokerServing(ctx, expected) {
		binding = "failed"
	}
	if _, err := c.validationPaused(ctx); err != nil {
		binding = "failed"
	}
	bindingReason := ""
	if binding == "failed" {
		bindingReason = "runtime_binding_changed"
	}
	premarketReason := ""
	switch {
	case inputReason != "":
		premarketReason = inputReason
	case premarket == "not_run":
		premarketReason = "active_context_missing"
	case premarket == "failed":
		premarketReason = "input_rehearsal_failed"
	}
	intradayReason := ""
	switch {
	case intraday == "not_run" && premarket == "failed":
		intradayReason = "premarket_rehearsal_failed"
	case intraday == "not_run":
		intradayReason = "active_context_missing"
	case intraday == "failed":
		intradayReason = "input_rehearsal_failed"
	}
	premarketGroup := recoveryObject{"status": premarket, "model_service": validationModelService(premarketMode), "reason": premarketReason}
	intradayGroup := recoveryObject{"status": intraday, "model_service": validationModelService(intradayMode), "reason": intradayReason}
	for key, value := range recoveryMap(diagnostics["premarket"]) {
		premarketGroup[key] = value
	}
	for key, value := range recoveryMap(diagnostics["intraday"]) {
		intradayGroup[key] = value
	}
	groups := recoveryObject{"native": native, "broker_snapshot": snapshot, "binding": recoveryObject{"status": binding, "reason": bindingReason}, "premarket_input": premarketGroup, "intraday_input": intradayGroup}
	status := "passed"
	for _, group := range groups {
		if recoveryMap(group)["status"] != "passed" {
			status = "incomplete_or_failed"
		}
	}
	value := recoveryObject{"scope": "same_runtime_validation", "image_digest": image, "groups": groups, "status": status, "transaction_authority": false, "paper_changed": false, "full_cycle_completed": false, "live_effect": "none"}
	if status != "passed" {
		return value, fail("portfolio_validation_failed")
	}
	return value, nil
}

func validationExitText(exit int) string { return strconv.Itoa(exit) }
