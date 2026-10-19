package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strconv"
	"strings"
	"time"
)

func (r *Recovery) bindings(ctx context.Context) (recoveryObject, recoveryObject, error) {
	raw, err := recoveryRead(r.contextPath, 128*1024)
	if err != nil {
		return nil, nil, fail("portfolio_context_unavailable")
	}
	c, err := recoveryJSON(raw)
	if err != nil {
		return nil, nil, fail("portfolio_context_unavailable")
	}
	release := recoveryString(c, "operational_release_id")
	schema, ok := recoveryInt(c["daily_context_schema_version"])
	if !recoveryID.MatchString(release) || !ok || schema != 1 || c["mode"] != "paper" || c["status"] != "active" {
		return nil, nil, fail("portfolio_context_invalid")
	}
	nb, e1 := time.Parse(time.RFC3339Nano, recoveryString(c, "not_before"))
	ex, e2 := time.Parse(time.RFC3339Nano, recoveryString(c, "expires_at"))
	if e1 != nil || e2 != nil || r.now().Before(nb) || !r.now().Before(ex) {
		return nil, nil, fail("portfolio_context_expired")
	}
	r.program = "/opt/aiql/workspace/automation/runtime-control/contexts/" + release + "-portfolio-program.json"
	programHash, err := recoveryDigest(r.containerPath(r.program))
	if err != nil {
		return nil, nil, err
	}
	imageRaw, err := recoveryRead(filepath.Join(r.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil {
		return nil, nil, fail("portfolio_context_unavailable")
	}
	image := strings.TrimSpace(string(imageRaw))
	if !recoveryImage.MatchString(image) || c["exact_image_digest"] != image {
		return nil, nil, fail("portfolio_image_invalid")
	}
	if err = r.runtimeIsolation(ctx, image); err != nil {
		return nil, nil, err
	}
	status, err := r.runtimeCode(ctx, "status", "portfolio_program_invalid")
	if err != nil {
		return nil, nil, err
	}
	if status["status"] != "observed" || status["release_id"] != release || !recoverySHA.MatchString(recoveryString(status, "program_sha256")) || status["simulation"] != true || status["live_effect"] != "none" {
		return nil, nil, fail("portfolio_program_invalid")
	}
	var brokerHash any
	if recoveryExists(r.brokerContext) {
		brokerHash, err = recoveryDigest(r.brokerContext)
		if err != nil {
			return nil, nil, err
		}
	}
	return recoveryObject{"release_id": release, "context_sha256": recoveryHash(raw), "program_sha256": status["program_sha256"], "program_file_sha256": programHash, "image_digest": image, "context_not_before": nb.Format(time.RFC3339Nano), "context_expires_at": ex.Format(time.RFC3339Nano), "broker_context_sha256": brokerHash}, status, nil
}

// runtimeIsolation proves the exact healthy Paper image, stopped Live and the
// matching Host Broker. It reads no Portfolio Context.
func (r *Recovery) runtimeIsolation(ctx context.Context, image string) error {
	observed, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Config.Image}}", r.cfg.Paper}, "recovery_command_failed", 5*time.Second)
	if err != nil {
		return err
	}
	if string(observed) != "running|healthy|"+image {
		return fail("paper_not_healthy_exact_image")
	}
	live, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "recovery_command_failed", 5*time.Second)
	if err != nil {
		return err
	}
	if !recoveryHas([]string{"created", "exited"}, string(live)) {
		return fail("live_not_stopped")
	}
	active, err := r.command(ctx, []string{"systemctl", "is-active", "aiql-host-broker.service"}, "recovery_command_failed", 5*time.Second)
	if err != nil {
		return err
	}
	if string(active) != "active" {
		return fail("broker_not_active")
	}
	broker, err := r.command(ctx, []string{"readlink", "-f", "/opt/aiql/host-broker/current"}, "recovery_command_failed", 5*time.Second)
	if err != nil {
		return err
	}
	if filepath.Base(string(broker)) != image[strings.LastIndex(image, ":")+1:] {
		return fail("broker_image_mismatch")
	}
	if _, err = r.command(ctx, []string{"docker", "exec", r.cfg.Paper, "test", "-S", "/run/aiql-broker/broker.sock"}, "broker_socket_unavailable", 5*time.Second); err != nil {
		return err
	}
	return nil
}
func (r *Recovery) containerPath(path string) string {
	return filepath.Join(r.paper, filepath.FromSlash(strings.TrimPrefix(path, "/opt/aiql/")))
}
func (r *Recovery) request(encoded, mode string, binding recoveryObject) (recoveryObject, error) {
	body, err := recoveryDecode(encoded)
	if err != nil {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	keys := []string{"portfolio_recovery_schema_version", "mode", "release_id", "context_sha256", "program_sha256", "image_digest", "issued_at", "expires_at"}
	if len(body) != len(keys) {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	for _, key := range keys {
		if _, ok := body[key]; !ok {
			return nil, fail("portfolio_recovery_request_invalid")
		}
	}
	v, ok := recoveryInt(body["portfolio_recovery_schema_version"])
	if !ok || v != 1 || body["mode"] != mode {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	issued, e1 := time.Parse(time.RFC3339Nano, recoveryString(body, "issued_at"))
	expiry, e2 := time.Parse(time.RFC3339Nano, recoveryString(body, "expires_at"))
	now := r.now()
	if e1 != nil || e2 != nil || now.Before(issued) || !now.Before(expiry) || expiry.Sub(issued) <= 0 || expiry.Sub(issued) > 10*time.Minute {
		return nil, fail("portfolio_recovery_request_invalid")
	}
	for _, k := range []string{"release_id", "context_sha256", "program_sha256", "image_digest"} {
		if body[k] != binding[k] {
			return nil, fail("portfolio_recovery_request_invalid")
		}
	}
	return body, nil
}
func (r *Recovery) staticSame(ctx context.Context, before recoveryObject) error {
	contextHash, err := recoveryDigest(r.contextPath)
	if err != nil {
		return err
	}
	programHash, err := recoveryDigest(r.containerPath(r.program))
	if err != nil {
		return err
	}
	image, err := recoveryRead(filepath.Join(r.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil {
		return err
	}
	var broker any
	if recoveryExists(r.brokerContext) {
		broker, err = recoveryDigest(r.brokerContext)
		if err != nil {
			return err
		}
	}
	current := recoveryObject{"context_sha256": contextHash, "program_file_sha256": programHash, "image_digest": strings.TrimSpace(string(image)), "broker_context_sha256": broker}
	for k, v := range current {
		if v != before[k] {
			return fail("portfolio_binding_changed")
		}
	}
	raw, err := recoveryRead(r.contextPath, 128*1024)
	if err != nil {
		return err
	}
	c, err := recoveryJSON(raw)
	if err != nil {
		return err
	}
	nb, e1 := time.Parse(time.RFC3339Nano, recoveryString(c, "not_before"))
	ex, e2 := time.Parse(time.RFC3339Nano, recoveryString(c, "expires_at"))
	if e1 != nil || e2 != nil || r.now().Before(nb) || !r.now().Before(ex) {
		return fail("portfolio_context_expired")
	}
	if err = r.trialAbsent(); err != nil {
		return err
	}
	live, err := r.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "recovery_command_failed", 2*time.Second)
	if err != nil {
		return err
	}
	if !recoveryHas([]string{"created", "exited"}, string(live)) {
		return fail("live_not_stopped")
	}
	if r.runtimeGeneration != "" {
		current, err := r.currentContainerID(ctx)
		if err != nil {
			return err
		}
		if current != r.runtimeGeneration {
			return fail("runtime_generation_changed")
		}
	}
	return nil
}

// gateStamp keeps inode identity in memory as well as stable metadata in the
// repair marker. A replacement or a safety touch invalidates ownership.
type recoveryGateStamp struct {
	ModNS    int64  `json:"mtime_ns"`
	Size     int64  `json:"size"`
	SHA      string `json:"sha256"`
	Identity string `json:"identity"`
	info     os.FileInfo
}

func (r *Recovery) gateObservation() (*recoveryGateStamp, error) {
	before, err := os.Lstat(r.gate)
	if errors.Is(err, os.ErrNotExist) {
		return nil, nil
	}
	if err != nil || !before.Mode().IsRegular() || before.Size() > 4096 {
		return nil, fail("safety_gate_unreadable")
	}
	raw, err := recoveryRead(r.gate, 4096)
	if err != nil {
		return nil, fail("safety_gate_changed")
	}
	after, err := os.Lstat(r.gate)
	if err != nil || !os.SameFile(before, after) || before.Size() != after.Size() || !before.ModTime().Equal(after.ModTime()) {
		return nil, fail("safety_gate_changed")
	}
	return &recoveryGateStamp{ModNS: before.ModTime().UnixNano(), Size: before.Size(), SHA: recoveryHash(raw), Identity: recoveryFileIdentity(before), info: before}, nil
}
func recoveryGateEqual(a, b *recoveryGateStamp) bool {
	if a == nil || b == nil {
		return a == nil && b == nil
	}
	return a.ModNS == b.ModNS && a.Size == b.Size && a.SHA == b.SHA && a.Identity == b.Identity && (a.info == nil || b.info == nil || os.SameFile(a.info, b.info))
}
func recoveryFileIdentity(info os.FileInfo) string {
	// Reading must not change the stamp through atime. Linux inode/ctime and
	// Windows file creation identity are the only native fields retained.
	v := reflect.Indirect(reflect.ValueOf(info.Sys()))
	fields := map[string]any{}
	if v.IsValid() && v.Kind() == reflect.Struct {
		for _, name := range []string{"Dev", "Ino", "Ctim", "Ctimespec", "CreationTime", "FileIndexHigh", "FileIndexLow", "VolumeSerialNumber"} {
			f := v.FieldByName(name)
			if f.IsValid() && f.CanInterface() {
				fields[name] = f.Interface()
			}
		}
	}
	raw, _ := json.Marshal(fields)
	return recoveryHash(raw)
}
func (r *Recovery) gateMatches(intent recoveryObject) bool {
	if intent["purpose"] == "portfolio_runtime_unknown_recovery" && r.runtimeUnknownGate != nil {
		current, err := r.gateObservation()
		return err == nil && recoveryGateEqual(current, r.runtimeUnknownGate)
	}
	if r.ownedGateStamp == nil {
		return false
	}
	before, err := r.gateObservation()
	if err != nil || !recoveryGateEqual(r.ownedGateStamp, before) {
		return false
	}
	if !r.gateContentsMatch(intent) {
		return false
	}
	after, err := r.gateObservation()
	return err == nil && recoveryGateEqual(r.ownedGateStamp, after)
}
func (r *Recovery) gateContentsMatch(intent recoveryObject) bool {
	raw, err := recoveryRead(r.gate, 4096)
	if err != nil {
		return false
	}
	actual, err := recoveryJSON(raw)
	if err != nil || !recoveryEqual(actual, intent) {
		return false
	}
	info, err := os.Lstat(r.gate)
	stamp, ok := recoveryInt(intent["owned_stamp_ns"])
	return err == nil && ok && info.ModTime().UnixNano() == stamp
}
func (r *Recovery) createGate(binding recoveryObject) error {
	if err := os.MkdirAll(r.host, 0700); err != nil {
		return fail("recovery_gate_present")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return fail("recovery_gate_present")
	}
	stamp := r.now().UnixNano()
	intent := recoveryObject{"purpose": "portfolio_resume_intent", "nonce": nonce, "owned_stamp_ns": json.Number(strconv.FormatInt(stamp, 10))}
	for _, k := range []string{"release_id", "context_sha256", "program_sha256", "image_digest"} {
		intent[k] = binding[k]
	}
	temporary := filepath.Join(r.host, "portfolio-resume-"+nonce+".pending")
	defer os.Remove(temporary)
	f, err := os.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return fail("recovery_gate_present")
	}
	_, err = f.Write(recoveryCanonical(intent))
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Chtimes(temporary, time.Unix(0, stamp), time.Unix(0, stamp))
	}
	if err == nil {
		err = os.Link(temporary, r.gate)
	}
	if err != nil {
		return fail("recovery_gate_present")
	}
	// Dropping the temporary hard link changes ctime. Capture ownership only
	// after that change so every later CAS checks inode, ctime and content.
	if err = os.Remove(temporary); err != nil {
		return fail("recovery_gate_present")
	}
	r.ownedGate = intent
	r.runtimeUnknownGate = nil
	r.ownedGateStamp, err = r.gateObservation()
	if err != nil {
		return err
	}
	return nil
}
func (r *Recovery) existingIntent(binding recoveryObject) (recoveryObject, error) {
	raw, err := recoveryRead(r.gate, 4096)
	if err != nil {
		return nil, fail("recovery_gate_present")
	}
	value, err := recoveryJSON(raw)
	if err != nil || value["purpose"] != "portfolio_resume_intent" {
		return nil, fail("recovery_gate_present")
	}
	return r.ownedResumeIntent(binding)
}
func (r *Recovery) ownedResumeIntent(binding recoveryObject) (recoveryObject, error) {
	observed, err := r.gateObservation()
	if err != nil {
		return nil, fail("recovery_gate_present")
	}
	raw, err := recoveryRead(r.gate, 4096)
	if err != nil {
		return nil, fail("recovery_gate_present")
	}
	intent, err := recoveryJSON(raw)
	if err != nil || !validResumeIntentPrefix(intent, binding) || !r.gateContentsMatch(intent) {
		return nil, fail("recovery_gate_present")
	}
	latest, err := r.gateObservation()
	if err != nil || !recoveryGateEqual(observed, latest) {
		return nil, fail("recovery_gate_present")
	}
	r.ownedGate = intent
	r.ownedGateStamp = latest
	return intent, nil
}
func (r *Recovery) resumeIntent(ctx context.Context, binding recoveryObject) (recoveryObject, error) {
	command, commandStamp, commandFound, commandErr := runtimeCommandObservation(filepath.Join(r.host, "runtime-command.pending.json"))
	if commandErr != nil {
		return nil, commandErr
	}
	r.runtimeCommandStamp = commandStamp
	r.runtimeUnknownIDs = nil
	r.runtimeGeneration = ""
	if commandFound {
		r.runtimeUnknownIDs = []string{command.ContainerID}
	}
	if !recoveryExists(r.gate) {
		if len(r.runtimeUnknownIDs) > 0 {
			generation, err := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
			if err != nil {
				return nil, err
			}
			r.runtimeGeneration = generation
		}
		return nil, nil
	}
	observed, err := r.gateObservation()
	if err != nil {
		return nil, fail("recovery_gate_present")
	}
	// A paired rollback may restore the original Context while retaining the
	// target's interrupted resume Gate. Only the caller that proved the durable
	// operation, terminated generations and this exact Gate may complete it.
	if r.approvedDeploymentResume && r.approvedDeploymentGate != nil {
		if !recoveryGateEqual(observed, r.approvedDeploymentGate) {
			return nil, fail("safety_gate_changed")
		}
		if len(r.runtimeUnknownIDs) > 0 {
			generation, e := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
			if e != nil {
				return nil, e
			}
			r.runtimeGeneration = generation
		}
		r.runtimeUnknownGate = observed
		return recoveryObject{"purpose": "portfolio_runtime_unknown_recovery"}, nil
	}
	raw, err := recoveryRead(r.gate, 4096)
	if err != nil {
		return nil, fail("recovery_gate_present")
	}
	// Deployment.hold writes an empty Gate. Only the Owner-approved
	// complete-recovery path (paused, flat and reconciled below) may remove
	// it, as the retired Bash complete-recovery did; resume still refuses it.
	text := strings.TrimSpace(string(raw))
	if text == "go_paper_safety_in_progress" || text == "" && r.completingRecovery {
		if len(r.runtimeUnknownIDs) > 0 {
			generation, err := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
			if err != nil {
				return nil, err
			}
			r.runtimeGeneration = generation
		}
		latest, err := r.gateObservation()
		if err != nil || !recoveryGateEqual(observed, latest) {
			return nil, fail("safety_gate_changed")
		}
		r.runtimeUnknownGate = latest
		return recoveryObject{"purpose": "portfolio_runtime_unknown_recovery"}, nil
	}
	ids, found, parseErr := parseRuntimeUnknownGate(raw, binding)
	if parseErr != nil {
		return nil, parseErr
	}
	if found {
		for _, id := range r.runtimeUnknownIDs {
			if !recoveryHas(ids, id) {
				ids = append(ids, id)
			}
		}
		generation, err := r.proveRuntimeGeneration(ctx, ids)
		if err != nil {
			return nil, err
		}
		latest, err := r.gateObservation()
		if err != nil || !recoveryGateEqual(observed, latest) {
			return nil, fail("safety_gate_changed")
		}
		r.runtimeUnknownGate = latest
		r.runtimeUnknownIDs = ids
		r.runtimeGeneration = generation
		return recoveryObject{"purpose": "portfolio_runtime_unknown_recovery"}, nil
	}
	intent, err := recoveryJSON(raw)
	if err != nil || len(intent) != 7 || intent["purpose"] != "portfolio_resume_intent" || len(recoveryString(intent, "nonce")) != 32 {
		return nil, fail("recovery_gate_present")
	}
	if _, err := hexDecodeNonce(recoveryString(intent, "nonce")); err != nil {
		return nil, fail("recovery_gate_present")
	}
	for _, k := range []string{"release_id", "context_sha256", "program_sha256", "image_digest"} {
		if intent[k] != binding[k] {
			return nil, fail("recovery_gate_present")
		}
	}
	latest, err := r.gateObservation()
	if err != nil || !recoveryGateEqual(observed, latest) || !r.gateContentsMatch(intent) {
		return nil, fail("recovery_gate_present")
	}
	r.ownedGate = intent
	r.ownedGateStamp = latest
	if len(r.runtimeUnknownIDs) > 0 {
		generation, err := r.proveRuntimeGeneration(ctx, r.runtimeUnknownIDs)
		if err != nil {
			return nil, err
		}
		r.runtimeGeneration = generation
	}
	return intent, nil
}
func hexDecodeNonce(s string) ([]byte, error) {
	if len(s) != 32 || !recoverySHA.MatchString(s+s) {
		return nil, fail("recovery_gate_present")
	}
	return []byte(s), nil
}
func (r *Recovery) entryWindow() error {
	if recoveryHas([]string{"08:46", "08:47", "08:48", "14:59", "15:00", "15:01"}, r.now().Format("15:04")) {
		return fail("entry_minute_restore_forbidden")
	}
	return nil
}
func recoveryFresh(snapshot recoveryObject, now time.Time) error {
	asof, err := time.Parse(time.RFC3339Nano, recoveryString(snapshot, "as_of"))
	age := now.Sub(asof)
	if err != nil || age < -2*time.Second || age > 90*time.Second {
		return fail("broker_snapshot_not_fresh")
	}
	return nil
}
