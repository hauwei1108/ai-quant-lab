package papercontrol

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// dailyFake plays the Repository's preparation Tool inside the isolated
// candidate container: it writes the candidate the way ops paper-daily-prepare
// does, or fails with a bounded error.
type dailyFake struct {
	f         *hostFixture
	fail      bool
	rehearsal recoveryObject
	plant     func(directory string)
	run       string
	runs      int
	snapshot  string
	events    []Event
}

// canonicalWAL writes a WAL canonical SQLite whose writer closed cleanly, so
// it has no -wal or -shm: the state a read-only mount cannot open.
func canonicalWAL(t *testing.T, path string) {
	t.Helper()
	db, err := sql.Open("sqlite", "file:"+path)
	if err != nil {
		t.Fatal(err)
	}
	for _, statement := range []string{"PRAGMA journal_mode=WAL", "CREATE TABLE runtime_events(id INTEGER)", "INSERT INTO runtime_events VALUES (1)"} {
		if _, err = db.Exec(statement); err != nil {
			t.Fatal(err)
		}
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	for _, suffix := range []string{"-wal", "-shm"} {
		if _, err = os.Lstat(path + suffix); err == nil {
			t.Fatal("canonical fixture kept " + suffix)
		}
	}
}

// snapshotsLeft counts the SQLite snapshots a run left behind.
func snapshotsLeft(t *testing.T, root string) int {
	t.Helper()
	entries, err := os.ReadDir(filepath.Join(root, "sqlite-snapshots"))
	if err != nil && !os.IsNotExist(err) {
		t.Fatal(err)
	}
	return len(entries)
}

// snapshotJournal reads the database mounted read-only at target while the
// container runs and reports its journal format and rows.
func snapshotJournal(t *testing.T, args []string, target string) string {
	t.Helper()
	source := ""
	for i, arg := range args {
		if arg == "--mount" && strings.HasSuffix(args[i+1], ",target="+target+",readonly") {
			source = strings.TrimSuffix(strings.TrimPrefix(args[i+1], "type=bind,source="), ",target="+target+",readonly")
		}
	}
	raw, err := os.ReadFile(filepath.Join(source, "runtime.sqlite3"))
	if err != nil || len(raw) < 20 {
		return "absent"
	}
	db, err := sql.Open("sqlite", "file:"+filepath.Join(source, "runtime.sqlite3")+"?mode=ro")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var rows int
	if err = db.QueryRow("SELECT count(*) FROM runtime_events").Scan(&rows); err != nil {
		t.Fatal(err)
	}
	// Bytes 18 and 19 are 1 for a rollback journal and 2 for WAL.
	if !bytes.Equal(raw[18:20], []byte{1, 1}) {
		return "wal"
	}
	return fmt.Sprintf("rollback:%d", rows)
}

// dailyHost is a Paper host with a healthy paused Paper, the active daily
// Context and a labeled candidate image.
func dailyHost(t *testing.T) (*hostFixture, *Deployment, *dailyFake) {
	t.Helper()
	f, _ := capabilityHost(t)
	fake := &dailyFake{f: f}
	f.runs = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		if !strings.Contains(text, " --name aiql-daily-prepare-") {
			return CommandResult{}, false
		}
		fake.run = text
		fake.runs++
		fake.snapshot = snapshotJournal(f.t, cmd.Args, dailyCanonicalMount)
		if fake.fail {
			return CommandResult{ExitCode: 1, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "daily_native_rehearsal_failed", "message": "PRIVATE_TOOL_TRACE"}}), Stderr: []byte("PRIVATE_TOOL_TRACE")}, true
		}
		directory := ""
		for i, arg := range cmd.Args {
			if arg == "--mount" && strings.HasSuffix(cmd.Args[i+1], ",target="+dailyCandidateMount) {
				directory = strings.TrimSuffix(strings.TrimPrefix(cmd.Args[i+1], "type=bind,source="), ",target="+dailyCandidateMount)
			}
		}
		if directory == "" {
			f.t.Fatal("candidate directory not mounted", text)
		}
		writeDailyCandidate(f.t, directory, decisionArg(cmd.Args, "--release-id"), decisionArg(cmd.Args, "--image-digest"), fake.rehearsal)
		if fake.plant != nil {
			fake.plant(directory)
		}
		return recoveryTestObject(recoveryObject{"status": "portfolio_candidate_prepared"}), true
	}
	f.cfg.Emit = func(event Event) { fake.events = append(fake.events, event) }
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { unfreeze(filepath.Join(f.cfg.Root, "daily-candidates")) })
	return f, d, fake
}

// writeDailyCandidate writes a prepared candidate the migration accepts.
func writeDailyCandidate(t *testing.T, directory, release, image string, rehearsal recoveryObject) {
	t.Helper()
	names := []string{"contexts/" + release + ".json", "releases/" + release + "-program.json", "releases/" + release + ".json", "rosters/" + release + ".json", "experimental-paper-entries/" + release + ".yaml"}
	files := map[string][]byte{
		names[0]: recoveryCanonical(recoveryObject{"daily_context_schema_version": 1, "context_id": "paper-daily-selection", "task_id": "paper-daily-selection", "mode": "paper", "status": "active", "product": "TMF", "maximum_total_contracts": 1, "maximum_planned_loss_twd": 4000, "operational_release_id": release, "exact_image_digest": image, "simulation": true, "live_effect": "none"}),
		names[1]: recoveryCanonical(recoveryObject{"portfolio_program_schema_version": 1}),
		names[2]: recoveryCanonical(recoveryObject{"manifest": true}),
		names[3]: recoveryCanonical(recoveryObject{"paper_roster_schema_version": 1, "strategies": []any{}}),
		names[4]: []byte("entry: true\n"),
	}
	artifacts := []any{}
	refs := map[string]recoveryObject{}
	for _, name := range names {
		path := filepath.Join(directory, "runtime-control", filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, files[name], 0o640); err != nil {
			t.Fatal(err)
		}
		refs[name] = recoveryObject{"path": "workspace/automation/runtime-control/" + name, "sha256": recoveryHash(files[name])}
		artifacts = append(artifacts, refs[name])
	}
	selector := []byte(`{"paper_selector_schema_version":1,"version":"2.0.0"}` + "\n")
	if err := os.WriteFile(filepath.Join(directory, "selector.json"), selector, 0o640); err != nil {
		t.Fatal(err)
	}
	metadata := recoveryObject{"portfolio_candidate_schema_version": 2, "release_id": release, "image_digest": image, "starts_on": "2026-10-26", "context_reference": refs[names[0]], "portfolio_program_reference": refs[names[1]], "portfolio_program": recoveryObject{"strategy_contexts": []any{recoveryObject{"strategy_id": "a"}, recoveryObject{"strategy_id": "b"}}}, "strategy_context_references": []any{}, "manifest_path": "workspace/automation/runtime-control/" + names[2], "entry_path": "workspace/automation/runtime-control/" + names[4], "artifacts": artifacts, "selector": recoveryObject{"path": "selector.json", "sha256": recoveryHash(selector)}, "roster": recoveryObject{"strategies": []any{}}, "rejected": []any{}, "paper_changed": false, "live_effect": "none", "selection_rehearsal": nil}
	if rehearsal != nil {
		metadata["selection_rehearsal"] = rehearsal
	}
	if err := os.WriteFile(filepath.Join(directory, "prepared.json"), recoveryCanonical(metadata), 0o640); err != nil {
		t.Fatal(err)
	}
}

// unfreeze gives the temporary directory's cleanup its write permission back.
func unfreeze(root string) {
	_ = filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err == nil && entry.IsDir() {
			_ = os.Chmod(path, 0o755)
		}
		return nil
	})
}

func dailyEncoded(value recoveryObject) string {
	return base64.RawURLEncoding.EncodeToString(recoveryCanonical(value))
}

func TestPrepareDailyMaterializesTheCandidateInAnIsolatedContainerAndFreezesIt(t *testing.T) {
	f, d, fake := dailyHost(t)
	lock := filepath.Join(f.cfg.StateDir, "candidate-control.lock")
	locked := false
	f.commandHook = func(text string) {
		if strings.Contains(text, "aiql-daily-prepare-") && f.locks.Owned(lock) {
			locked = true
		}
	}
	value, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r7", "image_digest": f.image}))
	if err != nil || value["status"] != "portfolio_candidate_prepared" || value["release_id"] != "daily-r7" || value["strategy_count"] != 2 || value["paper_changed"] != false || value["live_effect"] != "none" || !locked {
		t.Fatalf("value=%s err=%v locked=%v", recoveryCanonical(value), err, locked)
	}
	directory := filepath.Join(f.cfg.Root, "daily-candidates", "daily-r7")
	for _, want := range []string{"docker run --rm --pull never --name aiql-daily-prepare-", " --network none --read-only --user 10001:10001 --cap-drop ALL --security-opt no-new-privileges:true --memory 512m --pids-limit 128 --tmpfs /tmp:rw,nosuid,nodev,size=128m --env AIQL_IMAGE_DIGEST=" + f.image + " --env AIQL_DAILY_REHEARSAL_ISOLATED=1 --tmpfs /opt/aiql/workspace/signals:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=64m --tmpfs /opt/aiql/workspace/automation/agent-paper-inbox:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m --mount type=bind,source=" + filepath.Join(f.paper(), "workspace", "data", "market") + ",target=/opt/aiql/workspace/data/market,readonly --mount type=bind,source=" + filepath.Join(f.cfg.Root, "sqlite-snapshots", "snapshot-"), ",target=/run/aiql-canonical,readonly --mount type=bind,source=" + filepath.Join(f.paper(), "runtime", deploymentContexts[0]) + ",target=/run/aiql-original-context.json,readonly --mount type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=/opt/aiql/workspace/automation/runtime-control --mount type=bind,source=" + directory + ",target=/run/aiql-daily-candidate " + f.image + " /opt/venv/bin/python -B /opt/aiql/tools/ops/bin/ops.py paper-daily-prepare --release-id daily-r7 --image-digest " + f.image + " --original-context /run/aiql-original-context.json --source-db /run/aiql-canonical/runtime.sqlite3 --output /run/aiql-daily-candidate/prepared.json"} {
		if !strings.Contains(fake.run, want) {
			t.Fatalf("run lacks %q:\n%s", want, fake.run)
		}
	}
	// The container read a consistent rollback-journal snapshot, which a
	// read-only mount opens without -shm; the snapshot is gone afterwards.
	if fake.snapshot != "rollback:1" || snapshotsLeft(t, f.cfg.Root) != 0 {
		t.Fatalf("snapshot=%s", fake.snapshot)
	}
	for _, forbidden := range []string{"/run/aiql-broker", "--replay-proposal", "PRIVATE", "/run/aiql-secrets"} {
		if strings.Contains(fake.run, forbidden) {
			t.Fatalf("run carries %q", forbidden)
		}
	}
	label := "docker image inspect --format {{index .Config.Labels \"org.aiql.component\"}} " + f.image
	seed := "python3 -B " + candidateSeeder + " --seed-market daily-r7"
	run := "docker run --rm --pull never --name aiql-daily-prepare-daily-r7 "
	if !(f.index(label) < f.index(run) && f.index(run) < f.index(seed)) {
		t.Fatalf("order: %v", f.calls)
	}
	// The seeder is handed every Paper timer and service to check under its lock.
	timers, services := paperIdleUnits()
	if f.index(seed+" "+strings.Join(append(timers, services...), " ")) < 0 {
		t.Fatalf("seed lacks the Paper units: %v", f.calls)
	}
	// The release-named helper is removed and proven gone before the
	// directory is touched and again after the run, before anything it wrote
	// is read or frozen.
	remove, gone := "docker rm -f aiql-daily-prepare-daily-r7", "docker ps -a --filter name=^/aiql-daily-prepare-daily-r7$ --format {{.Names}}"
	if f.count(remove) != 2 || f.count(gone) != 2 || f.index(gone) > f.index(run) || f.findLast(gone) == "" || f.indexLast(gone) < f.index(run) || f.indexLast(gone) > f.index(seed) {
		t.Fatalf("helper cleanup: %v", f.calls)
	}
	// Every file 0440 and every directory 0550, root with the Runtime group.
	for _, name := range []string{"prepared.json", "selector.json", "prepare-output.json", "runtime-control/contexts/daily-r7.json"} {
		if info, err := os.Lstat(filepath.Join(directory, filepath.FromSlash(name))); err != nil || info.Mode().Perm() != 0o440 {
			t.Fatalf("%s: %v %v", name, info, err)
		}
	}
	for _, name := range []string{".", "runtime-control", "runtime-control/contexts"} {
		if info, err := os.Lstat(filepath.Join(directory, filepath.FromSlash(name))); err != nil || info.Mode().Perm() != 0o550 {
			t.Fatalf("%s: %v %v", name, info, err)
		}
	}
	owned := map[string]bool{}
	for _, record := range f.chowns {
		if record.uid == 0 && record.gid == runtimeImageUID {
			owned[record.path] = true
		}
	}
	for _, name := range []string{"prepared.json", "prepare-output.json", "runtime-control", "runtime-control/contexts/daily-r7.json", "."} {
		if !owned[filepath.Clean(filepath.Join(directory, filepath.FromSlash(name)))] {
			t.Fatalf("%s not handed to root:runtime: %v", name, f.chowns)
		}
	}
	if raw, err := os.ReadFile(filepath.Join(directory, "prepare-output.json")); err != nil || string(raw) != string(recoveryCanonical(recoveryObject{"status": "portfolio_candidate_prepared"})) {
		t.Fatalf("tool output %q %v", raw, err)
	}
	// A second request for the same candidate reuses the frozen directory and
	// only seeds the market inputs again.
	value, err = d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r7", "image_digest": f.image}))
	if err != nil || value["status"] != "portfolio_candidate_prepared" || fake.runs != 1 || f.count(seed) != 2 {
		t.Fatalf("reuse: value=%s err=%v runs=%d seeds=%d", recoveryCanonical(value), err, fake.runs, f.count(seed))
	}
	// The host's own record sits beside the candidate, in the root-owned parent
	// the prepare container never mounts, root-owned and read-only.
	markerPath := d.dailyVerifiedPath("daily-r7")
	verified, err := os.ReadFile(markerPath)
	if err != nil {
		t.Fatal(err)
	}
	if info, _ := os.Lstat(markerPath); info.Mode().Perm() != 0o440 {
		t.Fatalf("marker mode %v", info.Mode())
	}
	if marker, _ := recoveryJSON(verified); marker["release_id"] != "daily-r7" || marker["image"] != f.image || !recoverySHA.MatchString(recoveryString(marker, "protected_paper_state_sha256")) {
		t.Fatalf("host marker: %s", verified)
	}
	if strings.Contains(f.find("docker run --rm --pull never --name aiql-daily-prepare-"), markerPath) {
		t.Fatal("the prepare container can reach the host's record")
	}
	// A marker the prepare container planted inside its own directory is not
	// the host's record, and a prepared candidate without the host's record is
	// an interrupted or failed run: it is replaced and the Tool runs again.
	unfreeze(directory)
	if err := os.Remove(markerPath); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "host-verified.json"), verified, 0o440); err != nil {
		t.Fatal(err)
	}
	value, err = d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r7", "image_digest": f.image}))
	if err != nil || value["status"] != "portfolio_candidate_prepared" || fake.runs != 2 || !d.dailyVerified("daily-r7", f.image) {
		t.Fatalf("unverified candidate: value=%s err=%v runs=%d", recoveryCanonical(value), err, fake.runs)
	}
	// A host record for another image refuses the request instead of reusing.
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r7", "image_digest": f.other})); err == nil || PublicError(err, nil).Code != "paper_candidate_image_mismatch" {
		t.Fatalf("other image: %v", err)
	}
	f.assertNoPrivateOutput()
}

func TestPrepareDailyBindsTheRequestedReplayAndReusesOnlyTheSameRehearsal(t *testing.T) {
	f, d, fake := dailyHost(t)
	proposal := recoveryObject{"strategy_id": "A", "action": "select", "note": "<keep & verify>"}
	canonical := []byte("{\"action\":\"select\",\"note\":\"<keep & verify>\",\"strategy_id\":\"A\"}\n")
	fake.rehearsal = recoveryObject{"status": "passed", "proposal_sha256": recoveryHash(canonical), "orders_submitted": 0, "canonical_decision_changed": false}
	request := recoveryObject{"release_id": "daily-r9", "image_digest": f.image, "replay_proposal": proposal}
	value, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request))
	if err != nil || recoveryMap(value["selection_rehearsal"])["status"] != "passed" {
		t.Fatalf("value=%s err=%v", recoveryCanonical(value), err)
	}
	directory := filepath.Join(f.cfg.Root, "daily-candidates", "daily-r9")
	if !strings.HasSuffix(fake.run, " --output /run/aiql-daily-candidate/prepared.json --replay-proposal /run/aiql-daily-candidate/replay-proposal.json") {
		t.Fatalf("run: %s", fake.run)
	}
	if raw, err := os.ReadFile(filepath.Join(directory, "replay-proposal.json")); err != nil || string(raw) != string(canonical) {
		t.Fatalf("replay file %q %v", raw, err)
	}
	if info, err := os.Lstat(filepath.Join(directory, "replay-proposal.json")); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("replay mode %v %v", info, err)
	}
	// The same request is served from the frozen candidate; another proposal
	// or another image is not.
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request)); err != nil || fake.runs != 1 {
		t.Fatalf("reuse: err=%v runs=%d", err, fake.runs)
	}
	request["replay_proposal"] = recoveryObject{"strategy_id": "B", "action": "select"}
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request)); err == nil || PublicError(err, nil).Code != "paper_candidate_rehearsal_mismatch" || fake.runs != 1 {
		t.Fatalf("other proposal: %v", err)
	}
	request["replay_proposal"], request["image_digest"] = proposal, f.other
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request)); err == nil || PublicError(err, nil).Code != "paper_candidate_image_mismatch" || fake.runs != 1 {
		t.Fatalf("other image: %v", err)
	}
	f.assertNoPrivateOutput()
}

func TestPrepareDailyDerivesFromTheActiveContextOrOneExactPriorCandidate(t *testing.T) {
	f, d, fake := dailyHost(t)
	active := filepath.Join(f.paper(), "runtime", deploymentContexts[0])
	if err := os.Remove(active); err != nil {
		t.Fatal(err)
	}
	prior := filepath.Join(f.cfg.Root, "daily-candidates", "prior")
	if err := os.MkdirAll(prior, 0o750); err != nil {
		t.Fatal(err)
	}
	writeDailyCandidate(t, prior, "prior", f.image, nil)
	metadataPath := filepath.Join(prior, "prepared.json")
	original, err := os.ReadFile(metadataPath)
	if err != nil {
		t.Fatal(err)
	}
	contextPath := filepath.Join(prior, "runtime-control", "contexts", "prior.json")
	contextRaw, err := os.ReadFile(contextPath)
	if err != nil {
		t.Fatal(err)
	}
	request := recoveryObject{"release_id": "daily-r8", "image_digest": f.image, "source_release_id": "prior"}
	refuse := func(label, code string) {
		t.Helper()
		if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request)); err == nil || PublicError(err, nil).Code != code || fake.runs != 0 {
			t.Fatalf("%s: err=%v runs=%d", label, err, fake.runs)
		}
	}
	// Without an active Context and without a source, nothing derives.
	delete(request, "source_release_id")
	refuse("no source", "paper_candidate_source_invalid")
	request["source_release_id"] = "daily-r8"
	refuse("self reference", "paper_candidate_source_invalid")
	request["source_release_id"] = "prior"
	// The prior candidate's artifact list must carry the Context's exact bytes.
	metadata, _ := recoveryJSON(original)
	artifacts := metadata["artifacts"].([]any)
	first := recoveryMap(artifacts[0])
	first["sha256"] = strings.Repeat("0", 64)
	if err := os.WriteFile(metadataPath, recoveryCanonical(metadata), 0o640); err != nil {
		t.Fatal(err)
	}
	refuse("artifact drift", "paper_candidate_source_invalid")
	if err := os.WriteFile(metadataPath, original, 0o640); err != nil {
		t.Fatal(err)
	}
	// A Context that names another release is not the prior candidate's Context.
	mismatched, _ := recoveryJSON(contextRaw)
	mismatched["operational_release_id"] = "other"
	raw := recoveryCanonical(mismatched)
	if err := os.WriteFile(contextPath, raw, 0o640); err != nil {
		t.Fatal(err)
	}
	metadata, _ = recoveryJSON(original)
	recoveryMap(metadata["context_reference"])["sha256"] = recoveryHash(raw)
	recoveryMap(metadata["artifacts"].([]any)[0])["sha256"] = recoveryHash(raw)
	if err := os.WriteFile(metadataPath, recoveryCanonical(metadata), 0o640); err != nil {
		t.Fatal(err)
	}
	refuse("identity mismatch", "paper_candidate_source_invalid")
	if err := os.WriteFile(contextPath, contextRaw, 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(metadataPath, original, 0o640); err != nil {
		t.Fatal(err)
	}
	// An active Context that is not a regular file cannot even be fingerprinted
	// as protected state; the preparation stops before any container.
	if err := os.Mkdir(active, 0o755); err != nil {
		t.Fatal(err)
	}
	refuse("active context directory", "paper_protected_state_unknown")
	if err := os.Remove(active); err != nil {
		t.Fatal(err)
	}
	// The exact prior Context is mounted read-only as the original.
	value, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(request))
	if err != nil || value["status"] != "portfolio_candidate_prepared" || !strings.Contains(fake.run, " --mount type=bind,source="+contextPath+",target=/run/aiql-original-context.json,readonly ") {
		t.Fatalf("value=%s err=%v run=%s", recoveryCanonical(value), err, fake.run)
	}
}

func TestPrepareDailyFailsClosedOnBadRequestsToolFailuresAndMovedProtectedState(t *testing.T) {
	f, d, fake := dailyHost(t)
	for _, encoded := range []string{"", strings.Repeat("a", dailyPrepareBound+1), "not*base64", dailyEncoded(recoveryObject{"release_id": ".", "image_digest": f.image}), dailyEncoded(recoveryObject{"release_id": "..", "image_digest": f.image}), dailyEncoded(recoveryObject{"release_id": "daily-r1", "image_digest": "registry/image:tag"}), dailyEncoded(recoveryObject{"release_id": "daily/r1", "image_digest": f.image})} {
		if _, err := d.prepareDailyCandidate(context.Background(), encoded); err == nil || PublicError(err, nil).Code != "paper_prepare_request_invalid" || fake.runs != 0 {
			t.Fatalf("%q accepted: %v", encoded[:min(len(encoded), 40)], err)
		}
	}
	// An image this host has not built, or one that is not the Runtime, never runs.
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r1", "image_digest": "sha256:" + strings.Repeat("9", 64)})); err == nil || PublicError(err, nil).Code != "paper_image_missing" || fake.runs != 0 {
		t.Fatalf("missing image: %v", err)
	}
	f.images[f.other] = "dashboard"
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r1", "image_digest": f.other})); err == nil || PublicError(err, nil).Code != "paper_image_component_mismatch" || fake.runs != 0 {
		t.Fatalf("dashboard image: %v", err)
	}
	// The Tool's failure keeps its bounded code in the event stream and its
	// output with the unfinished candidate; the next attempt replaces it.
	fake.fail = true
	request := dailyEncoded(recoveryObject{"release_id": "daily-r1", "image_digest": f.image})
	if _, err := d.prepareDailyCandidate(context.Background(), request); err == nil || PublicError(err, nil).Code != "paper_candidate_failed" || fake.runs != 1 {
		t.Fatalf("tool failure: %v runs=%d", err, fake.runs)
	}
	directory := filepath.Join(f.cfg.Root, "daily-candidates", "daily-r1")
	if recoveryExists(filepath.Join(directory, "prepared.json")) || !recoveryExists(filepath.Join(directory, "prepare-output.json")) {
		t.Fatal("unfinished candidate state", directory)
	}
	coded := false
	for _, event := range fake.events {
		raw := string(recoveryCanonical(event))
		if strings.Contains(raw, "PRIVATE") {
			t.Fatalf("event leaked the tool text: %s", raw)
		}
		if event.Stage == "candidate.prepare" && event.ErrorCode == "daily_native_rehearsal_failed" {
			coded = true
		}
	}
	if !coded {
		t.Fatalf("tool error code not recorded: %+v", fake.events)
	}
	fake.fail = false
	if value, err := d.prepareDailyCandidate(context.Background(), request); err != nil || value["status"] != "portfolio_candidate_prepared" || fake.runs != 2 {
		t.Fatalf("retry: value=%s err=%v runs=%d", recoveryCanonical(value), err, fake.runs)
	}
	// A link the container planted, or protected state that moved while it
	// ran, discards the unproven candidate.
	fake.plant = func(directory string) {
		if err := os.Symlink("/etc/hostname", filepath.Join(directory, "runtime-control", "planted")); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r2", "image_digest": f.image})); err == nil || PublicError(err, nil).Code != "paper_candidate_directory_invalid" || recoveryExists(filepath.Join(f.cfg.Root, "daily-candidates", "daily-r2")) {
		t.Fatalf("planted link: %v", err)
	}
	fake.plant = nil
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker run ") && strings.Contains(text, "aiql-daily-prepare-") {
			f.timersActive = true
		}
	}
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r3", "image_digest": f.image})); err == nil || PublicError(err, nil).Code != "paper_candidate_protected_state_changed" || recoveryExists(filepath.Join(f.cfg.Root, "daily-candidates", "daily-r3")) {
		t.Fatalf("moved state: %v", err)
	}
	f.commandHook, f.timersActive = nil, false
	// A seeding refusal keeps the prepared candidate, already frozen, for the
	// same request's retry.
	f.seedFails = true
	prepared := filepath.Join(f.cfg.Root, "daily-candidates", "daily-r4", "prepared.json")
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r4", "image_digest": f.image})); err == nil || PublicError(err, nil).Code != "paper_candidate_seed_failed" || !recoveryExists(prepared) {
		t.Fatalf("seed failure: %v", err)
	}
	if info, err := os.Lstat(prepared); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("candidate left writable after the seed failure: %v %v", info, err)
	}
	f.seedFails = false
	runs := fake.runs
	if value, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r4", "image_digest": f.image})); err != nil || value["status"] != "portfolio_candidate_prepared" || fake.runs != runs {
		t.Fatalf("seed retry: value=%s err=%v", recoveryCanonical(value), err)
	}
	// A helper container that cannot be proven gone stops the attempt before
	// the directory exists; nothing runs.
	f.psNames = "aiql-daily-prepare-daily-r5"
	if _, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r5", "image_digest": f.image})); err == nil || PublicError(err, nil).Code != "paper_candidate_container_unknown" || fake.runs != runs || recoveryExists(filepath.Join(f.cfg.Root, "daily-candidates", "daily-r5")) {
		t.Fatalf("lingering helper: %v", err)
	}
	f.psNames = ""
	// A new build whose Tool did not rehearse the requested proposal is refused
	// and kept frozen; the same request stays refused on reuse.
	fake.rehearsal = recoveryObject{"status": "passed", "proposal_sha256": strings.Repeat("0", 64)}
	replay := dailyEncoded(recoveryObject{"release_id": "daily-r6", "image_digest": f.image, "replay_proposal": recoveryObject{"strategy_id": "A"}})
	for attempt := 0; attempt < 2; attempt++ {
		if _, err := d.prepareDailyCandidate(context.Background(), replay); err == nil || PublicError(err, nil).Code != "paper_candidate_rehearsal_mismatch" || fake.runs != runs+1 {
			t.Fatalf("rehearsal mismatch (attempt %d): %v runs=%d", attempt, err, fake.runs)
		}
	}
	if info, err := os.Lstat(filepath.Join(f.cfg.Root, "daily-candidates", "daily-r6", "prepared.json")); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("mismatched candidate not frozen: %v %v", info, err)
	}
	fake.rehearsal = nil
	f.assertNoPrivateOutput()
}

func TestPrepareDailyRefusesBeforeTheContainerWithoutACanonicalDatabase(t *testing.T) {
	f, d, fake := dailyHost(t)
	if err := os.Remove(filepath.Join(f.paper(), "runtime", "runtime.sqlite3")); err != nil {
		t.Fatal(err)
	}
	_, err := d.prepareDailyCandidate(context.Background(), dailyEncoded(recoveryObject{"release_id": "daily-r7", "image_digest": f.image}))
	if err == nil || !strings.Contains(err.Error(), "paper_candidate_source_unavailable") || fake.runs != 0 || snapshotsLeft(t, f.cfg.Root) != 0 {
		t.Fatalf("err=%v runs=%d", err, fake.runs)
	}
}
