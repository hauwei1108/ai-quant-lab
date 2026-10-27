package papercontrol

import (
	"context"
	"os"
	"strings"
	"time"
)

func (d *Deployment) imageContainerID(ctx context.Context) (string, error) {
	raw, err := d.recovery.command(ctx, []string{"docker", "inspect", "--format", "{{.Id}}|{{.State.Running}}", d.cfg.Paper}, "runtime_generation_unknown", 3*time.Second)
	if err != nil {
		return "", err
	}
	parts := strings.Split(string(raw), "|")
	if len(parts) != 2 || !recoverySHA.MatchString(parts[0]) || !recoveryHas([]string{"true", "false"}, parts[1]) {
		return "", fail("runtime_generation_unknown")
	}
	return parts[0], nil
}
func (d *Deployment) recordImageMutation(ctx context.Context, started bool) error {
	pending, err := d.pending()
	if err != nil {
		return err
	}
	key, operation := deploymentOperation(pending)
	if key == "" {
		return nil
	}
	if started {
		id, err := d.imageContainerID(ctx)
		switch {
		case err == nil:
			operation["image_container_id"] = id
		case operation["image_mutation_pending"] == true:
			// The recovery of a mutation that removed the container keeps the
			// identity recorded when that mutation started, and only then: a
			// container that is listed but cannot be inspected fails closed.
			names, listErr := d.recovery.command(ctx, []string{"docker", "ps", "-a", "--filter", "name=^/" + d.cfg.Paper + "$", "--format", "{{.Names}}"}, "runtime_generation_unknown", 10*time.Second)
			if listErr != nil || strings.TrimSpace(string(names)) != "" {
				return err
			}
		default:
			return err
		}
	}
	operation["image_mutation_pending"] = started
	pending[key] = operation
	return d.savePending(pending)
}
func (d *Deployment) operationGateMatches() bool {
	if d.operationGate == nil {
		return false
	}
	current, err := d.recovery.gateObservation()
	return err == nil && recoveryGateEqual(current, d.operationGate)
}
func deploymentGateProof(stamp *recoveryGateStamp) any {
	if stamp == nil {
		return nil
	}
	return recoveryObject{"mtime_ns": stamp.ModNS, "size": stamp.Size, "sha256": stamp.SHA, "identity": stamp.Identity}
}
func (d *Deployment) holdOperation(ctx context.Context) error {
	pending, err := d.pending()
	if err != nil {
		return err
	}
	if key, _ := deploymentOperation(pending); key == "" {
		return d.hold(ctx, true)
	}
	gateErr := d.claimOperationGate(ctx)
	if err = d.pause(ctx); err != nil {
		return err
	}
	if err = d.pauseReview(ctx); err != nil {
		return err
	}
	return gateErr
}
func (d *Deployment) claimOperationGate(ctx context.Context) error {
	unlock, err := d.recovery.lock(ctx, "agent-paper-safety.lock")
	if err != nil {
		return err
	}
	pending, err := d.pending()
	if err != nil {
		_ = unlock()
		return err
	}
	key, operation := deploymentOperation(pending)
	if key == "" {
		_ = unlock()
		return fail("paper_pending_operation_required")
	}
	created := false
	if !recoveryExists(d.gate) {
		f, e := os.OpenFile(d.gate, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if e != nil {
			_ = unlock()
			return fail("paper_recovery_gate_failed")
		}
		_, e = f.Write([]byte("go_paper_safety_in_progress\n"))
		if e == nil {
			e = f.Sync()
		}
		closeErr := f.Close()
		if e != nil || closeErr != nil {
			_ = unlock()
			return fail("paper_recovery_gate_failed")
		}
		created = true
	}
	current, e := d.recovery.gateObservation()
	if e != nil {
		_ = unlock()
		return e
	}
	priorIdentity := deploymentGateProof(current)
	previouslyOwned := operation["owned_gate"] != nil && recoveryEqual(operation["owned_gate"], priorIdentity)
	if created || (d.recovery.ownedGateStamp != nil && recoveryGateEqual(current, d.recovery.ownedGateStamp)) || previouslyOwned {
		d.operationGate = current
		operation["owned_gate"] = deploymentGateProof(current)
		pending[key] = operation
		err = d.savePending(pending)
	} else {
		err = fail("foreign_safety_gate")
	}
	_ = unlock()
	if err != nil {
		return err
	}
	return nil
}

func deploymentOperation(pending recoveryObject) (string, recoveryObject) {
	if value := recoveryMap(pending["host_upgrade"]); len(value) > 0 {
		return "host_upgrade", value
	}
	if value := recoveryMap(pending["release_target"]); len(value) > 0 {
		return "release_target", value
	}
	return "", nil
}
func (d *Deployment) beginMutation(ctx context.Context, args []string) ([]string, error) {
	pending, err := d.pending()
	if err != nil {
		return nil, err
	}
	key, operation := deploymentOperation(pending)
	if key == "" {
		return args, nil
	}
	if len(args) < 4 || args[0] != "docker" || args[1] != "exec" {
		return args, nil
	}
	target := 2
	if args[target] == "-i" {
		target++
	}
	if target >= len(args) || args[target] != d.cfg.Paper {
		return nil, fail("paper_mutation_target_invalid")
	}
	if operation["runtime_mutation_pending"] == true || operation["image_mutation_pending"] == true {
		return nil, unsafeDeployment("paper_release_terminal_unknown")
	}
	id, err := d.recovery.currentContainerID(ctx)
	if err != nil {
		return nil, err
	}
	operation["container_id"], operation["runtime_mutation_pending"] = id, true
	pending[key] = operation
	if err = d.savePending(pending); err != nil {
		return nil, err
	}
	d.mutationContainerID = id
	pinned := append([]string{}, args...)
	pinned[target] = id
	return pinned, nil
}
func (d *Deployment) finishMutation() error {
	if d.mutationContainerID == "" {
		return nil
	}
	pending, err := d.pending()
	if err != nil {
		return err
	}
	key, operation := deploymentOperation(pending)
	if key == "" || operation["container_id"] != d.mutationContainerID || operation["runtime_mutation_pending"] != true {
		return unsafeDeployment("paper_operation_intent_changed")
	}
	operation["runtime_mutation_pending"] = false
	pending[key] = operation
	if err = d.savePending(pending); err != nil {
		return err
	}
	d.mutationContainerID = ""
	return nil
}
