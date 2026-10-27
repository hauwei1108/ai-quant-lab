package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

type replayFixture struct {
	t                                                         *testing.T
	f                                                         *recoveryFixture
	c                                                         *Controller
	object                                                    []byte
	key, mode, orderState                                     string
	heads, downloads, deletes, snapshots, entries, recoveries int
	ids, databases                                            []string
	afterDownload                                             func()
	owner                                                     func(path string) (int, int, bool)
}

func newReplayFixture(t *testing.T) *replayFixture {
	t.Helper()
	f := newRecoveryFixture(t)
	_ = os.Remove(f.r.contextPath)
	_ = os.Remove(f.r.brokerContext)
	p := &replayFixture{t: t, f: f, key: "paper-controls/replay/private-test.json", orderState: "cancelled"}
	issued := time.Date(2026, 8, 26, 8, 18, 0, 0, paperdayLocation())
	decision := agentpaper.Decision{SchemaVersion: 1, TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionEnter, IssuedAt: issued, ExpiresAt: issued.Add(17 * time.Minute), Simulation: true, LiveEffect: "none", Rationale: "PRIVATE_REPLAY_RATIONALE"}
	p.object = recoveryCanonical(map[string]any{"control_schema_version": 2, "purpose": "replay", "release_id": "private-replay", "runtime_context": nil, "replay_decision": decision})
	cfg := f.r.cfg
	cfg.Configuration = map[string]string{"runtime_state_dir": filepath.Join(cfg.Root, "mirror"), "INVOCATION_ID": strings.Repeat("a", 32)}
	var err error
	p.c, err = NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	f.override = p.run
	previous := replayObjectLoaded
	replayObjectLoaded = func() {
		p.heads++
		p.downloads++
		if p.afterDownload != nil {
			p.afterDownload()
		}
	}
	t.Cleanup(func() { replayObjectLoaded = previous })
	// The control object is root's on the host; the fixture owns its files.
	previousOwner := hostOwner
	hostOwner = func(path string) (int, int, bool) {
		if p.owner != nil {
			return p.owner(path)
		}
		return 0, 0, true
	}
	t.Cleanup(func() { hostOwner = previousOwner })
	return p
}

// controlPath is where the Owner puts the control object on the host:
// <StateDir>/<key>, root-only.
func (p *replayFixture) controlPath() string {
	return filepath.Join(p.c.cfg.StateDir, filepath.FromSlash(p.key))
}

// replay places the control object, runs the Replay and records whether the
// object was consumed.
func (p *replayFixture) replay() (ReplayObservation, error) {
	path := p.controlPath()
	placed := validReplayObjectKey(p.key) && p.mode != "head_error"
	if placed {
		if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
			p.t.Fatal(err)
		}
		raw := p.object
		if p.mode == "large" {
			raw = make([]byte, 131073)
		}
		target := path
		if p.mode == "link" {
			target = path + ".target"
		}
		if err := os.WriteFile(target, raw, 0o600); err != nil {
			p.t.Fatal(err)
		}
		if p.mode == "link" {
			if err := os.Symlink(target, path); err != nil {
				p.t.Fatal(err)
			}
		}
	}
	out, err := p.c.ReplayEntry(context.Background(), p.key)
	if validReplayObjectKey(p.key) && placed && !recoveryExists(path) {
		p.deletes++
	}
	return out, err
}
func paperdayLocation() *time.Location { return time.FixedZone("Asia/Taipei", 8*3600) }
func (p *replayFixture) run(command Command) (CommandResult, bool) {
	if command.Name == "docker" && len(command.Args) > 0 && command.Args[0] == "inspect" && decisionArg(command.Args, "--format") == "{{.Id}}" {
		return CommandResult{Stdout: []byte(strings.Repeat("c", 64))}, true
	}
	if strings.Contains(strings.Join(command.Args, " "), "simulation-snapshot") {
		p.snapshots++
		if !regexp.MustCompile(`^/opt/aiql/workspace/automation/agent-paper-observation-[a-f0-9]{24}\.json$`).MatchString(decisionArg(command.Args, "--context")) {
			p.t.Fatal("snapshot would be rejected by formal gateway", command.Args)
		}
	}
	if decisionCommand(command.Args, "paper-day") == "replay-entry" {
		p.entries++
		if p.mode == "object_replaced" {
			if err := os.WriteFile(p.controlPath()+".new", []byte("{\"replacement\":true}\n"), 0o600); err != nil {
				p.t.Fatal(err)
			}
			if err := os.Rename(p.controlPath()+".new", p.controlPath()); err != nil {
				p.t.Fatal(err)
			}
		}
		if p.mode == "object_edited" {
			// The Owner rewrites the same file in place: same inode, new bytes.
			if err := os.WriteFile(p.controlPath(), []byte("{\"edited\":true}\n"), 0o600); err != nil {
				p.t.Fatal(err)
			}
		}
		if command.Args[1] != strings.Repeat("c", 64) || decisionArg(command.Args, "--environment") != "paper" || !recoveryHas(command.Args, "--confirm-simulation") || decisionArg(command.Args, "--db") != "" {
			p.t.Fatal("Replay escaped exact Runtime or formal DB isolation")
		}
		id := decisionArg(command.Args, "--replay-id")
		p.ids = append(p.ids, id)
		db := decisionArg(command.Args, "--operation-log-db")
		if db != "/var/lib/aiql/replays/"+id+".sqlite3" {
			p.t.Fatal("shared Replay DB", db)
		}
		p.databases = append(p.databases, db)
		path := filepath.Join(p.f.r.paper, "runtime", strings.TrimPrefix(decisionArg(command.Args, "--decision"), "/var/lib/aiql/"))
		raw, err := os.ReadFile(path)
		if err != nil {
			p.t.Fatal(err)
		}
		expected, _, err := replayDecision(p.object)
		if err != nil || string(raw) != string(expected) {
			p.t.Fatal("historical decision bytes were rewritten")
		}
		if info, err := os.Stat(path); err != nil || info.Mode().Perm()&0222 != 0 {
			p.t.Fatal("historical decision is writable")
		}
		intent, _, found, err := runtimeCommandObservation(p.c.runtimeCommandPath())
		if err != nil || !found || intent.Action != "replay-entry" || intent.InvocationID == p.c.cfg.Configuration["INVOCATION_ID"] || !controlInvocation(intent.InvocationID) {
			p.t.Fatal("manual Replay lacks independent durable identity", intent, err)
		}
		if p.f.locks.held[filepath.Join(p.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 {
			p.t.Fatal("Replay held safety mutex")
		}
		if p.mode == "runtime_nonzero" {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_RUNTIME_TRACE")}, true
		}
		value := agentpaperexecution.ReplayEntryResult{ReplayID: id, OriginalDecisionSHA256: recoveryHash(raw), EntryAttempted: true, ReplayOrderKnown: true, FinalFlat: true, Reconciled: true, Simulation: true, LiveEffect: "none"}
		if p.mode == "wrong_identity" {
			value.ReplayID += "foreign"
		}
		if p.mode == "not_flat" {
			value.FinalFlat = false
		}
		if p.mode == "hash_drift" {
			value.OriginalDecisionSHA256 = strings.Repeat("d", 64)
		}
		// The independent log file is durable and must survive transport cleanup.
		if err = os.WriteFile(filepath.Join(p.f.r.paper, "runtime/replays", id+".sqlite3"), []byte("retained replay evidence"), 0600); err != nil {
			p.t.Fatal(err)
		}
		return recoveryTestObject(value), true
	}
	if recoveryHas(command.Args, "simulation-recovery-order") {
		p.recoveries++
		if p.snapshots != 0 {
			p.t.Fatal("cancel was blocked behind a zero-account precondition")
		}
		id := decisionArg(command.Args, "--client-order-id")
		if !replayClientID.MatchString(id) || !recoveryHas(command.Args, "--confirm-simulation") {
			p.t.Fatal("cancel scope changed")
		}
		path := p.c.recovery.containerPath(decisionArg(command.Args, "--context"))
		raw, err := os.ReadFile(path)
		if err != nil {
			p.t.Fatal(err)
		}
		var v map[string]any
		_ = json.Unmarshal(raw, &v)
		if v["task_id"] != "agent-paper-recovery-order" || v["mode"] != "simulation" || v["trading"] != false || v["execution_authorization_ttl_minutes"] != float64(15) {
			p.t.Fatal("recovery context granted trading or changed native Risk TTL")
		}
		if p.f.locks.held[filepath.Join(p.c.cfg.StateDir, "agent-paper-safety.lock")] > 0 || p.f.locks.held[filepath.Join(p.c.cfg.StateDir, "portfolio-runtime.lock")] > 0 {
			p.t.Fatal("cancel waited behind a producer or held safety lock")
		}
		if p.mode == "recovery_error" {
			return CommandResult{ExitCode: 1, Stderr: []byte("PRIVATE_SECRET")}, true
		}
		data := map[string]any{"state": p.orderState, "active": false, "cancel_sent": true, "external_state_verified": true, "simulation": true, "production_accessed": false, "identifiers_redacted": true, "private": "PRIVATE_SECRET"}
		if p.mode == "unknown_order" {
			data["active"] = true
		}
		if p.mode == "missing_cancel" {
			delete(data, "cancel_sent")
		}
		return recoveryTestObject(map[string]any{"schema_version": "1", "tool": "broker", "command": "simulation-recovery-order", "status": "ok", "data": data}), true
	}
	return CommandResult{}, false
}
func (p *replayFixture) assertPrivate(out any, err error) {
	p.t.Helper()
	raw, _ := json.Marshal(out)
	if strings.Contains(string(raw), "PRIVATE_") || err != nil && strings.Contains(err.Error(), "PRIVATE_") {
		p.t.Fatal("Replay private material escaped")
	}
	p.f.assertNoToggle()
}
func (p *replayFixture) assertTemporaryClean() {
	p.t.Helper()
	for _, pattern := range []string{filepath.Join(p.c.cfg.StateDir, ".replay-control-*"), filepath.Join(filepath.Dir(p.controlPath()), "*.consumed-*"), filepath.Join(p.f.r.paper, "runtime/replays/*.decision.json"), filepath.Join(p.f.r.paper, "workspace/automation/agent-paper-safety-*.json")} {
		paths, _ := filepath.Glob(pattern)
		if len(paths) > 0 {
			p.t.Fatal("Replay transport residue", paths)
		}
	}
	p.f.assertClean()
}

func TestReplayEntryKeepsHistoricalClockAndIndependentAttemptEvidence(t *testing.T) {
	p := newReplayFixture(t)
	for attempt := 0; attempt < 2; attempt++ {
		out, err := p.replay()
		p.assertPrivate(out, err)
		if err != nil || out.Status != "replay_completed" || !out.FinalFlat || !out.Reconciled || !out.EntryAttempted {
			t.Fatal(out, err)
		}
		p.assertTemporaryClean()
		if recoveryExists(p.c.runtimeCommandPath()) || recoveryExists(p.c.recovery.gate) {
			t.Fatal("successful Replay left safety uncertainty")
		}
	}
	if p.entries != 2 || p.snapshots != 2 || p.deletes != 2 || p.ids[0] == p.ids[1] || p.databases[0] == p.databases[1] || p.c.cfg.Configuration["INVOCATION_ID"] != strings.Repeat("a", 32) {
		t.Fatal("Replay identity reused or caller identity changed")
	}
	for _, id := range p.ids {
		raw, err := os.ReadFile(filepath.Join(p.f.r.paper, "runtime/replays", id+".sqlite3"))
		if err != nil || string(raw) != "retained replay evidence" {
			t.Fatal("durable evidence removed")
		}
	}
}
func TestReplayEntryAdmissionRejectsActiveOrUnknownStateBeforeReadingTheObject(t *testing.T) {
	for _, scenario := range []string{"context", "mirror_context", "trial_context", "timers", "queued", "gate", "pending", "live", "broker_image"} {
		t.Run(scenario, func(t *testing.T) {
			p := newReplayFixture(t)
			switch scenario {
			case "context":
				p.f.write("paper/runtime/agent-paper-runtime-context.json", []byte(`{}`))
			case "mirror_context":
				p.f.write("mirror/agent-paper-runtime-context.json", []byte(`{}`))
			case "trial_context":
				p.f.write("paper/runtime/qualified-single-day-paper-trial-runtime-context.json", []byte(`{}`))
			case "timers":
				p.f.active = true
			case "queued":
				p.f.trialQueued = true
			case "gate":
				p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("foreign"))
			case "pending":
				p.f.write("host/runtime-command.pending.json", []byte(`{"foreign":true}`))
			case "live", "broker_image":
				p.f.override = func(command Command) (CommandResult, bool) {
					if scenario == "live" && command.Name == "docker" && command.Args[len(command.Args)-1] == "aiql-live" {
						return CommandResult{Stdout: []byte("running")}, true
					}
					if scenario == "broker_image" && command.Name == "readlink" {
						return CommandResult{Stdout: []byte("/wrong")}, true
					}
					return p.run(command)
				}
			}
			out, err := p.replay()
			p.assertPrivate(out, err)
			if err == nil || p.heads != 0 || p.entries != 0 || p.snapshots != 0 {
				t.Fatal("unsafe state crossed Replay admission", scenario, err)
			}
		})
	}
}
func TestReplayObjectAndV2ScopeAreBoundedWithoutPrintingPayload(t *testing.T) {
	for _, scenario := range []string{"bad_key", "traversal", "head_error", "large", "link", "purpose", "context", "manifest", "decision"} {
		t.Run(scenario, func(t *testing.T) {
			p := newReplayFixture(t)
			p.mode = scenario
			if scenario == "bad_key" {
				p.key = "another-prefix/replay.json"
			}
			if scenario == "traversal" {
				p.key = "paper-controls/../replay.json"
			}
			var v map[string]any
			_ = json.Unmarshal(p.object, &v)
			switch scenario {
			case "purpose":
				v["purpose"] = "activate"
			case "context":
				v["runtime_context"] = map[string]any{"trading": true}
			case "manifest":
				v["manifest"] = map[string]any{}
			case "decision":
				v["replay_decision"].(map[string]any)["simulation"] = false
			}
			p.object = recoveryCanonical(v)
			out, err := p.replay()
			p.assertPrivate(out, err)
			if err == nil || p.entries != 0 || p.snapshots != 0 {
				t.Fatal("invalid control reached Broker", scenario, err)
			}
			p.assertTemporaryClean()
		})
	}
}
func TestReplayRechecksImageContextAndSnapshotBeforeEntry(t *testing.T) {
	for _, scenario := range []string{"image", "context", "active_orders", "unknown_orders", "position"} {
		t.Run(scenario, func(t *testing.T) {
			p := newReplayFixture(t)
			switch scenario {
			case "image":
				p.afterDownload = func() {
					p.f.write("deployments/paper.current", []byte(strings.ReplaceAll(p.f.image, strings.Repeat("a", 64), strings.Repeat("b", 64))))
				}
			case "context":
				p.afterDownload = func() { p.f.write("paper/runtime/agent-paper-runtime-context.json", []byte(`{}`)) }
			case "active_orders":
				p.f.activeOrders = 1
			case "unknown_orders":
				p.f.unknown = 1
			case "position":
				p.f.positions = 1
			}
			out, err := p.replay()
			p.assertPrivate(out, err)
			if err == nil || p.entries != 0 {
				t.Fatal("drift/unsafe snapshot reached entry", scenario, err)
			}
			p.assertTemporaryClean()
		})
	}
}
func TestReplayUnknownRuntimeKeepsSharedGateAndReportsExactRecoveryID(t *testing.T) {
	for _, mode := range []string{"runtime_nonzero", "transport", "wrong_identity", "not_flat", "hash_drift"} {
		t.Run(mode, func(t *testing.T) {
			p := newReplayFixture(t)
			p.mode = mode
			if mode == "transport" {
				runner := recoveryTestRunner(func(ctx context.Context, command Command) (CommandResult, error) {
					result, err := p.f.run(ctx, command)
					if decisionCommand(command.Args, "paper-day") == "replay-entry" {
						return result, context.DeadlineExceeded
					}
					return result, err
				})
				p.c.cfg.Runner, p.c.recovery.cfg.Runner = runner, runner
			}
			out, err := p.replay()
			p.assertPrivate(out, err)
			failure, ok := err.(*Failure)
			if !ok || failure.PublicDetails()["replay_id"] != out.ReplayID || failure.PublicDetails()["recovery_required"] != true || !recoveryExists(p.c.recovery.gate) {
				t.Fatal("unknown Replay lost recovery identity", out, err)
			}
			if mode != "hash_drift" && !recoveryExists(p.c.runtimeCommandPath()) {
				t.Fatal("unknown Docker terminal lost marker")
			}
			p.assertTemporaryClean()
			_, secondErr := p.replay()
			if secondErr == nil || p.entries != 1 {
				t.Fatal("unknown Replay blindly resubmitted")
			}
		})
	}
}
func TestReplayRecoveryOrderOnlyCancelsExactReplayIdentity(t *testing.T) {
	for _, state := range []string{"cancelled", "rejected", "filled"} {
		t.Run(state, func(t *testing.T) {
			p := newReplayFixture(t)
			p.orderState = state
			p.f.positions = 1
			p.f.activeOrders = 1
			p.f.unknown = 1
			p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("foreign"))
			id := "agent-paper-replay-20260826-abcdef012345-entry"
			out, err := p.c.RecoveryOrder(context.Background(), id)
			p.assertPrivate(out, err)
			if (err != nil) != (state == "filled") || out.State != state || out.Active || out.AccountState != "not_observed" || p.recoveries != 1 || p.entries != 0 || p.snapshots != 0 {
				t.Fatal("cancel altered source scope", out, err)
			}
			raw, _ := os.ReadFile(p.c.recovery.gate)
			if string(raw) != "foreign" {
				t.Fatal("cancel cleared another Gate")
			}
			p.assertTemporaryClean()
		})
	}
	for _, id := range []string{"agent-paper-20260826-entry", "agent-paper-replay-20260826-abcdef-recovery-exit", "../entry", "agent-paper-replay-20260826-abc-exit"} {
		p := newReplayFixture(t)
		_, err := p.c.RecoveryOrder(context.Background(), id)
		if err == nil || len(p.f.calls) != 0 {
			t.Fatal("non-Replay cancel admitted", id)
		}
	}
}
func TestReplayRecoveryOrderUnknownResponseRemainsUnverified(t *testing.T) {
	for _, mode := range []string{"recovery_error", "unknown_order", "missing_cancel"} {
		t.Run(mode, func(t *testing.T) {
			p := newReplayFixture(t)
			p.mode = mode
			out, err := p.c.RecoveryOrder(context.Background(), "agent-paper-replay-20260826-abcdef012345-exit")
			p.assertPrivate(out, err)
			if err == nil || out.Status == "verified" || p.recoveries != 1 || !recoveryExists(p.c.recovery.gate) {
				t.Fatal(out, err)
			}
			p.assertTemporaryClean()
		})
	}
}

func TestReplayConditionalObjectCleanupCannotMaskSafeRuntimeTerminal(t *testing.T) {
	p := newReplayFixture(t)
	// A control object not owned by root, or under a group-writable directory,
	// is refused before it is read.
	p.owner = func(path string) (int, int, bool) { return 1000, 1000, true }
	if out, err := p.replay(); err == nil || PublicError(err, nil).Code != "replay_object_identity_invalid" || p.entries != 0 || p.heads != 0 {
		t.Fatalf("foreign owner: %+v %v", out, err)
	}
	p.owner = nil
	if err := os.Chmod(filepath.Dir(p.controlPath()), 0o770); err != nil {
		t.Fatal(err)
	}
	if out, err := p.replay(); err == nil || PublicError(err, nil).Code != "replay_object_identity_invalid" || p.entries != 0 {
		t.Fatalf("group-writable directory: %+v %v", out, err)
	}
	if err := os.Chmod(filepath.Dir(p.controlPath()), 0o700); err != nil {
		t.Fatal(err)
	}
	// The Owner replaces the control object while the Replay runs: the safe
	// terminal stands and the replacement stays for its own run.
	p.mode = "object_replaced"
	out, err := p.replay()
	p.assertPrivate(out, err)
	raw, readErr := os.ReadFile(p.controlPath())
	if err != nil || !out.FinalFlat || p.entries != 1 || p.deletes != 0 || readErr != nil || string(raw) != "{\"replacement\":true}\n" {
		t.Fatal(out, err, string(raw), readErr)
	}
	p.assertTemporaryClean()
}

func TestReplayConsumptionKeepsTheOwnersNextObjectAndReportsARetainedOne(t *testing.T) {
	type outcome struct {
		retained bool
		content  string
		failure  string
	}
	for name, want := range map[string]outcome{
		"edited_in_place":            {content: "{\"edited\":true}\n"},
		"rename_fails":               {},
		"rename_fails_edited":        {content: "{\"edited\":true}\n"},
		"rename_and_removal_fail":    {retained: true, content: "object"},
		"removal_after_rename_fails": {},
		"taken_file_unreadable":      {retained: true, content: "object"},
		"retained_after_a_failure":   {retained: true, content: "object", failure: "replay_runtime_terminal_unknown"},
	} {
		t.Run(name, func(t *testing.T) {
			p := newReplayFixture(t)
			previousRename, previousRemove, previousRead := replayRename, replayRemove, replayRead
			t.Cleanup(func() { replayRename, replayRemove, replayRead = previousRename, previousRemove, previousRead })
			refuse := func(string, string) error { return syscall.ENOSPC }
			switch name {
			case "taken_file_unreadable":
				// The rename succeeds but the taken file cannot be read: it
				// goes back to its key and is reported as retained.
				replayRead = func(path string) ([]byte, error) {
					if strings.Contains(path, ".consumed-") {
						return nil, syscall.EMFILE
					}
					return readBounded(path, 131072)
				}
			case "retained_after_a_failure":
				// A Replay that fails after the load still reports the object.
				p.mode = "not_flat"
				replayRename = refuse
				replayRemove = func(string) error { return syscall.EIO }
			case "edited_in_place":
				p.mode = "object_edited"
			case "rename_fails":
				replayRename = refuse
			case "rename_fails_edited":
				p.mode = "object_edited"
				replayRename = refuse
			case "rename_and_removal_fail":
				replayRename = refuse
				replayRemove = func(string) error { return syscall.EIO }
			case "removal_after_rename_fails":
				// The taken file keeps a name no control key can match.
				replayRemove = func(path string) error {
					if strings.Contains(path, ".consumed-") {
						return syscall.EIO
					}
					return os.Remove(path)
				}
			}
			out, err := p.replay()
			p.assertPrivate(out, err)
			if want.failure != "" {
				public := PublicError(err, nil)
				replayID, _ := public.Details["replay_id"].(string)
				if err == nil || public.Code != want.failure || public.Details["control_object_retained"] != true || public.Details["recovery_required"] != true || !strings.HasPrefix(replayID, "agent-paper-replay-") || p.entries != 1 {
					t.Fatalf("failed Replay lost the retained object: %+v %+v %v", out, public, err)
				}
				if raw, readErr := os.ReadFile(p.controlPath()); readErr != nil || string(raw) != string(p.object) {
					t.Fatalf("retained object: %q %v", raw, readErr)
				}
				return
			}
			if err != nil || out.Status != "replay_completed" || p.entries != 1 || out.ControlObjectRetained != want.retained {
				t.Fatalf("%+v %v", out, err)
			}
			raw, readErr := os.ReadFile(p.controlPath())
			switch want.content {
			case "":
				if !errors.Is(readErr, os.ErrNotExist) {
					t.Fatalf("the object that ran stayed at its key: %q %v", raw, readErr)
				}
			case "object":
				if readErr != nil || string(raw) != string(p.object) {
					t.Fatalf("retained object: %q %v", raw, readErr)
				}
			default:
				if readErr != nil || string(raw) != want.content {
					t.Fatalf("the Owner's next object was not kept: %q %v", raw, readErr)
				}
			}
			if name == "removal_after_rename_fails" {
				residue, _ := filepath.Glob(filepath.Join(filepath.Dir(p.controlPath()), "*.consumed-*"))
				if len(residue) != 1 || validReplayObjectKey(strings.TrimPrefix(filepath.ToSlash(residue[0]), filepath.ToSlash(p.c.cfg.StateDir)+"/")) {
					t.Fatalf("taken object residue: %v", residue)
				}
				return
			}
			p.assertTemporaryClean()
		})
	}
}

func TestReplayRecoveryDoesNotWaitForAnIndependentSafetyWorker(t *testing.T) {
	p := newReplayFixture(t)
	p.f.override = func(command Command) (CommandResult, bool) {
		if command.Name == "systemctl" && len(command.Args) > 1 && command.Args[0] == "show" && recoveryHas(command.Args, "aiql-portfolio-paper-failure-safety.service") {
			t.Fatal("risk reduction queued behind service-idle observation")
		}
		return p.run(command)
	}
	out, err := p.c.RecoveryOrder(context.Background(), "agent-paper-replay-20260826-abcdef012345-entry")
	if err != nil || out.State != "cancelled" || p.recoveries != 1 {
		t.Fatal(out, err)
	}
}
