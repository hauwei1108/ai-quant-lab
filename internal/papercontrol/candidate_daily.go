package papercontrol

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/base64"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	_ "modernc.org/sqlite"
)

// dailyVerifiedSuffix names the host's own record that a prepared daily
// candidate passed its checks: <daily-candidates>/<release> + suffix, beside the
// candidate directory, in the root-owned parent the prepare container never
// mounts, so the container cannot create it. A candidate without it is never
// reused.
const dailyVerifiedSuffix = ".host-verified.json"

// dailySourceSuffix names the host's snapshot of the canonical SQLite that the
// prepare container reads: <daily-candidates>/<release> + suffix, beside the
// candidate directory and removed after the run.
const dailySourceSuffix = ".source"

func (d *Deployment) dailyVerifiedPath(release string) string {
	return filepath.Join(d.dailyCandidates, release+dailyVerifiedSuffix)
}

// dailyVerified reports whether the host's record for the release exists, is a
// regular file and names this release and image.
func (d *Deployment) dailyVerified(release, image string) bool {
	raw, err := deploymentRead(d.dailyVerifiedPath(release), 4096)
	if err != nil {
		return false
	}
	marker, err := recoveryJSON(raw)
	return err == nil && marker["release_id"] == release && marker["image"] == image
}

// The daily release candidate is materialized here, the Go owner of the bash
// host's prepare_daily_candidate. An isolated container of the exact candidate
// image runs the Repository's own preparation (ops paper-daily-prepare) with the
// canonical Runtime's consistent snapshot mounted read-only; the Host proves the inputs, freezes the
// outputs read-only for the Runtime user and shows that nothing protected
// changed meanwhile. It cannot install a Context, mutate timers, admit a
// release or grant trading authority; the migration verifies the frozen
// candidate again before it uses it.

const (
	candidateSeeder     = "/usr/local/bin/paper_candidate.py"
	dailyPrepareBound   = 16384
	dailyPrepareTimeout = 15 * time.Minute
	dailyCandidateMount = "/run/aiql-daily-candidate"
	dailyCanonicalMount = "/run/aiql-canonical"
	dailyOriginalMount  = "/run/aiql-original-context.json"
)

// protectedTimers are the trading timers a candidate preparation must leave
// exactly as they were.
var protectedTimers = []string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-agent-paper-session", "aiql-agent-paper-eod", "aiql-portfolio-paper-tick", "aiql-qualified-paper-trial-decision-premarket", "aiql-qualified-paper-trial-decision-intraday", "aiql-qualified-paper-trial-session", "aiql-qualified-paper-trial-eod"}

var toolErrorCodePattern = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

type dailyRequest struct {
	value   recoveryObject
	release string
	image   string
	replay  []byte // the canonical replay proposal; nil when the request has none
}

func decodeDailyRequest(encoded string) (dailyRequest, error) {
	if len(encoded) < 1 || len(encoded) > dailyPrepareBound || !recoveryEncoded.MatchString(encoded) {
		return dailyRequest{}, fail("paper_prepare_request_invalid")
	}
	raw, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		return dailyRequest{}, fail("paper_prepare_request_invalid")
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return dailyRequest{}, fail("paper_prepare_request_invalid")
	}
	request := dailyRequest{value: value, release: recoveryString(value, "release_id"), image: recoveryString(value, "image_digest")}
	if !repairIdent.MatchString(request.release) || !recoveryImage.MatchString(request.image) {
		return dailyRequest{}, fail("paper_prepare_request_invalid")
	}
	if proposal, exists := value["replay_proposal"]; exists && proposal != nil {
		if request.replay, err = canonicalJSON(proposal); err != nil {
			return dailyRequest{}, fail("paper_prepare_request_invalid")
		}
	}
	return request, nil
}

// canonicalJSON is the compact, key-sorted form the Repository's Tools hash
// (json.dumps with sorted keys and no spaces), with the final newline.
func canonicalJSON(value any) ([]byte, error) {
	var buffer bytes.Buffer
	encoder := json.NewEncoder(&buffer)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return nil, err
	}
	return buffer.Bytes(), nil
}

// prepareDailyCandidate materializes the candidate the encoded request names
// (see the file comment). A prepared candidate is reused only for the same
// image and the same requested rehearsal; an unfinished directory is replaced.
func (d *Deployment) prepareDailyCandidate(ctx context.Context, encoded string) (DeploymentResult, error) {
	request, err := decodeDailyRequest(encoded)
	if err != nil {
		return nil, err
	}
	unlock, err := d.cfg.Locks.Lock(ctx, filepath.Join(d.cfg.StateDir, "candidate-control.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if err := requireLocalImage(ctx, d.cfg, request.image, "runtime"); err != nil {
		return nil, err
	}
	directory := filepath.Join(d.dailyCandidates, request.release)
	// The helper container is named by its release, so one a lost earlier
	// attempt left behind is removed and proven gone before the directory it
	// may still be writing is reused or replaced.
	name := "aiql-daily-prepare-" + request.release
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	before, err := d.protectedState(ctx)
	if err != nil {
		return nil, err
	}
	// Only a candidate the host itself verified (exit code, image, links and
	// the protected state) is reused; a prepared.json without the host's
	// marker is an interrupted or failed run and is replaced.
	if d.dailyVerified(request.release, request.image) {
		return d.reusePreparedCandidate(ctx, request)
	}
	if recoveryExists(d.dailyVerifiedPath(request.release)) {
		// A record for another image: the prepared candidate is not this one.
		return nil, fail("paper_candidate_image_mismatch")
	}
	if info, err := os.Lstat(directory); err == nil {
		// An unfinished directory holds nothing the Host trusts; it is replaced
		// only when it is an ordinary tree without links.
		if !info.IsDir() || !symlinkFree(directory) {
			return nil, fail("paper_candidate_directory_invalid")
		}
		if err := os.RemoveAll(directory); err != nil || recoveryExists(directory) {
			return nil, fail("paper_candidate_directory_invalid")
		}
	}
	original, err := d.dailyOriginalContext(request)
	if err != nil {
		return nil, err
	}
	if err := ownedDirectory(d.cfg.Root, d.dailyCandidates, 0o755, 0, 0); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	for _, path := range []string{directory, filepath.Join(directory, "runtime-control")} {
		if err := ownedDirectory(d.dailyCandidates, path, 0o750, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	source := filepath.Join(d.dailyCandidates, request.release+dailySourceSuffix)
	defer os.RemoveAll(source)
	if err := d.snapshotCanonical(ctx, source); err != nil {
		return nil, err
	}
	run := []string{"run", "--rm", "--pull", "never", "--name", name, "--network", "none", "--read-only", "--user", "10001:10001",
		"--cap-drop", "ALL", "--security-opt", "no-new-privileges:true", "--memory", "512m", "--pids-limit", "128",
		"--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--env", "AIQL_IMAGE_DIGEST=" + request.image, "--env", "AIQL_DAILY_REHEARSAL_ISOLATED=1",
		"--tmpfs", containerWorkspace + "/signals:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=64m",
		"--tmpfs", containerWorkspace + "/automation/agent-paper-inbox:rw,nosuid,nodev,uid=10001,gid=10001,mode=0700,size=32m",
		"--mount", "type=bind,source=" + filepath.Join(d.paper, "workspace", "data", "market") + ",target=" + containerWorkspace + "/data/market,readonly",
		"--mount", "type=bind,source=" + source + ",target=" + dailyCanonicalMount + ",readonly",
		"--mount", "type=bind,source=" + original + ",target=" + dailyOriginalMount + ",readonly",
		"--mount", "type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=" + containerWorkspace + "/automation/runtime-control",
		"--mount", "type=bind,source=" + directory + ",target=" + dailyCandidateMount,
		request.image, "/opt/venv/bin/python", "-B", containerRepository + "/tools/ops/bin/ops.py", "paper-daily-prepare",
		"--release-id", request.release, "--image-digest", request.image, "--original-context", dailyOriginalMount,
		"--source-db", dailyCanonicalMount + "/runtime.sqlite3", "--output", dailyCandidateMount + "/prepared.json"}
	if request.replay != nil {
		if err := writeOwned(filepath.Join(directory, "replay-proposal.json"), request.replay, 0o440, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
		run = append(run, "--replay-proposal", dailyCandidateMount+"/replay-proposal.json")
	}
	result, runErr := d.cfg.Runner.Run(ctx, Command{Name: "docker", Args: run, Timeout: dailyPrepareTimeout, ExtraFiles: []*os.File{}})
	// Whatever the outcome, the container is removed and proven gone before
	// anything below reads or freezes what it wrote. It has no Broker, no
	// network and no Paper mount it can write.
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	if runErr != nil {
		return nil, fail("paper_prepare_failed")
	}
	// The Tool's own output stays with the candidate as its evidence.
	if err := writeOwned(filepath.Join(directory, "prepare-output.json"), result.Stdout, 0o440, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	if result.ExitCode != 0 {
		// The Tool's bounded error code is the diagnostic; its text never is.
		d.recovery.emit("candidate.prepare", toolErrorCode(result.Stdout), result.ExitCode, nil)
		return nil, fail("paper_candidate_failed")
	}
	metadata, err := d.dailyMetadata(request.release)
	if err != nil {
		return nil, err
	}
	if !symlinkFree(directory) {
		_ = os.RemoveAll(directory)
		return nil, fail("paper_candidate_directory_invalid")
	}
	if after, err := d.protectedState(ctx); err != nil || after != before {
		// Something protected moved while the candidate was prepared; the
		// candidate is unproven and is not kept for a later reuse.
		_ = os.RemoveAll(directory)
		return nil, fail("paper_candidate_protected_state_changed")
	}
	// The host's own verification is recorded with the candidate; only a
	// candidate carrying it is reused later.
	verified := recoveryCanonical(recoveryObject{"daily_candidate_verified_schema_version": 1, "release_id": request.release, "image": request.image, "protected_paper_state_sha256": before, "verified_at": time.Now().UTC().Format(time.RFC3339)})
	if err := writeOwned(d.dailyVerifiedPath(request.release), verified, 0o440, 0, 0); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	// The candidate is frozen before the auxiliary seed runs, so a seeding
	// refusal never leaves a finished candidate writable for the retry.
	if err := freezeCandidate(directory); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	if !dailyRehearsalMatches(metadata, request) {
		return nil, fail("paper_candidate_rehearsal_mismatch")
	}
	seed, err := d.seedCandidateMarket(ctx, request.release)
	if err != nil {
		return nil, err
	}
	return dailySummary(metadata, seed), nil
}

// snapshotCanonical copies the canonical SQLite into source as one consistent
// rollback-journal file. A WAL database whose writer closed cleanly has no
// -shm, and SQLite cannot open it from a read-only mount; the snapshot needs
// neither. The canonical file is opened read-only and never changes.
func (d *Deployment) snapshotCanonical(ctx context.Context, source string) error {
	if err := os.RemoveAll(source); err != nil || recoveryExists(source) {
		return fail("paper_candidate_storage_unavailable")
	}
	if err := ownedDirectory(d.dailyCandidates, source, 0o750, 0, runtimeImageUID); err != nil {
		return fail("paper_candidate_storage_unavailable")
	}
	canonical := filepath.Join(d.runtime, "runtime.sqlite3")
	if info, err := os.Lstat(canonical); err != nil || !info.Mode().IsRegular() {
		return fail("paper_candidate_source_unavailable")
	}
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(canonical), RawQuery: "mode=ro&_pragma=busy_timeout(5000)", OmitHost: true}
	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		return fail("paper_candidate_source_unavailable")
	}
	defer db.Close()
	target := filepath.Join(source, "runtime.sqlite3")
	if _, err := db.ExecContext(ctx, "VACUUM INTO ?", target); err != nil {
		return fail("paper_candidate_source_unavailable")
	}
	if err := db.Close(); err != nil {
		return fail("paper_candidate_source_unavailable")
	}
	if err := publishOwned(target, 0o440, 0, runtimeImageUID); err != nil {
		return fail("paper_candidate_storage_unavailable")
	}
	return nil
}

// removeHelperContainer removes a helper container and proves it is gone. One
// that cannot be proven gone may still be writing, so the caller stops before
// it touches the directory.
func (d *Deployment) removeHelperContainer(ctx context.Context, name string) error {
	cleanupCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), time.Minute)
	defer cancel()
	_, _ = hostRun(cleanupCtx, d.cfg, "paper_candidate_container_unknown", 30*time.Second, "docker", "rm", "-f", name)
	found, err := hostRun(cleanupCtx, d.cfg, "paper_candidate_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "name=^/"+regexp.QuoteMeta(name)+"$", "--format", "{{.Names}}")
	if err != nil || len(found) != 0 {
		return fail("paper_candidate_container_unknown")
	}
	return nil
}

// reusePreparedCandidate re-verifies a prepared candidate for the same image
// and the same requested rehearsal, freezes it again (a freeze the host lost
// power during is completed here) and seeds its market inputs again.
func (d *Deployment) reusePreparedCandidate(ctx context.Context, request dailyRequest) (DeploymentResult, error) {
	directory := filepath.Join(d.dailyCandidates, request.release)
	if !symlinkFree(directory) {
		return nil, fail("paper_candidate_directory_invalid")
	}
	metadata, err := d.dailyMetadata(request.release)
	if err != nil {
		return nil, err
	}
	if recoveryString(metadata, "image_digest") != request.image {
		return nil, fail("paper_candidate_image_mismatch")
	}
	if !dailyRehearsalMatches(metadata, request) {
		return nil, fail("paper_candidate_rehearsal_mismatch")
	}
	if err := freezeCandidate(directory); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	seed, err := d.seedCandidateMarket(ctx, request.release)
	if err != nil {
		return nil, err
	}
	return dailySummary(metadata, seed), nil
}

// dailyRehearsalMatches proves the prepared candidate contains the rehearsal
// of exactly the proposal this request asks to replay.
func dailyRehearsalMatches(metadata recoveryObject, request dailyRequest) bool {
	if request.replay == nil {
		return true
	}
	rehearsal := recoveryMap(metadata["selection_rehearsal"])
	return rehearsal["status"] == "passed" && rehearsal["proposal_sha256"] == recoveryHash(request.replay)
}

func dailySummary(metadata, seed recoveryObject) DeploymentResult {
	contexts, _ := recoveryMap(metadata["portfolio_program"])["strategy_contexts"].([]any)
	return DeploymentResult{"status": "portfolio_candidate_prepared", "release_id": metadata["release_id"], "image_digest": metadata["image_digest"], "starts_on": metadata["starts_on"], "strategy_count": len(contexts), "selection_rehearsal": metadata["selection_rehearsal"], "market_seed": seed, "paper_changed": false, "live_effect": "none"}
}

// seedCandidateMarket copies the auxiliary market caches the prepared roster
// needs from Development into Paper through the bundle's data-only seeder; it
// refuses to run while another Runtime operation holds the writer locks.
func (d *Deployment) seedCandidateMarket(ctx context.Context, release string) (recoveryObject, error) {
	result, err := d.cfg.Runner.Run(ctx, Command{Name: "python3", Args: []string{"-B", candidateSeeder, "--seed-market", release}, Timeout: 10 * time.Minute, ExtraFiles: []*os.File{}})
	if err != nil || result.ExitCode != 0 {
		return nil, fail("paper_candidate_seed_failed")
	}
	value, err := receiptObject(result.Stdout)
	if err != nil || value["live_effect"] != "none" || !deploymentZero(value["orders_submitted"]) {
		return nil, fail("paper_candidate_seed_invalid")
	}
	return value, nil
}

// toolErrorCode is the bounded error code of a failed Tool run, never its text.
func toolErrorCode(stdout []byte) string {
	value, err := receiptObject(stdout)
	if err != nil {
		return "tool_output_invalid"
	}
	code := recoveryString(recoveryMap(value["error"]), "code")
	if !toolErrorCodePattern.MatchString(code) {
		return "tool_error_unclassified"
	}
	return code
}

// dailyOriginalContext is the approved Context the candidate derives from: the
// active daily Context when Paper has one, otherwise the exact SHA-bound
// Context of the prior candidate the request names.
func (d *Deployment) dailyOriginalContext(request dailyRequest) (string, error) {
	active := filepath.Join(d.runtime, deploymentContexts[0])
	if info, err := os.Lstat(active); err == nil {
		if !info.Mode().IsRegular() {
			return "", fail("paper_candidate_context_invalid")
		}
		return active, nil
	}
	source := recoveryString(request.value, "source_release_id")
	if !repairIdent.MatchString(source) || source == request.release {
		return "", fail("paper_candidate_source_invalid")
	}
	directory := filepath.Join(d.dailyCandidates, source)
	if info, err := os.Lstat(directory); err != nil || !info.IsDir() || !symlinkFree(directory) {
		return "", fail("paper_candidate_source_invalid")
	}
	raw, err := deploymentRead(filepath.Join(directory, "prepared.json"), 4*1024*1024)
	if err != nil {
		return "", fail("paper_candidate_source_invalid")
	}
	metadata, err := recoveryJSON(raw)
	schema, ok := recoveryInt(metadata["portfolio_candidate_schema_version"])
	if err != nil || !ok || schema != 2 || metadata["release_id"] != source {
		return "", fail("paper_candidate_source_invalid")
	}
	reference := recoveryMap(metadata["context_reference"])
	relative, sha := recoveryString(reference, "path"), recoveryString(reference, "sha256")
	if relative != "workspace/automation/runtime-control/contexts/"+source+".json" || !recoverySHA.MatchString(sha) {
		return "", fail("paper_candidate_source_invalid")
	}
	matches := 0
	artifacts, _ := metadata["artifacts"].([]any)
	for _, item := range artifacts {
		artifact := recoveryMap(item)
		if recoveryString(artifact, "path") != relative {
			continue
		}
		if recoveryString(artifact, "sha256") != sha {
			return "", fail("paper_candidate_source_invalid")
		}
		matches++
	}
	if matches != 1 {
		return "", fail("paper_candidate_source_invalid")
	}
	path := filepath.Join(directory, "runtime-control", "contexts", source+".json")
	content, err := deploymentRead(path, 1024*1024)
	if err != nil || recoveryHash(content) != sha {
		return "", fail("paper_candidate_source_invalid")
	}
	value, err := recoveryJSON(content)
	if err != nil {
		return "", fail("paper_candidate_source_invalid")
	}
	version, versionOK := recoveryInt(value["daily_context_schema_version"])
	contracts, contractsOK := recoveryInt(value["maximum_total_contracts"])
	loss, lossOK := recoveryInt(value["maximum_planned_loss_twd"])
	image := recoveryString(metadata, "image_digest")
	if !versionOK || version != 1 || value["context_id"] != "paper-daily-selection" || value["task_id"] != "paper-daily-selection" || value["mode"] != "paper" || value["status"] != "active" || value["product"] != "TMF" || !contractsOK || contracts != 1 || !lossOK || loss != 4000 || value["operational_release_id"] != source || !recoveryImage.MatchString(image) || recoveryString(value, "exact_image_digest") != image || value["simulation"] != true || value["live_effect"] != "none" {
		return "", fail("paper_candidate_source_invalid")
	}
	return path, nil
}

// protectedState fingerprints everything a candidate preparation must leave
// alone: the Paper pointer, the Paper and Live containers, the Host Broker
// process, the installed Contexts and configuration, and the trading timers.
func (d *Deployment) protectedState(ctx context.Context) (string, error) {
	pointer, err := deploymentPointer(d.cfg, "paper")
	if err != nil {
		return "", err
	}
	state := []any{pointer}
	for _, name := range []string{d.cfg.Paper, "aiql-live"} {
		found, err := hostRun(ctx, d.cfg, "paper_protected_state_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "name=^/"+name+"$", "--format", "{{.Names}}")
		if err != nil {
			return "", err
		}
		if len(found) == 0 {
			state = append(state, "container-absent:"+name)
			continue
		}
		if string(found) != name {
			return "", fail("paper_protected_state_unknown")
		}
		row, err := hostRun(ctx, d.cfg, "paper_protected_state_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Id}} {{.Image}} {{.State.Status}} {{.State.StartedAt}}", name)
		if err != nil {
			return "", err
		}
		state = append(state, string(row))
	}
	broker, err := hostRun(ctx, d.cfg, "paper_protected_state_unknown", 10*time.Second, "systemctl", "show", hostBrokerUnit, "--property=MainPID", "--property=ActiveEnterTimestampMonotonic")
	if err != nil {
		return "", err
	}
	state = append(state, string(broker))
	for _, path := range []string{filepath.Join(d.runtime, deploymentContexts[0]), filepath.Join(d.runtime, deploymentContexts[1]), d.pointer} {
		info, err := os.Lstat(path)
		switch {
		case errors.Is(err, os.ErrNotExist):
			state = append(state, "absent:"+path)
		case err != nil || !info.Mode().IsRegular():
			return "", fail("paper_protected_state_unknown")
		default:
			raw, err := readBounded(path, 1024*1024)
			if err != nil {
				return "", fail("paper_protected_state_unknown")
			}
			state = append(state, recoveryHash(raw))
		}
	}
	for _, unit := range protectedTimers {
		result, err := d.cfg.Runner.Run(ctx, Command{Name: "systemctl", Args: []string{"show", unit + ".timer", "--property=LoadState", "--property=UnitFileState", "--property=ActiveState"}, Timeout: 10 * time.Second, ExtraFiles: []*os.File{}})
		if err != nil || result.ExitCode != 0 && result.ExitCode != 4 {
			return "", fail("paper_protected_state_unknown")
		}
		state = append(state, unit+":"+strings.TrimSpace(string(result.Stdout)))
	}
	raw, err := canonicalJSON(state)
	if err != nil {
		return "", fail("paper_protected_state_unknown")
	}
	return recoveryHash(raw), nil
}

// symlinkFree reports whether a tree the Runtime user wrote holds no link.
func symlinkFree(root string) bool {
	clean := true
	_ = filepath.WalkDir(root, func(path string, entry os.DirEntry, err error) error {
		if err != nil || entry.Type()&os.ModeSymlink != 0 {
			clean = false
			return filepath.SkipAll
		}
		return nil
	})
	return clean
}

// freezeCandidate hands the finished candidate to its readers: every file
// 0440 and every directory 0550, owned by root with the Runtime group.
func freezeCandidate(directory string) error {
	var directories []string
	err := filepath.WalkDir(directory, func(path string, entry os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		switch {
		case entry.IsDir():
			directories = append(directories, path)
			return nil
		case entry.Type().IsRegular():
			return publishOwned(path, 0o440, 0, runtimeImageUID)
		}
		return errors.New("candidate holds a non-regular file")
	})
	if err != nil {
		return err
	}
	for i := len(directories) - 1; i >= 0; i-- {
		if err := freezeDirectory(directories[i]); err != nil {
			return err
		}
	}
	return nil
}

// freezeDirectory applies the directory's owner and mode through a no-follow
// descriptor that must be a directory, never through a path a link could redirect.
func freezeDirectory(path string) error {
	file, err := openNoFollow(path)
	if err != nil {
		return err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.IsDir() {
		return errors.New("candidate directory is not a directory")
	}
	if err := hostFchown(file, 0, runtimeImageUID); err != nil {
		return err
	}
	return file.Chmod(0o550)
}
