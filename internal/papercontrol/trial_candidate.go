package papercontrol

import (
	"bufio"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
)

// The Trial candidate is verified and finalized here, the Go owner of the bash
// host's verify_trial_candidate and finalize_trial_candidate. The AWS path
// fetched the request from S3 and proved the run with the SSM invocation's
// terminal record; on the local host the Owner hands the request file over and
// the host itself writes a SHA-bound verification record beside the observation
// (verification.json), which the finalize step and the Repository's receipt
// validation accept as the only provenance. Both steps run the exact candidate
// image isolated (no network, read-only, the Runtime user, private SQLite, no
// secret, no Broker) and prove that nothing protected changed; neither installs
// a Context, touches a timer or grants trading authority.

const (
	trialRequestBound    = 131072
	trialMemoryHeadroom  = 1048576 // KiB: the isolated QA needs this much free
	trialQATimeout       = 30 * time.Minute
	trialFinalizeTimeout = 15 * time.Minute
	trialRequestMount    = "/run/aiql-candidate/request.json"
	trialEvidenceRoot    = "workspace/qa/evidence/native-trial"
)

var trialOwnerPattern = regexp.MustCompile(`^[A-Za-z0-9._@+-]{1,128}$`)

// hostMemoryAvailableKiB reads MemAvailable from /proc/meminfo; the fixture
// answers for the host.
var hostMemoryAvailableKiB = func() (int64, bool) {
	file, err := os.Open("/proc/meminfo")
	if err != nil {
		return 0, false
	}
	defer file.Close()
	scanner := bufio.NewScanner(file)
	for scanner.Scan() {
		fields := strings.Fields(scanner.Text())
		if len(fields) >= 2 && fields[0] == "MemAvailable:" {
			value, err := strconv.ParseInt(fields[1], 10, 64)
			return value, err == nil
		}
	}
	return 0, false
}

// trialIsolation is what docker inspect shows of the finished QA container: the
// Repository's receipt validation compares it with the mounts it expects.
type trialIsolation struct {
	Image      string
	HostConfig struct {
		NetworkMode    string
		ReadonlyRootfs bool
		Privileged     bool
	}
	Mounts []struct {
		Type, Source, Destination string
		RW                        bool
	}
}

// VerifyTrialCandidate runs the frozen Trial request's QA isolated and records
// the host's verification beside the observation. requestPath is the request
// file the Owner placed on the host (the output of `ops paper-trial prepare`).
func (d *Deployment) VerifyTrialCandidate(ctx context.Context, requestPath string) (DeploymentResult, error) {
	raw, request, err := readTrialRequest(requestPath)
	if err != nil {
		return nil, err
	}
	release := recoveryString(request, "release_id")
	image := recoveryString(recoveryMap(request["runtime_context"]), "exact_image_digest")
	if !repairIdent.MatchString(release) || !recoveryImage.MatchString(image) || recoveryString(request, "purpose") != "trial_prepare" {
		return nil, fail("paper_candidate_request_invalid")
	}
	unlock, err := d.cfg.Locks.Lock(ctx, filepath.Join(d.cfg.StateDir, "candidate-control.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	before, err := d.protectedState(ctx)
	if err != nil {
		return nil, err
	}
	bound, err := d.boundImage(ctx, image)
	if err != nil {
		return nil, err
	}
	if free, ok := hostMemoryAvailableKiB(); !ok || free < trialMemoryHeadroom {
		return nil, fail("paper_candidate_memory_insufficient")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	candidate := release + "/" + nonce
	directory := filepath.Join(d.candidates, release, nonce)
	if err := ownedDirectory(d.cfg.Root, d.candidates, 0o755, 0, 0); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	// The release and candidate directories and the request belong to root with
	// the Runtime group; only the trees the isolated QA writes belong to it.
	if err := ownedDirectory(d.candidates, directory, 0o750, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	for _, path := range []string{filepath.Dir(directory), directory} {
		if err := ownDirectory(path, 0o750, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	for _, path := range []string{filepath.Join(directory, "runtime-control"), filepath.Join(directory, "qa"), filepath.Join(directory, "runtime")} {
		if err := ownedDirectory(d.candidates, path, 0o750, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	if err := writeOwned(filepath.Join(directory, "request.json"), raw, 0o440, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	assets, err := d.materializeConfiguration(directory, request)
	if err != nil {
		return nil, err
	}
	resultRoot := trialEvidenceRoot + "/" + release + "/" + nonce
	result := filepath.Join(directory, "qa", filepath.FromSlash(resultRoot[len("workspace/qa/"):]))
	name := "aiql-trial-candidate-" + nonce[:12]
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	create := []string{"create", "--pull", "never", "--name", name, "--network", "none", "--read-only", "--user", "10001:10001",
		"--memory", "768m", "--memory-swap", "768m", "--cpus", "1", "--pids-limit", "256", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
		"--tmpfs", "/tmp:rw,nosuid,nodev,size=384m",
		"--env", "AIQL_ENVIRONMENT=development", "--env", "AIQL_TRIAL_QA_ISOLATED=1", "--env", "AIQL_IMAGE_DIGEST=" + image,
		"--mount", "type=bind,source=" + filepath.Join(directory, "request.json") + ",target=" + trialRequestMount + ",readonly",
		"--mount", "type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=" + containerWorkspace + "/automation/runtime-control",
		"--mount", "type=bind,source=" + filepath.Join(directory, "qa") + ",target=" + containerWorkspace + "/qa",
		"--mount", "type=bind,source=" + filepath.Join(directory, "runtime") + ",target=" + containerState}
	create = append(create, assets...)
	create = append(create, image, "/opt/venv/bin/python", "-B", containerRepository+"/tools/ops/bin/ops.py", "--db", containerState+"/runtime.sqlite3", "paper-trial", "qa-candidate", "--output", resultRoot+"/tests.json", "--image-digest", image)
	if _, err := hostRun(ctx, d.cfg, "paper_candidate_create_failed", 2*time.Minute, "docker", create...); err != nil {
		return nil, err
	}
	created, err := hostRun(ctx, d.cfg, "paper_candidate_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", name)
	if err != nil || string(created) != bound {
		_ = d.removeHelperContainer(ctx, name)
		return nil, fail("paper_candidate_image_mismatch")
	}
	run, runErr := d.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"start", "-a", name}, Timeout: trialQATimeout, ExtraFiles: []*os.File{}})
	// The container's isolation is read before it is removed; whatever the
	// outcome it is then removed and proven gone before anything it wrote is read.
	observed, inspectErr := d.inspectContainer(ctx, name)
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	if runErr != nil {
		return nil, fail("paper_candidate_qa_unknown")
	}
	if run.ExitCode != 0 {
		d.recovery.emit("candidate.verify", toolErrorCode(run.Stdout), run.ExitCode, nil)
		return nil, fail("paper_candidate_qa_failed")
	}
	if inspectErr != nil || observed.Image != bound {
		return nil, fail("paper_candidate_image_mismatch")
	}
	if !symlinkFree(directory) {
		return nil, fail("paper_candidate_directory_invalid")
	}
	resultsRaw, err := deploymentRead(filepath.Join(result, "candidate-results.json"), 4*1024*1024)
	if err != nil {
		return nil, fail("paper_candidate_results_missing")
	}
	results, err := recoveryJSON(resultsRaw)
	if err != nil {
		return nil, fail("paper_candidate_results_invalid")
	}
	if after, err := d.protectedState(ctx); err != nil || after != before {
		return nil, fail("paper_candidate_protected_state_changed")
	}
	mounts := []any{}
	for _, mount := range observed.Mounts {
		if mount.Type == "bind" {
			mounts = append(mounts, map[string]any{"destination": mount.Destination, "source": mount.Source, "read_only": !mount.RW})
		}
	}
	observation := recoveryObject{}
	for key, value := range results {
		observation[key] = value
	}
	observation["configuration_sha256"] = recoveryHash(raw)
	observation["image"] = map[string]any{"bound_digest": image, "bound_image_id": bound, "qa_image_id": observed.Image}
	observation["qa_isolation"] = map[string]any{"network_mode": observed.HostConfig.NetworkMode, "readonly_rootfs": observed.HostConfig.ReadonlyRootfs, "privileged": observed.HostConfig.Privileged, "mounts": mounts}
	observation["before"] = map[string]any{"protected_paper_state_sha256": before}
	observation["after"] = map[string]any{"protected_paper_state_sha256": before}
	observationRaw, err := canonicalJSON(observation)
	if err != nil {
		return nil, fail("paper_candidate_results_invalid")
	}
	verification := recoveryObject{"trial_candidate_verification_schema_version": 1, "candidate": candidate, "release_id": release, "request_sha256": recoveryHash(raw), "observation_sha256": recoveryHash(observationRaw), "image": observation["image"], "protected_paper_state_sha256": before, "qa_exit_code": 0, "verified_at": d.recovery.now().Format(time.RFC3339Nano), "host_control": controlIdentityOf(d.cfg), "origin": "aiql-agent-paper verify-trial-candidate", "status": "candidate_verified", "timers_activated": false, "broker_access": false, "live_effect": "none"}
	verificationRaw, err := canonicalJSON(verification)
	if err != nil {
		return nil, fail("paper_candidate_results_invalid")
	}
	// The host's own records and the finalize mount points do not exist before
	// the host creates them; one the QA container created is refused.
	for _, path := range []string{filepath.Join(directory, "qa", "results"), filepath.Join(directory, "qa", "decisions"), filepath.Join(result, "observation.json"), filepath.Join(result, "verification.json"), filepath.Join(result, "receipt.json")} {
		if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
			return nil, fail("paper_candidate_directory_invalid")
		}
	}
	// The finalize container mounts its own results and decisions over these
	// two points of the frozen QA tree; they exist before the freeze. The QA
	// and control trees are frozen first and the host's two records are then
	// published into the frozen tree, verification last, so a valid-looking
	// record never sits in a tree the Runtime user can still write.
	for _, path := range []string{filepath.Join(directory, "qa", "results"), filepath.Join(directory, "qa", "decisions")} {
		if err := ownedDirectory(directory, path, 0o550, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	for _, path := range []string{filepath.Join(directory, "qa"), filepath.Join(directory, "runtime-control")} {
		if err := freezeCandidate(path); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	if err := writeFrozen(result, filepath.Join(result, "observation.json"), observationRaw); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	if err := writeFrozen(result, filepath.Join(result, "verification.json"), verificationRaw); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	return DeploymentResult{"status": "candidate_verified", "candidate": candidate, "observation_sha256": recoveryHash(observationRaw), "verification_sha256": recoveryHash(verificationRaw), "protected_paper_state_unchanged": true, "timers_activated": false, "live_effect": "none"}, nil
}

// readTrialRequest reads the Owner's request file: an absolute path to a
// regular file of bounded size, no link anywhere in the path.
func readTrialRequest(path string) ([]byte, recoveryObject, error) {
	if !filepath.IsAbs(path) {
		return nil, nil, fail("paper_candidate_request_invalid")
	}
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() == 0 || info.Size() > trialRequestBound {
		return nil, nil, fail("paper_candidate_request_invalid")
	}
	raw, err := deploymentRead(path, trialRequestBound)
	if err != nil {
		return nil, nil, fail("paper_candidate_request_invalid")
	}
	request, err := recoveryJSON(raw)
	if err != nil {
		return nil, nil, fail("paper_candidate_request_invalid")
	}
	return raw, request, nil
}

// boundImage is the local image ID the exact Runtime image resolves to; for a
// local build the identity is the ID itself.
func (d *Deployment) boundImage(ctx context.Context, image string) (string, error) {
	if err := requireLocalImage(ctx, d.cfg, image, "runtime"); err != nil {
		return "", err
	}
	bound, err := hostRun(ctx, d.cfg, "paper_image_missing", 30*time.Second, "docker", "image", "inspect", "--format", "{{.Id}}", image)
	if err != nil {
		return "", err
	}
	if string(bound) != image {
		return "", fail("paper_candidate_image_mismatch")
	}
	return string(bound), nil
}

// materializeConfiguration writes the request's frozen strategy assets into
// the candidate's assets directory (root, Runtime group, 0440) and returns the
// read-only mounts the QA container receives, verified by the same reader the
// release path uses.
func (d *Deployment) materializeConfiguration(directory string, request recoveryObject) ([]string, error) {
	assets, ok := request["strategy_assets"].([]any)
	if !ok || len(assets) == 0 {
		return nil, fail("paper_candidate_configuration_incomplete")
	}
	if err := ownedDirectory(directory, filepath.Join(directory, "assets"), 0o750, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	for _, value := range assets {
		asset := recoveryMap(value)
		raw, err := base64.StdEncoding.Strict().DecodeString(recoveryString(asset, "content_base64"))
		if err != nil || len(raw) == 0 || len(raw) > 32768 || recoveryHash(raw) != asset["sha256"] {
			return nil, fail("paper_candidate_configuration_changed")
		}
		target := filepath.Join(directory, "assets", recoveryHash(raw)+".data")
		if existing, err := deploymentRead(target, 32768); err == nil {
			if string(existing) != string(raw) {
				return nil, fail("paper_candidate_configuration_changed")
			}
			continue
		}
		if err := writeOwned(target, raw, 0o440, 0, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	mounts, err := d.configurationMounts(directory)
	if err != nil {
		return nil, err
	}
	args := []string{}
	for _, mount := range mounts {
		args = append(args, "--mount", "type=bind,source="+mount.Source+",target="+mount.Target+",readonly")
	}
	return args, nil
}

// inspectContainer reads the finished container's image and isolation.
func (d *Deployment) inspectContainer(ctx context.Context, name string) (trialIsolation, error) {
	raw, err := hostRun(ctx, d.cfg, "paper_candidate_container_unknown", 30*time.Second, "docker", "inspect", name)
	if err != nil {
		return trialIsolation{}, err
	}
	var rows []trialIsolation
	if json.Unmarshal(raw, &rows) != nil || len(rows) != 1 {
		return trialIsolation{}, fail("paper_candidate_container_unknown")
	}
	return rows[0], nil
}

// controlIdentityOf is the installed bundle's content address and the hash of
// this executable, the host's own signature on a verification record.
func controlIdentityOf(cfg Config) map[string]any {
	identity := map[string]any{"bundle_sha256": cfg.Configuration["CONTROL_BUNDLE_SHA256"], "binary_sha256": "unknown"}
	if path, err := os.Executable(); err == nil {
		if raw, err := os.ReadFile(path); err == nil {
			identity["binary_sha256"] = recoveryHash(raw)
		}
	}
	return identity
}

// FinalizeTrialCandidate attests a verified candidate: the receipt binds the
// observation and the host's verification record, the Repository's qa-finalize
// validates every facet inside the isolated candidate image under the frozen
// independent QA owner, and the attestation records its decision. The same
// candidate can be finalized again only to the same result.
func (d *Deployment) FinalizeTrialCandidate(ctx context.Context, candidate, verificationSHA, owner string) (DeploymentResult, error) {
	if !deploymentCandidatePattern.MatchString(candidate) || !recoverySHA.MatchString(verificationSHA) || !trialOwnerPattern.MatchString(owner) {
		return nil, fail("paper_candidate_request_invalid")
	}
	release, nonce, _ := strings.Cut(candidate, "/")
	unlock, err := d.cfg.Locks.Lock(ctx, filepath.Join(d.cfg.StateDir, "candidate-control.lock"), 10*time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	if !repairIdent.MatchString(release) {
		return nil, fail("paper_candidate_request_invalid")
	}
	directory := filepath.Join(d.candidates, release, nonce)
	if info, err := os.Lstat(directory); err != nil || !info.IsDir() || !symlinkFree(directory) {
		return nil, fail("paper_candidate_directory_invalid")
	}
	resultRoot := trialEvidenceRoot + "/" + release + "/" + nonce
	result := filepath.Join(directory, "qa", filepath.FromSlash(resultRoot[len("workspace/qa/"):]))
	verificationRaw, err := deploymentRead(filepath.Join(result, "verification.json"), 128*1024)
	if err != nil || recoveryHash(verificationRaw) != verificationSHA {
		return nil, fail("paper_candidate_verification_invalid")
	}
	verification, err := recoveryJSON(verificationRaw)
	if err != nil {
		return nil, fail("paper_candidate_verification_invalid")
	}
	observationRaw, err := deploymentRead(filepath.Join(result, "observation.json"), 4*1024*1024)
	if err != nil {
		return nil, fail("paper_candidate_verification_invalid")
	}
	schema, schemaOK := recoveryInt(verification["trial_candidate_verification_schema_version"])
	exit, exitOK := recoveryInt(verification["qa_exit_code"])
	imageValue := recoveryMap(verification["image"])
	image := recoveryString(imageValue, "bound_digest")
	requestRaw, err := deploymentRead(filepath.Join(directory, "request.json"), trialRequestBound)
	if err != nil || !schemaOK || schema != 1 || verification["candidate"] != candidate || verification["release_id"] != release || verification["status"] != "candidate_verified" || verification["timers_activated"] != false || verification["broker_access"] != false || verification["live_effect"] != "none" || !exitOK || exit != 0 || verification["observation_sha256"] != recoveryHash(observationRaw) || verification["request_sha256"] != recoveryHash(requestRaw) || !recoveryImage.MatchString(image) || imageValue["bound_image_id"] != image {
		return nil, fail("paper_candidate_verification_invalid")
	}
	// The verified QA tree must still be the frozen one the host published.
	for _, path := range []string{filepath.Join(directory, "qa"), result, filepath.Join(directory, "runtime-control")} {
		uid, gid, owned := hostOwner(path)
		if info, err := os.Lstat(path); err != nil || !info.IsDir() || info.Mode().Perm() != 0o550 || !owned || uid != 0 || gid != runtimeImageUID {
			return nil, fail("paper_candidate_directory_invalid")
		}
	}
	observation, err := recoveryJSON(observationRaw)
	if err != nil {
		return nil, fail("paper_candidate_verification_invalid")
	}
	if _, err := d.boundImage(ctx, image); err != nil {
		return nil, err
	}
	assets, err := d.configurationMounts(directory)
	if err != nil {
		return nil, err
	}
	receiptPath := filepath.Join(result, "receipt.json")
	receiptRaw, err := deploymentRead(receiptPath, 4*1024*1024)
	if err != nil {
		receipt := recoveryObject{}
		for key, value := range observation {
			receipt[key] = value
		}
		receipt["trial_native_qa_receipt_schema_version"] = 2
		receipt["created_at"] = d.recovery.now().Format(time.RFC3339Nano)
		receipt["source_observation"] = map[string]any{"path": resultRoot + "/observation.json", "sha256": recoveryHash(observationRaw)}
		receipt["local_verification"] = map[string]any{"path": resultRoot + "/verification.json", "sha256": verificationSHA}
		receipt["status"], receipt["decision"], receipt["target"], receipt["offline_verified"] = "passed", "offline_release_ready", "offline_release", true
		if receiptRaw, err = canonicalJSON(receipt); err != nil {
			return nil, fail("paper_candidate_verification_invalid")
		}
		if err := writeFrozen(result, receiptPath, receiptRaw); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	} else {
		existing, err := recoveryJSON(receiptRaw)
		if err != nil || recoveryMap(existing["local_verification"])["sha256"] != verificationSHA || recoveryMap(existing["source_observation"])["sha256"] != recoveryHash(observationRaw) {
			return nil, fail("paper_candidate_receipt_conflict")
		}
	}
	attestation := filepath.Join(directory, "attestation")
	if err := ownedDirectory(directory, attestation, 0o750, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	finalizedPath := filepath.Join(attestation, "finalized.json")
	finalizeDirs := []string{filepath.Join(directory, "finalize-results"), filepath.Join(directory, "finalize-decisions")}
	if existing, err := deploymentRead(finalizedPath, 128*1024); err == nil {
		// Finalized before: the recorded decision is the result. Nothing runs
		// again; the record must still bind this receipt and the frozen decision.
		accepted, err := recoveryJSON(existing)
		if err != nil || accepted["receipt_sha256"] != recoveryHash(receiptRaw) || !trialDecisionBound(directory, accepted) {
			return nil, fail("paper_candidate_attestation_conflict")
		}
		return DeploymentResult{"status": "candidate_accepted", "candidate": candidate, "receipt_sha256": recoveryHash(receiptRaw), "timers_activated": false, "live_effect": "none"}, nil
	}
	// Without an attestation the finalize outputs are unproven: they are
	// replaced by empty trees the isolated finalize writes, after a finalize
	// container an interrupted run left behind is removed and proven gone.
	name := "aiql-trial-finalize-" + nonce[:12]
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	for _, path := range finalizeDirs {
		if err := removeOwnedTree(path); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
		if err := ownedDirectory(directory, path, 0o750, runtimeImageUID, runtimeImageUID); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	create := []string{"create", "--pull", "never", "--name", name, "--network", "none", "--read-only", "--user", "10001:10001",
		"--memory", "512m", "--memory-swap", "512m", "--cpus", "1", "--pids-limit", "128", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
		"--tmpfs", "/tmp:rw,nosuid,nodev,size=128m", "--env", "AIQL_ENVIRONMENT=development",
		"--mount", "type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=" + containerWorkspace + "/automation/runtime-control,readonly",
		"--mount", "type=bind,source=" + filepath.Join(directory, "qa") + ",target=" + containerWorkspace + "/qa,readonly",
		"--mount", "type=bind,source=" + filepath.Join(directory, "finalize-results") + ",target=" + containerWorkspace + "/qa/results",
		"--mount", "type=bind,source=" + filepath.Join(directory, "finalize-decisions") + ",target=" + containerWorkspace + "/qa/decisions"}
	for _, mount := range assets {
		create = append(create, "--mount", "type=bind,source="+mount.Source+",target="+mount.Target+",readonly")
	}
	create = append(create, image, "/opt/venv/bin/python", "-B", containerRepository+"/tools/ops/bin/ops.py", "paper-trial", "qa-finalize", "--release-id", release, "--receipt", resultRoot+"/receipt.json", "--qa-owner", owner)
	if _, err := hostRun(ctx, d.cfg, "paper_candidate_create_failed", 2*time.Minute, "docker", create...); err != nil {
		return nil, err
	}
	created, err := hostRun(ctx, d.cfg, "paper_candidate_container_unknown", 30*time.Second, "docker", "inspect", "--format", "{{.Image}}", name)
	if err != nil || string(created) != image {
		_ = d.removeHelperContainer(ctx, name)
		return nil, fail("paper_candidate_image_mismatch")
	}
	run, runErr := d.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"start", "-a", name}, Timeout: trialFinalizeTimeout, ExtraFiles: []*os.File{}})
	if err := d.removeHelperContainer(ctx, name); err != nil {
		return nil, err
	}
	if runErr != nil {
		return nil, fail("paper_candidate_finalize_unknown")
	}
	if run.ExitCode != 0 {
		d.recovery.emit("candidate.finalize", toolErrorCode(run.Stdout), run.ExitCode, nil)
		return nil, fail("paper_candidate_finalize_failed")
	}
	for _, path := range finalizeDirs {
		if !symlinkFree(path) {
			return nil, fail("paper_candidate_directory_invalid")
		}
	}
	value, err := receiptObject(run.Stdout)
	data := recoveryMap(value["data"])
	decision := recoveryString(data, "qa_decision")
	if _, claimed := data["qa_decision_sha256"]; err != nil || claimed || value["status"] != "ok" || data["state"] != "candidate_verified" || data["timers_activated"] != false || data["release_id"] != release || data["receipt_sha256"] != recoveryHash(receiptRaw) || !strings.HasPrefix(decision, "workspace/qa/decisions/") || filepath.ToSlash(filepath.Clean(decision)) != decision {
		return nil, fail("paper_candidate_finalize_invalid")
	}
	// The finalize outputs are frozen before the decision they hold is hashed
	// into the attestation, so the bytes the switch later copies are the bytes
	// recorded here.
	for _, path := range finalizeDirs {
		if err := freezeCandidate(path); err != nil {
			return nil, fail("paper_candidate_storage_unavailable")
		}
	}
	decisionRaw, err := deploymentRead(filepath.Join(directory, "finalize-decisions", filepath.FromSlash(strings.TrimPrefix(decision, "workspace/qa/decisions/"))), 4*1024*1024)
	if err != nil {
		return nil, fail("paper_candidate_finalize_invalid")
	}
	data["qa_decision_sha256"] = recoveryHash(decisionRaw)
	finalized, err := canonicalJSON(data)
	if err != nil {
		return nil, fail("paper_candidate_finalize_invalid")
	}
	if err := writeOwned(finalizedPath, finalized, 0o440, 0, runtimeImageUID); err != nil {
		return nil, fail("paper_candidate_storage_unavailable")
	}
	return DeploymentResult{"status": "candidate_accepted", "candidate": candidate, "receipt_sha256": recoveryHash(receiptRaw), "timers_activated": false, "live_effect": "none"}, nil
}

// trialDecisionBound proves the attestation's QA decision is the frozen file
// the finalize wrote: a regular file under finalize-decisions whose bytes hash
// to the recorded qa_decision_sha256.
func trialDecisionBound(directory string, accepted recoveryObject) bool {
	decision := recoveryString(accepted, "qa_decision")
	if !strings.HasPrefix(decision, "workspace/qa/decisions/") || filepath.ToSlash(filepath.Clean(decision)) != decision {
		return false
	}
	raw, err := deploymentRead(filepath.Join(directory, "finalize-decisions", filepath.FromSlash(strings.TrimPrefix(decision, "workspace/qa/decisions/"))), 4*1024*1024)
	return err == nil && recoverySHA.MatchString(recoveryString(accepted, "qa_decision_sha256")) && accepted["qa_decision_sha256"] == recoveryHash(raw)
}

// removeOwnedTree removes a host-owned tree without following links, making
// its directories writable first so a frozen tree can be removed.
func removeOwnedTree(path string) error {
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil || !info.IsDir() || !symlinkFree(path) {
		return errors.New("tree is not a plain directory")
	}
	if err := filepath.WalkDir(path, func(current string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if entry.Type()&fs.ModeSymlink != 0 {
			return errors.New("tree holds a link")
		}
		if entry.IsDir() {
			return ownDirectory(current, 0o700, 0, 0)
		}
		return nil
	}); err != nil {
		return err
	}
	if err := os.RemoveAll(path); err != nil || recoveryExists(path) {
		return errors.New("tree was not removed")
	}
	return nil
}

// writeFrozen publishes one more file into a frozen (0550) directory: the
// directory is opened for the write and frozen again, whatever happens.
func writeFrozen(directory, path string, raw []byte) error {
	info, err := os.Lstat(directory)
	if err != nil || !info.IsDir() {
		return errors.New("frozen directory is not a directory")
	}
	if err := os.Chmod(directory, 0o750); err != nil {
		return err
	}
	defer func() { _ = os.Chmod(directory, 0o550) }()
	return writeOwned(path, raw, 0o440, 0, runtimeImageUID)
}

// ownDirectory sets a directory's owner and mode through a descriptor opened
// without following a link, so a link swapped in never redirects the change.
func ownDirectory(path string, mode os.FileMode, uid, gid int) error {
	file, err := openNoFollow(path)
	if err != nil {
		return err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.IsDir() {
		return errors.New("not a directory")
	}
	if err := hostFchown(file, uid, gid); err != nil {
		return err
	}
	return file.Chmod(mode)
}
