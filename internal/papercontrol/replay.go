package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

var replayObjectKey = regexp.MustCompile(`^paper-controls/[A-Za-z0-9._/-]{1,400}\.json$`)
var replayReleaseID = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)
var replayClientID = regexp.MustCompile(`^agent-paper-replay-[0-9]{8}-[a-z0-9]{6,24}-(entry|exit)$`)

type ReplayObservation struct {
	Status               string    `json:"status"`
	ReplayID             string    `json:"replay_id"`
	DecisionSHA256       string    `json:"decision_sha256"`
	EntryAttempted       bool      `json:"entry_attempted"`
	ReplayOrderKnown     bool      `json:"replay_order_known"`
	FinalFlat            bool      `json:"final_flat"`
	Reconciled           bool      `json:"reconciled"`
	ReproducedFailure    bool      `json:"reproduced_failure"`
	ObservedAt           time.Time `json:"observed_at"`
	Simulation           bool      `json:"simulation"`
	TransactionAuthority bool      `json:"transaction_authority"`
	LiveEffect           string    `json:"live_effect"`
	// ControlObjectRetained says the control object that ran could not be
	// removed and is still at its key; the Owner removes it before placing the
	// next one, so the same object is not replayed again.
	ControlObjectRetained bool `json:"control_object_retained"`
}

func validReplayObjectKey(key string) bool {
	if !replayObjectKey.MatchString(key) {
		return false
	}
	for _, part := range strings.Split(key, "/") {
		if part == "" || part == "." || part == ".." {
			return false
		}
	}
	return true
}

// Historical Replay intentionally validates its source decision at IssuedAt
// inside ReplayAgentEntry. There is no additional Host clock/TTL policy.
func replayDecision(raw []byte) ([]byte, agentpaper.Decision, error) {
	var envelope map[string]json.RawMessage
	var decision agentpaper.Decision
	if len(raw) == 0 || len(raw) > 131072 || json.Unmarshal(raw, &envelope) != nil {
		return nil, decision, fail("replay_control_invalid")
	}
	var schema int
	var purpose, release string
	if json.Unmarshal(envelope["control_schema_version"], &schema) != nil || schema != 2 || json.Unmarshal(envelope["purpose"], &purpose) != nil || purpose != "replay" || json.Unmarshal(envelope["release_id"], &release) != nil || !replayReleaseID.MatchString(release) {
		return nil, decision, fail("replay_control_invalid")
	}
	for _, key := range []string{"runtime_context", "manifest_path", "manifest", "entry_path", "entry"} {
		v := bytes.TrimSpace(envelope[key])
		if len(v) > 0 && !bytes.Equal(v, []byte("null")) {
			return nil, decision, fail("replay_control_scope_invalid")
		}
	}
	value := bytes.TrimSpace(envelope["replay_decision"])
	if len(value) == 0 || value[0] != '{' || json.Unmarshal(value, &decision) != nil || decision.Phase != agentpaper.PhasePremarket || decision.Action != agentpaper.ActionEnter || !decision.Simulation || decision.LiveEffect != "none" {
		return nil, decision, fail("replay_decision_invalid")
	}
	day, err := time.Parse(time.DateOnly, decision.TradingDate)
	if err != nil || day.Format(time.DateOnly) != decision.TradingDate {
		return nil, decision, fail("replay_decision_invalid")
	}
	return append([]byte{}, value...), decision, nil
}

func (c *Controller) replayContextAbsent() error {
	mirror := c.cfg.Configuration["runtime_state_dir"]
	if mirror == "" {
		mirror = "/var/lib/aiql"
	}
	paths := append(c.trialContextPaths(), c.recovery.contextPath, filepath.Join(mirror, "agent-paper-runtime-context.json"))
	for _, path := range paths {
		if _, err := os.Lstat(path); !os.IsNotExist(err) {
			return fail("replay_active_context_present")
		}
	}
	return nil
}

// This read-only admission is also usable when no Daily Context exists.
// RecoveryOrder may reduce one exact order while a Safety Gate is present.
func (c *Controller) replayGuard(ctx context.Context, expectedImage string, reducing bool) (string, error) {
	if err := c.replayContextAbsent(); err != nil {
		return "", err
	}
	if err := c.recovery.paused(ctx); err != nil {
		return "", err
	}
	if !reducing {
		if _, err := c.recovery.serviceState(ctx, false); err != nil {
			return "", err
		}
	}
	if !reducing {
		if recoveryExists(c.recovery.gate) {
			return "", fail("recovery_gate_present")
		}
		if _, _, found, err := runtimeCommandObservation(c.runtimeCommandPath()); err != nil || found {
			return "", fail("runtime_command_terminal_unknown")
		}
	}
	raw, err := readBounded(filepath.Join(c.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil {
		return "", fail("replay_image_unavailable")
	}
	image := strings.TrimSpace(string(raw))
	if !recoveryImage.MatchString(image) || expectedImage != "" && image != expectedImage {
		return "", fail("replay_image_changed")
	}
	for _, probe := range []struct {
		args []string
		want string
	}{
		{[]string{"docker", "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Image}}", c.cfg.Paper}, "running|healthy|" + image},
		{[]string{"systemctl", "is-active", "aiql-host-broker.service"}, "active"},
	} {
		output, e := c.recovery.command(ctx, probe.args, "replay_runtime_unverified", 5*time.Second)
		if e != nil || string(output) != probe.want {
			return "", fail("replay_runtime_unverified")
		}
	}
	live, err := c.recovery.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "replay_live_unverified", 5*time.Second)
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(live)) {
		return "", fail("replay_live_unverified")
	}
	broker, err := c.recovery.command(ctx, []string{"readlink", "-f", "/opt/aiql/host-broker/current"}, "replay_broker_unverified", 5*time.Second)
	if err != nil || filepath.Base(string(broker)) != image[strings.LastIndex(image, ":")+1:] {
		return "", fail("replay_broker_unverified")
	}
	if _, err = c.recovery.command(ctx, []string{"docker", "exec", c.cfg.Paper, "test", "-S", "/run/aiql-broker/broker.sock"}, "replay_broker_unverified", 5*time.Second); err != nil {
		return "", err
	}
	if err = c.replayContextAbsent(); err != nil {
		return "", err
	}
	return image, nil
}

// replayIdentity is the control object file the Replay read; only that file,
// unchanged, is consumed afterwards.
type replayIdentity struct {
	info   os.FileInfo
	sha256 string
}

// replayObjectLoaded observes a successful load; tests use it to change the
// host between the load and the entry.
var replayObjectLoaded = func() {}

// loadReplayObject reads the Owner's control object from the root-only host
// state directory: the key keeps its paper-controls/<name>.json form and names
// <StateDir>/<key>. No link may appear anywhere below the state directory, the
// file must be regular and 1..131072 bytes, and the bytes read must be the file
// that was checked.
func (c *Controller) loadReplayObject(ctx context.Context, key string) ([]byte, replayIdentity, error) {
	if !validReplayObjectKey(key) {
		return nil, replayIdentity{}, fail("replay_object_key_invalid")
	}
	// Every component below the state directory is root's, without a link and
	// without group or other write access, so only root can have placed it.
	current := c.cfg.StateDir
	parts := strings.Split(key, "/")
	for i, part := range parts {
		current = filepath.Join(current, part)
		info, err := os.Lstat(current)
		if errors.Is(err, os.ErrNotExist) {
			return nil, replayIdentity{}, fail("replay_object_unavailable")
		}
		uid, _, owned := hostOwner(current)
		if err != nil || info.Mode()&os.ModeSymlink != 0 || (i < len(parts)-1 && !info.IsDir()) || !owned || uid != 0 || info.Mode().Perm()&0o022 != 0 {
			return nil, replayIdentity{}, fail("replay_object_identity_invalid")
		}
	}
	before, err := os.Lstat(current)
	if err != nil || !before.Mode().IsRegular() {
		return nil, replayIdentity{}, fail("replay_object_identity_invalid")
	}
	if before.Size() < 1 || before.Size() > 131072 {
		return nil, replayIdentity{}, fail("replay_object_size_invalid")
	}
	file, err := openNoFollow(current)
	if err != nil {
		return nil, replayIdentity{}, fail("replay_object_unavailable")
	}
	defer file.Close()
	opened, err := file.Stat()
	if err != nil || !os.SameFile(before, opened) {
		return nil, replayIdentity{}, fail("replay_object_identity_invalid")
	}
	raw, err := io.ReadAll(io.LimitReader(file, 131073))
	if err != nil || int64(len(raw)) != before.Size() {
		return nil, replayIdentity{}, fail("replay_object_size_changed")
	}
	replayObjectLoaded()
	return raw, replayIdentity{info: opened, sha256: recoveryHash(raw)}, nil
}

// replayRename, replayRemove and replayRead are the consumption's file
// operations; tests replace them to make one of them fail.
var (
	replayRename = os.Rename
	replayRemove = os.Remove
	replayRead   = func(path string) ([]byte, error) { return readBounded(path, 131072) }
)

// consumeReplayObject removes the control object once the Replay ran, but only
// the file that was read and only while its bytes are unchanged: a replacement
// the Owner wrote while the Replay was executing stays for its own run. The
// file is first renamed aside, so the identity checked is the identity of what
// was taken; anything else is put back unless a newer file took its place. A
// rename can fail where an unlink cannot (a directory that needs a new block
// for the longer name), so the file is then removed in place under the same
// identity check. That check and the unlink are two steps: a file the Owner
// moves onto the key between them is removed without running, which loses a
// run but never repeats one. It reports whether the file that ran is, or may
// be, still at its key.
func (c *Controller) consumeReplayObject(key string, identity replayIdentity) (retained bool) {
	path := filepath.Join(c.cfg.StateDir, filepath.FromSlash(key))
	if identity.info == nil {
		return true
	}
	nonce := recoveryNonce()
	taken := path + ".consumed-" + nonce
	if nonce == "" || replayRename(path, taken) != nil {
		current, err := os.Lstat(path)
		switch {
		case errors.Is(err, os.ErrNotExist):
			return false
		case err != nil:
			return true
		case !os.SameFile(identity.info, current):
			// Another file took its place: it stays for its own run.
			return false
		}
		raw, err := replayRead(path)
		if err != nil {
			return true
		}
		if recoveryHash(raw) != identity.sha256 {
			// Rewritten in place: the Owner's next object, not the one that ran.
			return false
		}
		return replayRemove(path) != nil
	}
	current, err := os.Lstat(taken)
	same := err == nil && os.SameFile(identity.info, current)
	raw, readErr := replayRead(taken)
	if same && readErr == nil && recoveryHash(raw) == identity.sha256 {
		// Even if the removal fails, the name no longer matches a control key.
		_ = replayRemove(taken)
		return false
	}
	// Not the file that ran, or its identity or bytes could not be read:
	// restore it without replacing a newer one. A file put back without a
	// proven identity, or the same file put back unread, may be the object
	// that ran, so it is reported as retained.
	restored := os.Link(taken, path) == nil
	if restored {
		_ = replayRemove(taken)
	}
	return restored && (err != nil || (same && readErr != nil))
}

// withRetainedReplayObject adds control_object_retained to a failed Replay's
// public result, so the Owner learns of the object on every terminal.
func withRetainedReplayObject(err error) error {
	details := map[string]any{}
	var failure *Failure
	if errors.As(err, &failure) {
		for key, value := range failure.Details {
			details[key] = value
		}
	}
	public := PublicError(err, nil)
	for key, value := range public.Details {
		if _, ok := details[key]; !ok {
			details[key] = value
		}
	}
	details["control_object_retained"] = true
	return &Failure{Code: public.Code, Details: details}
}

func (c *Controller) replayFile(path string, raw []byte) (func(), error) {
	parent := filepath.Dir(path)
	if err := os.MkdirAll(parent, 0770); err != nil {
		return nil, fail("replay_file_unavailable")
	}
	if info, err := os.Lstat(parent); err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
		return nil, fail("replay_file_unavailable")
	}
	if c.cfg.ShareFile != nil {
		if err := c.cfg.ShareFile(parent); err != nil {
			return nil, fail("replay_file_unavailable")
		}
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return nil, fail("replay_file_conflict")
	}
	_, e1 := file.Write(raw)
	e2 := file.Sync()
	info, e3 := file.Stat()
	e4 := file.Close()
	cleanup := func() {
		current, e := os.Lstat(path)
		if e == nil && info != nil && os.SameFile(info, current) {
			_ = os.Remove(path)
		}
	}
	if e1 != nil || e2 != nil || e3 != nil || e4 != nil {
		cleanup()
		return nil, fail("replay_file_unavailable")
	}
	if c.cfg.ShareFile != nil {
		if err = c.cfg.ShareFile(path); err != nil {
			cleanup()
			return nil, fail("replay_file_unavailable")
		}
	}
	if err = os.Chmod(path, 0440); err != nil {
		cleanup()
		return nil, fail("replay_file_unavailable")
	}
	return cleanup, nil
}

// ReplayEntry delegates all order, Risk and reconciliation behavior to the
// existing Runtime. Its only writable evidence destination is the unique
// replay operation-log DB; formal Paper SQLite is never an argument.
func (c *Controller) ReplayEntry(ctx context.Context, key string) (out ReplayObservation, resultErr error) {
	if c == nil || ctx == nil || !validReplayObjectKey(key) {
		return out, fail("replay_object_key_invalid")
	}
	control, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "control.lock"), 0)
	if err != nil {
		return out, fail("replay_control_busy")
	}
	defer control()
	producer, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
	if err != nil {
		return out, fail("replay_producer_busy")
	}
	defer producer()
	image, err := c.replayGuard(ctx, "", false)
	if err != nil {
		return out, err
	}
	raw, identity, err := c.loadReplayObject(ctx, key)
	if err != nil {
		return out, err
	}
	defer func() {
		if c.consumeReplayObject(key, identity) {
			out.ControlObjectRetained = true
			if resultErr != nil {
				resultErr = withRetainedReplayObject(resultErr)
			}
		}
	}()
	decisionRaw, decision, err := replayDecision(raw)
	if err != nil {
		return out, err
	}
	nonce := recoveryNonce()
	if !controlInvocation(nonce) {
		return out, fail("replay_identity_unavailable")
	}
	sha := recoveryHash(decisionRaw)
	id := "agent-paper-replay-" + strings.ReplaceAll(decision.TradingDate, "-", "") + "-" + sha[:6] + nonce[:12]
	out = ReplayObservation{Status: "replay_pending", ReplayID: id, DecisionSHA256: sha, ObservedAt: c.now(), Simulation: true, LiveEffect: "none"}
	path := filepath.Join(c.recovery.paper, "runtime/replays", id+".decision.json")
	cleanup, err := c.replayFile(path, decisionRaw)
	if err != nil {
		return out, err
	}
	defer cleanup()
	snapshot, err := c.recovery.snapshot(ctx)
	if err != nil {
		return out, err
	}
	if snapshot["safe_for_resume"] != true {
		return out, fail("replay_account_not_flat")
	}
	if _, err = c.replayGuard(ctx, image, false); err != nil {
		return out, err
	}
	if err = recoveryFresh(snapshot, c.now()); err != nil {
		return out, err
	}
	// A manual request has its own logical invocation. It never overwrites or
	// impersonates the caller's systemd invocation.
	cfg := c.cfg
	cfg.Configuration = map[string]string{}
	for k, v := range c.cfg.Configuration {
		cfg.Configuration[k] = v
	}
	cfg.Configuration["INVOCATION_ID"] = nonce
	manual, err := NewController(cfg)
	if err != nil {
		return out, err
	}
	args := []string{"exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "replay-entry", "--environment", "paper", "--repository-root", "/opt/aiql", "--decision", "/var/lib/aiql/replays/" + id + ".decision.json", "--operation-log-db", "/var/lib/aiql/replays/" + id + ".sqlite3", "--replay-id", id, "--confirm-simulation"}
	result, err := manual.runTrackedRuntime(ctx, "replay-entry", Command{Name: "docker", Args: args, Timeout: 15 * time.Minute})
	if err != nil {
		return out, &Failure{Code: "replay_runtime_terminal_unknown", Details: map[string]any{"replay_id": id, "recovery_required": true}}
	}
	var observed agentpaperexecution.ReplayEntryResult
	if DecodeLastObject(result.Stdout, &observed) != nil || observed.ReplayID != id || observed.OriginalDecisionSHA256 != sha || !observed.Simulation || observed.LiveEffect != "none" || !observed.FinalFlat || !observed.Reconciled {
		_ = c.markUnsafe()
		return out, &Failure{Code: "replay_result_unverified", Details: map[string]any{"replay_id": id, "recovery_required": true}}
	}
	out.Status, out.EntryAttempted, out.ReplayOrderKnown, out.FinalFlat, out.Reconciled, out.ReproducedFailure, out.ObservedAt = "replay_completed", observed.EntryAttempted, observed.ReplayOrderKnown, true, true, observed.ReproducedFailure, c.now()
	return out, nil
}

type ReplayOrderObservation struct {
	Status               string `json:"status"`
	ClientOrderID        string `json:"client_order_id"`
	State                string `json:"state"`
	CancelSent           bool   `json:"cancel_sent"`
	Active               bool   `json:"active"`
	AccountState         string `json:"account_state"`
	Simulation           bool   `json:"simulation"`
	ProductionAccessed   bool   `json:"production_accessed"`
	TransactionAuthority bool   `json:"transaction_authority"`
	LiveEffect           string `json:"live_effect"`
}

// RecoveryOrder only cancels/confirms one existing Replay ID. In particular,
// a pre-cancel zero-active-order requirement would prevent the required cancel.
func (c *Controller) RecoveryOrder(ctx context.Context, id string) (out ReplayOrderObservation, resultErr error) {
	if c == nil || ctx == nil || !replayClientID.MatchString(id) {
		return out, fail("replay_order_id_invalid")
	}
	out = ReplayOrderObservation{Status: "pending", ClientOrderID: id, AccountState: "not_observed", Simulation: true, LiveEffect: "none"}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "replay-recovery.lock"), 0)
	if err != nil {
		return out, fail("replay_recovery_busy")
	}
	defer unlock()
	image, err := c.replayGuard(ctx, "", true)
	if err != nil {
		return out, err
	}
	nonce := recoveryNonce()
	if !controlInvocation(nonce) {
		return out, fail("replay_identity_unavailable")
	}
	container := "/opt/aiql/workspace/automation/agent-paper-safety-" + nonce[:24] + ".json"
	raw := recoveryCanonical(map[string]any{"task_id": "agent-paper-recovery-order", "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": false, "execution_authorization_ttl_minutes": 15})
	cleanup, err := c.replayFile(c.recovery.containerPath(container), raw)
	if err != nil {
		return out, err
	}
	defer cleanup()
	if _, err = c.replayGuard(ctx, image, true); err != nil {
		return out, err
	}
	result, err := c.recovery.objectCommand(ctx, []string{"docker", "exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-host-tool", "broker", "simulation-recovery-order", "--context", container, "--client-order-id", id, "--confirm-simulation", "--format", "json"}, "replay_recovery_failed", 170*time.Second)
	if err != nil {
		_ = c.markUnsafe()
		return out, &Failure{Code: "replay_recovery_failed", Details: map[string]any{"client_order_id": id, "recovery_required": true}}
	}
	data := recoveryMap(result["data"])
	state := recoveryString(data, "state")
	cancel, cancelOK := data["cancel_sent"].(bool)
	if result["schema_version"] != "1" || result["tool"] != "broker" || result["command"] != "simulation-recovery-order" || result["status"] != "ok" || data["simulation"] != true || data["production_accessed"] != false || data["identifiers_redacted"] != true || data["external_state_verified"] != true || data["active"] != false || !cancelOK || !recoveryHas([]string{"cancelled", "rejected", "filled"}, state) {
		_ = c.markUnsafe()
		return out, &Failure{Code: "replay_recovery_unverified", Details: map[string]any{"client_order_id": id, "recovery_required": true}}
	}
	out.Status, out.State, out.CancelSent = "verified", state, cancel
	if state == "filled" {
		_ = c.markUnsafe()
		return out, &Failure{Code: "replay_recovery_filled", Details: map[string]any{"client_order_id": id, "recovery_required": true}}
	}
	return out, nil
}
