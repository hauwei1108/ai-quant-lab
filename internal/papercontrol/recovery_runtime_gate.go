package papercontrol

import (
	"bytes"
	"context"
	"path/filepath"
	"strings"
	"time"
)

func validResumeIntentPrefix(value, binding recoveryObject) bool {
	if value["purpose"] != "portfolio_resume_intent" || len(value) != 7 {
		return false
	}
	if _, err := hexDecodeNonce(recoveryString(value, "nonce")); err != nil {
		return false
	}
	stamp, ok := recoveryInt(value["owned_stamp_ns"])
	if !ok || stamp <= 0 {
		return false
	}
	for _, key := range repairBindingKeys {
		if !recoveryEqual(value[key], binding[key]) {
			return false
		}
	}
	return true
}

// RuntimeUnknownGateRecord is appended to the one existing Gate by a producer
// whose container-side process has no verified terminal result. It grants no
// recovery or trading authority and never overwrites another Gate owner.
func RuntimeUnknownGateRecord(containerID, reason string, at time.Time) ([]byte, error) {
	if !recoverySHA.MatchString(containerID) || !recoveryHas([]string{"command_timeout", "service_killed", "result_unknown"}, reason) || at.IsZero() {
		return nil, fail("runtime_unknown_record_invalid")
	}
	return recoveryCanonical(recoveryObject{"gate_record_schema_version": 1, "purpose": "portfolio_runtime_unknown", "container_id": containerID, "reason": reason, "observed_at": at.Format(time.RFC3339Nano)}), nil
}
func parseRuntimeUnknownGate(raw []byte, binding recoveryObject) ([]string, bool, error) {
	lines := bytes.Split(bytes.TrimSpace(raw), []byte("\n"))
	ids := []string{}
	prefixAllowed := true
	for index, line := range lines {
		line = bytes.TrimSpace(line)
		if len(line) == 0 {
			continue
		}
		value, err := recoveryJSON(line)
		if err == nil && value["purpose"] == "portfolio_runtime_unknown" {
			version, ok := recoveryInt(value["gate_record_schema_version"])
			_, timeErr := time.Parse(time.RFC3339Nano, recoveryString(value, "observed_at"))
			id := recoveryString(value, "container_id")
			if len(value) != 5 || !ok || version != 1 || !recoverySHA.MatchString(id) || !recoveryHas([]string{"command_timeout", "service_killed", "result_unknown"}, recoveryString(value, "reason")) || timeErr != nil {
				return nil, true, fail("runtime_unknown_record_invalid")
			}
			if !recoveryHas(ids, id) {
				ids = append(ids, id)
			}
			continue
		}
		if index != 0 {
			prefixAllowed = false
			continue
		}
		if string(line) == "go_paper_safety_in_progress" {
			continue
		}
		if err == nil && validResumeIntentPrefix(value, binding) {
			continue
		}
		prefixAllowed = false
	}
	if len(ids) == 0 {
		return nil, false, nil
	}
	if !prefixAllowed || len(ids) > 8 {
		return nil, true, fail("recovery_gate_present")
	}
	return ids, true, nil
}
func (r *Recovery) currentContainerID(ctx context.Context) (string, error) {
	raw, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.Id}}|{{.State.Running}}", r.cfg.Paper}, "runtime_generation_unknown", 3*time.Second)
	if err != nil {
		return "", err
	}
	parts := strings.Split(string(raw), "|")
	if len(parts) != 2 || !recoverySHA.MatchString(parts[0]) || parts[1] != "true" {
		return "", fail("runtime_generation_unknown")
	}
	return parts[0], nil
}
func (r *Recovery) proveRuntimeGeneration(ctx context.Context, ids []string) (string, error) {
	current, err := r.currentContainerID(ctx)
	if err != nil {
		return "", err
	}
	for _, id := range ids {
		if id == current {
			return "", fail("runtime_generation_not_replaced")
		}
		raw, err := r.command(ctx, []string{"docker", "ps", "-a", "--no-trunc", "--filter", "id=" + id, "--format", "{{.ID}}|{{.State}}"}, "runtime_generation_unknown", 3*time.Second)
		if err != nil {
			return "", err
		}
		if len(raw) == 0 {
			continue
		}
		parts := strings.Split(string(raw), "|")
		if len(parts) != 2 || parts[0] != id || !recoveryHas([]string{"exited", "dead", "created"}, parts[1]) {
			return "", fail("runtime_generation_not_stopped")
		}
	}
	return current, nil
}
func (r *Recovery) RuntimeGenerationProof(ctx context.Context) (RecoveryResult, error) {
	binding, _, err := r.bindings(ctx)
	if err != nil {
		return nil, err
	}
	ids := []string{}
	found := false
	if recoveryExists(r.gate) {
		raw, readErr := recoveryRead(r.gate, 4096)
		if readErr != nil {
			return nil, readErr
		}
		ids, found, err = parseRuntimeUnknownGate(raw, binding)
		if err != nil {
			return nil, err
		}
	}
	command, _, commandFound, err := runtimeCommandObservation(filepath.Join(r.host, "runtime-command.pending.json"))
	if err != nil {
		return nil, err
	}
	if commandFound {
		found = true
		if !recoveryHas(ids, command.ContainerID) {
			ids = append(ids, command.ContainerID)
		}
	}
	if !found {
		return RecoveryResult{"status": "not_required", "transaction_authority": false, "live_effect": "none"}, nil
	}
	id, err := r.proveRuntimeGeneration(ctx, ids)
	if err != nil {
		return nil, err
	}
	return RecoveryResult{"status": "runtime_generation_replaced", "container_id": id, "prior_generations": len(ids), "transaction_authority": false, "live_effect": "none"}, nil
}

func (r *Recovery) checkRuntimeCommand(remove bool) error {
	path := filepath.Join(r.host, "runtime-command.pending.json")
	_, stamp, found, err := runtimeCommandObservation(path)
	if err != nil {
		return err
	}
	if r.runtimeCommandStamp == nil {
		if found {
			return fail("runtime_command_changed")
		}
		return nil
	}
	if !found || !recoveryGateEqual(stamp, r.runtimeCommandStamp) {
		return fail("runtime_command_changed")
	}
	if remove {
		return removeRuntimeCommandIntent(path, r.runtimeCommandStamp)
	}
	return nil
}

func (r *Recovery) projectRuntimeTerminal(result RecoveryResult) {
	if recoveryExists(filepath.Join(r.host, "runtime-command.pending.json")) {
		result["safe_for_resume"] = false
		result["runtime_terminal"] = "unknown"
	}
}
