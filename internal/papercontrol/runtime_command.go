package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// runtimeCommandIntent tracks a process lifetime, not trading state. In
// particular, killing docker's client does not prove its exec process died.
type runtimeCommandIntent struct {
	SchemaVersion int       `json:"schema_version"`
	InvocationID  string    `json:"invocation_id"`
	ContainerID   string    `json:"container_id"`
	Action        string    `json:"action"`
	IssuedAt      time.Time `json:"issued_at"`
}

func (c *Controller) runtimeCommandPath() string {
	return filepath.Join(c.cfg.StateDir, "runtime-command.pending.json")
}

func readRuntimeCommandIntent(path string) (runtimeCommandIntent, []byte, os.FileInfo, error) {
	var value runtimeCommandIntent
	info, err := os.Lstat(path)
	if err != nil {
		return value, nil, nil, err
	}
	if !info.Mode().IsRegular() {
		return value, nil, nil, fail("runtime_command_intent_invalid")
	}
	raw, err := readBounded(path, 4096)
	if err != nil {
		return value, nil, nil, err
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&value) != nil || value.SchemaVersion != 1 || !controlInvocation(value.InvocationID) || !recoverySHA.MatchString(value.ContainerID) || !recoveryHas([]string{"open", "open-daily", "replay-entry"}, value.Action) || value.IssuedAt.IsZero() {
		return value, nil, nil, fail("runtime_command_intent_invalid")
	}
	var tail any
	if decoder.Decode(&tail) != io.EOF {
		return value, nil, nil, fail("runtime_command_intent_invalid")
	}
	after, err := os.Lstat(path)
	if err != nil || !os.SameFile(info, after) || recoveryFileIdentity(info) != recoveryFileIdentity(after) || info.Size() != after.Size() || !info.ModTime().Equal(after.ModTime()) {
		return value, nil, nil, fail("runtime_command_intent_changed")
	}
	return value, raw, info, nil
}

func runtimeCommandObservation(path string) (runtimeCommandIntent, *recoveryGateStamp, bool, error) {
	value, raw, info, err := readRuntimeCommandIntent(path)
	if os.IsNotExist(err) {
		return value, nil, false, nil
	}
	if err != nil {
		return value, nil, true, err
	}
	return value, &recoveryGateStamp{ModNS: info.ModTime().UnixNano(), Size: info.Size(), SHA: recoveryHash(raw), Identity: recoveryFileIdentity(info), info: info}, true, nil
}

func removeRuntimeCommandIntent(path string, owned *recoveryGateStamp) error {
	_, current, found, err := runtimeCommandObservation(path)
	if err != nil || !found || !recoveryGateEqual(owned, current) {
		return fail("runtime_command_intent_changed")
	}
	if err = os.Remove(path); err != nil {
		return fail("runtime_command_cleanup_failed")
	}
	return nil
}

func (c *Controller) beginRuntimeCommand(ctx context.Context, action string) (runtimeCommandIntent, []byte, os.FileInfo, error) {
	var value runtimeCommandIntent
	if !recoveryHas([]string{"open", "open-daily", "replay-entry"}, action) || !controlInvocation(c.cfg.Configuration["INVOCATION_ID"]) {
		return value, nil, nil, fail("runtime_command_identity_invalid")
	}
	if recoveryExists(c.recovery.gate) {
		return value, nil, nil, fail("recovery_gate_present")
	}
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"inspect", "--type", "container", "--format", "{{.Id}}", c.cfg.Paper}, Timeout: 3 * time.Second})
	id := string(bytes.TrimSpace(result.Stdout))
	if err != nil || result.ExitCode != 0 || !recoverySHA.MatchString(id) {
		return value, nil, nil, fail("runtime_container_identity_unknown")
	}
	value = runtimeCommandIntent{SchemaVersion: 1, InvocationID: c.cfg.Configuration["INVOCATION_ID"], ContainerID: id, Action: action, IssuedAt: c.now()}
	raw, _ := json.Marshal(value)
	if err = os.MkdirAll(c.cfg.StateDir, 0700); err != nil {
		return value, nil, nil, fail("runtime_command_intent_unavailable")
	}
	f, err := os.CreateTemp(c.cfg.StateDir, ".runtime-command-*")
	if err != nil {
		return value, nil, nil, fail("runtime_command_intent_unavailable")
	}
	temporary := f.Name()
	defer os.Remove(temporary)
	_, e1 := f.Write(raw)
	e2 := f.Sync()
	e3 := f.Close()
	if e1 != nil || e2 != nil || e3 != nil {
		return value, nil, nil, fail("runtime_command_intent_unavailable")
	}
	if err = os.Link(temporary, c.runtimeCommandPath()); err != nil {
		return value, nil, nil, fail("runtime_command_pending")
	}
	if err = os.Remove(temporary); err != nil {
		return value, nil, nil, fail("runtime_command_intent_unavailable")
	}
	_, actual, info, err := readRuntimeCommandIntent(c.runtimeCommandPath())
	if err != nil || !bytes.Equal(raw, actual) {
		return value, nil, nil, fail("runtime_command_intent_changed")
	}
	return value, raw, info, nil
}

func (c *Controller) finishRuntimeCommand(raw []byte, owned os.FileInfo) error {
	stamp := &recoveryGateStamp{ModNS: owned.ModTime().UnixNano(), Size: owned.Size(), SHA: recoveryHash(raw), Identity: recoveryFileIdentity(owned), info: owned}
	return removeRuntimeCommandIntent(c.runtimeCommandPath(), stamp)
}

func (c *Controller) markRuntimeUnknown(value runtimeCommandIntent, reason string) error {
	if !recoverySHA.MatchString(value.ContainerID) || !recoveryHas([]string{"command_timeout", "service_killed", "result_unknown"}, reason) {
		return fail("runtime_command_identity_invalid")
	}
	u, err := c.cfg.Locks.Lock(context.Background(), filepath.Join(c.cfg.StateDir, "agent-paper-safety.lock"), 0)
	if err != nil {
		return fail("safety_concurrent_control")
	}
	defer u()
	if info, e := os.Lstat(c.recovery.gate); e == nil {
		if !info.Mode().IsRegular() {
			return fail("safety_gate_unreadable")
		}
		existing, readErr := readBounded(c.recovery.gate, 4096)
		if readErr != nil {
			return fail("safety_gate_unreadable")
		}
		if len(bytes.TrimSpace(existing)) == 0 {
			_ = os.Chtimes(c.recovery.gate, c.now(), c.now())
			return fail("foreign_safety_gate")
		}
	}
	// Preserve a foreign prefix. Recovery accepts only explicitly recognized
	// provenance plus these bounded records; arbitrary Gates remain blocked.
	f, err := os.OpenFile(c.recovery.gate, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	if err != nil {
		return fail("safety_gate_write_failed")
	}
	info, err := f.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Size() > 3072 {
		_ = f.Close()
		return fail("safety_gate_unreadable")
	}
	raw, recordErr := RuntimeUnknownGateRecord(value.ContainerID, reason, c.now())
	if recordErr != nil {
		_ = f.Close()
		return recordErr
	}
	raw = append(append([]byte{'\n'}, bytes.TrimSpace(raw)...), '\n')
	_, e1 := f.Write(raw)
	e2 := f.Sync()
	e3 := f.Close()
	if e1 != nil || e2 != nil || e3 != nil {
		return fail("safety_gate_write_failed")
	}
	return nil
}

// runTrackedRuntime retains the intent on any uncertain transport result. It
// clears it only after observing the real command's final exit status.
func (c *Controller) runTrackedRuntime(ctx context.Context, action string, command Command) (CommandResult, error) {
	group := "paper-portfolio"
	runtimeAction := action
	if action == "replay-entry" {
		group = "paper-day"
	}
	if command.Name != "docker" || len(command.Args) < 6 || command.Args[0] != "exec" || command.Args[1] != c.cfg.Paper || command.Args[2] != "/opt/aiql/bin/entrypoint" || command.Args[3] != "quant-cloud-runtime" || command.Args[4] != group || command.Args[5] != runtimeAction {
		return CommandResult{}, fail("runtime_command_arguments_invalid")
	}
	intent, raw, owned, err := c.beginRuntimeCommand(ctx, action)
	if err != nil {
		return CommandResult{}, err
	}
	if recoveryExists(c.recovery.gate) {
		_ = c.finishRuntimeCommand(raw, owned)
		return CommandResult{}, fail("recovery_gate_present")
	}
	if !command.AdmissionDeadline.IsZero() {
		remaining := command.AdmissionDeadline.Sub(c.now())
		if remaining <= 0 {
			_ = c.finishRuntimeCommand(raw, owned)
			return CommandResult{}, fail("open_deadline_expired")
		}
		if remaining < command.Timeout {
			command.Timeout = remaining
		}
	}
	command.Args = append([]string{}, command.Args...)
	command.Args[1] = intent.ContainerID
	result, err := c.cfg.Runner.Run(ctx, command)
	var terminal recoveryObject
	valid := DecodeLastObject(result.Stdout, &terminal) == nil && terminal["simulation"] == true && terminal["live_effect"] == "none"
	if action == "replay-entry" {
		replayID := ""
		for i, arg := range command.Args {
			if arg == "--replay-id" && i+1 < len(command.Args) {
				replayID = command.Args[i+1]
			}
		}
		valid = valid && replayID != "" && terminal["replay_id"] == replayID && terminal["final_flat"] == true && terminal["reconciled"] == true
	} else {
		valid = valid && knownOpenTerminal(terminal)
		// The open CLI exited on its own with an explicit proof that it
		// failed before the Broker order call. Nothing can be pending, so
		// the intent is cleared and the failure stays plain. Anything else
		// (no terminal, attempted submission, killed) remains unknown.
		if err == nil && result.ExitCode > 0 && terminal["simulation"] == true && terminal["live_effect"] == "none" && terminal["status"] == "rejected" && terminal["order_submission_attempted"] == false {
			if err = c.finishRuntimeCommand(raw, owned); err != nil {
				_ = c.markRuntimeUnknown(intent, "result_unknown")
				return CommandResult{ExitCode: 1}, err
			}
			if terminal["code"] == flatBrokerUnavailable {
				// Flat account, Broker unanswered, order identity never
				// created: the day has no entry and nothing failed.
				return CommandResult{ExitCode: 1}, fail("portfolio_open_" + flatBrokerUnavailable)
			}
			return CommandResult{ExitCode: 1}, fail("portfolio_open_not_submitted")
		}
	}
	if err != nil || result.ExitCode != 0 || !valid {
		reason := "result_unknown"
		if safeReason(err, "") == "control_command_timeout" {
			reason = "command_timeout"
		}
		_ = c.markRuntimeUnknown(intent, reason)
		return CommandResult{ExitCode: 1}, fail("runtime_command_terminal_unknown")
	}
	if err = c.finishRuntimeCommand(raw, owned); err != nil {
		_ = c.markRuntimeUnknown(intent, "result_unknown")
		return CommandResult{ExitCode: 1}, err
	}
	return result, nil
}

func knownOpenTerminal(v recoveryObject) bool {
	status := recoveryString(v, "status")
	if status == "cash" {
		return v["broker_order_created"] == false && v["transaction_authority"] == false
	}
	if _, ok := v["day_lane_flat"].(bool); !ok {
		return false
	}
	if _, ok := v["multi_day_held"].(bool); !ok {
		return false
	}
	if _, perStrategy := v["legs"]; perStrategy {
		return knownDayOpenTerminal(v)
	}
	switch status {
	case "filled":
		return v["pending_order"] == false && v["broker_order_created"] == true && v["transaction_authority"] == true && (v["day_lane_flat"] == false || v["multi_day_held"] == true)
	case "submitted":
		return v["pending_order"] == true && v["broker_order_created"] == true && v["transaction_authority"] == true
	case "cancelled":
		return v["pending_order"] == false && v["broker_order_created"] == false && v["transaction_authority"] == true
	case "rejected":
		return v["pending_order"] == false && v["broker_order_created"] == false && v["transaction_authority"] == false && v["risk_allowed"] == false && opsruntime.ValidPortfolioRiskRejection(recoveryString(v, "risk_reason_code"), recoveryString(v, "risk_state"))
	}
	return false
}

// knownDayOpenTerminal accepts the per-strategy day open: every strategy's
// own outcome is listed, and a Risk rejection carries its recordable reason.
func knownDayOpenTerminal(v recoveryObject) bool {
	legs, ok := v["legs"].([]any)
	if !ok || len(legs) == 0 || len(legs) > 7 || v["pending_order"] != (v["status"] == "submitted") {
		return false
	}
	opened, rejected := false, 0
	for _, raw := range legs {
		leg := recoveryMap(raw)
		switch recoveryString(leg, "state") {
		case "virtual", "filled", "held":
			opened = true
		case "rejected":
			if !opsruntime.ValidPortfolioRiskRejection(recoveryString(leg, "risk_reason_code"), recoveryString(leg, "risk_state")) {
				return false
			}
			rejected++
		case "submitted", "unknown", "cancelled", "closed_today", "already_attempted", "not_attempted":
		default:
			return false
		}
	}
	switch recoveryString(v, "status") {
	case "opened":
		return opened && v["transaction_authority"] == true && v["day_lane_flat"] == false
	case "submitted":
		return v["broker_order_created"] == true && v["transaction_authority"] == true
	case "rejected":
		return !opened && rejected == len(legs) && v["broker_order_created"] == false && v["transaction_authority"] == false
	case "not_opened":
		return !opened && v["transaction_authority"] == false
	}
	return false
}

func (c *Controller) openRuntime(ctx context.Context, deadline time.Time, action string, args ...string) (recoveryObject, error) {
	base := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", action, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", c.recovery.program}
	result, err := c.runTrackedRuntime(ctx, action, Command{Name: "docker", Args: append(base, args...), Timeout: 170 * time.Second, AdmissionDeadline: deadline})
	if err != nil {
		if safeReason(err, "") == "portfolio_open_"+flatBrokerUnavailable {
			c.noteFlatOutage(ctx, "open")
			return recoveryObject{"status": flatBrokerUnavailable, "order_submission_attempted": false, "simulation": true, "live_effect": "none"}, nil
		}
		return nil, err
	}
	if result.ExitCode != 0 {
		return nil, fail("portfolio_runtime_failed")
	}
	var value recoveryObject
	if DecodeLastObject(result.Stdout, &value) != nil {
		return nil, fail("portfolio_runtime_response_invalid")
	}
	return value, nil
}
