package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"strings"
	"time"
)

const modelCleanupBudget = 10 * time.Second
const modelContainerProjection = `{"id":{{json .Id}},"name":{{json .Name}},"labels":{{json .Config.Labels}}}`

type modelContainer struct {
	ID     string            `json:"id"`
	Name   string            `json:"name"`
	Labels map[string]string `json:"labels"`
}

func modelOperationID(invocation string, args []string) string {
	raw, _ := json.Marshal(struct {
		Invocation string   `json:"invocation"`
		Arguments  []string `json:"arguments"`
	}{invocation, args})
	hash := sha256.Sum256(raw)
	return hex.EncodeToString(hash[:])[:32]
}

func modelContainerName(component, operation string) string {
	return "aiql-paper-" + component + "-" + operation
}

func modelCleanupFailure(err error) bool {
	var failure *Failure
	return errors.As(err, &failure) && strings.HasPrefix(failure.Code, "model_cleanup_")
}

// runModelCapability exposes neither model stdout nor provider diagnostics.
// Its only product is the already-scoped output artifact consumed by Decide.
func (c *Controller) runModelCapability(ctx context.Context, timeout time.Duration, args ...string) (CommandResult, error) {
	if c == nil || ctx == nil || c.cfg.Runner == nil {
		return CommandResult{}, fail("model_process_configuration_invalid")
	}
	invocation := c.cfg.Configuration["INVOCATION_ID"]
	if !controlInvocation(invocation) {
		return CommandResult{}, fail("model_process_invocation_invalid")
	}
	return c.runModelAs(ctx, invocation, timeout, args...)
}

// runModelAs runs one model attempt within the given invocation's cleanup
// scope: the systemd worker's invocation for Decide and the Trial, a fresh
// nonce for an isolated rehearsal.
func (c *Controller) runModelAs(ctx context.Context, invocation string, timeout time.Duration, args ...string) (result CommandResult, resultErr error) {
	if c == nil || ctx == nil || c.cfg.Runner == nil || timeout <= 0 || timeout > 8*time.Minute || len(args) < 6 || len(args) > 7 || args[0] != "premarket" && args[0] != "intraday" || args[1] != "runtime" && args[1] != "codex" && args[1] != "fallback" {
		return result, fail("model_process_configuration_invalid")
	}
	if !controlInvocation(invocation) {
		return result, fail("model_process_invocation_invalid")
	}
	for _, arg := range args {
		if arg == "" {
			return result, fail("model_process_configuration_invalid")
		}
	}
	if len(args) == 7 && (args[1] != "fallback" || !recoveryHas([]string{"chooser_unavailable", "selection_rejected", "input_unavailable", "deadline"}, args[6])) {
		return result, fail("model_process_configuration_invalid")
	}
	operation := modelOperationID(invocation, args)
	// A command this controller already lost stays lost; the worker's own
	// outcome is classified from what happens from here on.
	prior := c.commandLost
	c.commandLost = false
	defer func() {
		result.Stdout, result.Stderr = nil, nil
		if err := c.cleanupModelOperation(ctx, invocation, operation); err != nil {
			// A container the owner could not remove is a terminal nobody saw.
			c.commandLost = true
			result.ExitCode = 1
			resultErr = err
			c.recovery.emit("decision.model_cleanup", safeReason(err, "model_cleanup_failed"), 1, nil)
		}
		c.commandLost = c.commandLost || prior
	}()
	run, err := runDecisionModel(c, ctx, timeout, operation, invocation, args)
	result.ExitCode = run.ExitCode
	if result.ExitCode < 0 || result.ExitCode > 255 {
		result.ExitCode = 1
	}
	// A worker whose container command ended without a result, a cut request
	// or a runner failure is an interruption; the worker's own classified
	// refusals (no usable key, an incomplete picture) keep their public code.
	var failure *Failure
	if ctx.Err() != nil || c.commandLost || err != nil && !errors.As(err, &failure) {
		result.ExitCode = 1
		return result, fail("model_process_interrupted")
	}
	if err != nil {
		result.ExitCode = 1
		if failure.Code == "model_process_interrupted" || !publicCodePattern.MatchString(failure.Code) {
			return result, fail("model_process_interrupted")
		}
		return result, err
	}
	if run.ExitCode != 0 {
		return result, fail("model_process_failed")
	}
	return result, nil
}

func (c *Controller) inspectModelContainer(ctx context.Context, target string) (modelContainer, bool, error) {
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"inspect", "--type", "container", "--format", modelContainerProjection, target}, Timeout: 2 * time.Second})
	if err != nil {
		return modelContainer{}, false, fail("model_cleanup_unavailable")
	}
	if result.ExitCode != 0 {
		message := strings.TrimSpace(string(result.Stderr))
		if result.ExitCode == 1 && (message == "Error: No such object: "+target || message == "Error: No such container: "+target || message == "Error response from daemon: No such container: "+target) {
			return modelContainer{}, false, nil
		}
		return modelContainer{}, false, fail("model_cleanup_unavailable")
	}
	var container modelContainer
	if len(result.Stdout) > 8*1024 || decodeObject(result.Stdout, &container) != nil || !recoverySHA.MatchString(container.ID) {
		return container, false, fail("model_cleanup_evidence_invalid")
	}
	return container, true, nil
}

func (c *Controller) removeOwnedModelContainer(ctx context.Context, target, invocation, operation, component string) error {
	container, found, err := c.inspectModelContainer(ctx, target)
	if err != nil || !found {
		return err
	}
	if operation == "" {
		operation = container.Labels["aiql.paper.operation"]
	}
	name := modelContainerName(component, operation)
	if !controlInvocation(operation) || container.Labels["aiql.paper.operation"] != operation || container.Labels["aiql.paper.invocation"] != invocation || container.Labels["aiql.paper.component"] != component || container.Name != "/"+name && container.Name != name || recoverySHA.MatchString(target) && container.ID != target {
		return fail("model_cleanup_owner_mismatch")
	}
	// Delete the inspected immutable ID, not a name that another process can
	// replace between inspection and removal.
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"rm", "-f", container.ID}, Timeout: 2 * time.Second})
	if err != nil {
		return fail("model_cleanup_unavailable")
	}
	if result.ExitCode != 0 {
		message := strings.TrimSpace(string(result.Stderr))
		if result.ExitCode == 1 && (message == "Error: No such container: "+container.ID || message == "Error response from daemon: No such container: "+container.ID) {
			return nil
		}
		return fail("model_cleanup_failed")
	}
	return nil
}

func (c *Controller) cleanupModelOperation(parent context.Context, invocation, operation string) error {
	ctx, cancel := context.WithTimeout(context.WithoutCancel(parent), modelCleanupBudget)
	defer cancel()
	var first error
	for _, component := range []string{"decision", "proxy"} {
		if err := c.removeOwnedModelContainer(ctx, modelContainerName(component, operation), invocation, operation, component); err != nil && first == nil {
			first = err
		}
	}
	return first
}

// CleanupWorker is the ExecStopPost path, including after SIGKILL. It does not
// need a live Context and enumerates only the exact invocation's two components.
func (c *Controller) CleanupWorker(parent context.Context, invocation string) (Outcome, error) {
	if c == nil || parent == nil || c.cfg.Runner == nil || !controlInvocation(invocation) {
		return Outcome{}, fail("model_cleanup_invocation_invalid")
	}
	out := c.outcome("cleanup-worker", "failed", "", Binding{})
	ctx, cancel := context.WithTimeout(context.WithoutCancel(parent), modelCleanupBudget)
	defer cancel()
	type target struct{ id, component string }
	targets := []target{}
	seen := map[string]bool{}
	for _, component := range []string{"decision", "proxy"} {
		result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"ps", "-a", "--no-trunc", "--filter", "label=aiql.paper.invocation=" + invocation, "--filter", "label=aiql.paper.component=" + component, "--format", "{{.ID}}"}, Timeout: 2 * time.Second})
		if err != nil || result.ExitCode != 0 {
			return out, fail("model_cleanup_inventory_unavailable")
		}
		if len(result.Stdout) > 8*65 {
			return out, fail("model_cleanup_inventory_invalid")
		}
		for _, id := range strings.Fields(string(result.Stdout)) {
			if !recoverySHA.MatchString(id) || seen[id] || len(targets) >= 8 {
				return out, fail("model_cleanup_inventory_invalid")
			}
			seen[id] = true
			targets = append(targets, target{id, component})
		}
	}
	var first error
	for _, target := range targets {
		if err := c.removeOwnedModelContainer(ctx, target.id, invocation, "", target.component); err != nil && first == nil {
			first = err
		}
	}
	if first != nil {
		out.Reason = safeReason(first, "model_cleanup_failed")
		return out, first
	}
	out.Status = "cleaned"
	out.ObservedAt = c.now()
	return out, nil
}
