package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// trialRunner answers the Trial candidate containers in front of the host
// fixture: the attached QA run writes the Repository's outputs into the
// candidate's mounted QA tree, the finalize run answers like qa-finalize, and a
// finished container is inspected from the arguments it was created with.
type trialRunner struct {
	f              *hostFixture
	context        recoveryObject
	creates        map[string][]string
	qaExit         int
	qaStdout       string
	plant          func(directory string)
	finalizeExit   int
	finalizeStdout string
	finalizeTwist  func(data recoveryObject)
	qaRuns         int
}

func (r *trialRunner) Run(ctx context.Context, c Command) (CommandResult, error) {
	if c.Name == "docker" {
		// An intercepted command is recorded like the fixture's own.
		record := func() {
			text := execText(c)
			r.f.calls = append(r.f.calls, text)
			if r.f.commandHook != nil {
				r.f.commandHook(text)
			}
		}
		switch {
		case c.Args[0] == "image" && c.Args[1] == "inspect" && decisionArg(c.Args, "--format") == "{{.Id}}":
			record()
			image := c.Args[len(c.Args)-1]
			if _, known := r.f.images[image]; !known {
				return CommandResult{ExitCode: 1}, nil
			}
			return CommandResult{Stdout: []byte(image + "\n")}, nil
		case c.Args[0] == "create":
			r.creates[decisionArg(c.Args, "--name")] = append([]string{}, c.Args...)
		case c.Args[0] == "start" && len(c.Args) == 3 && c.Args[1] == "-a":
			record()
			return r.attached(c.Args[2]), nil
		case c.Args[0] == "inspect" && len(c.Args) == 2:
			record()
			return r.inspect(c.Args[1])
		}
	}
	return hostTestRunner{r.f}.Run(ctx, c)
}

func (r *trialRunner) mountSource(name, target string) string {
	for i, arg := range r.creates[name] {
		if arg == "--mount" && strings.Contains(r.creates[name][i+1], ",target="+target) {
			value := strings.TrimPrefix(r.creates[name][i+1], "type=bind,source=")
			return value[:strings.Index(value, ",target=")]
		}
	}
	return ""
}

// attached runs the container's command: the candidate QA publishes the frozen
// Context and its results, the finalize answers with its decision.
func (r *trialRunner) attached(name string) CommandResult {
	args := r.creates[name]
	if strings.HasPrefix(name, "aiql-trial-candidate-") {
		r.qaRuns++
		qa := r.mountSource(name, containerWorkspace+"/qa")
		control := r.mountSource(name, containerWorkspace+"/automation/runtime-control")
		output := decisionArg(args, "--output")
		release := decisionArg(args, "--release-id")
		if release == "" {
			release = strings.Split(strings.TrimPrefix(output, trialEvidenceRoot+"/"), "/")[0]
		}
		runRoot := filepath.Dir(output)
		contextRaw := recoveryCanonical(r.context)
		if err := repairWrite(filepath.Join(control, "contexts", release+".json"), contextRaw); err != nil {
			r.f.t.Fatal(err)
		}
		results := recoveryObject{"trial_native_qa_observation_schema_version": 2, "execution_scope": "candidate_isolated", "release_id": release, "active_context": recoveryObject{"path": "workspace/automation/runtime-control/contexts/" + release + ".json", "sha256": recoveryHash(contextRaw)}, "run_root": runRoot, "transaction_authority": false, "broker_access": false, "live_effect": "none"}
		resultDir := filepath.Join(qa, filepath.FromSlash(strings.TrimPrefix(runRoot, "workspace/qa/")))
		if err := repairWrite(filepath.Join(resultDir, "candidate-results.json"), recoveryCanonical(results)); err != nil {
			r.f.t.Fatal(err)
		}
		if r.plant != nil {
			r.plant(filepath.Dir(qa))
		}
		if r.qaExit != 0 {
			return CommandResult{ExitCode: r.qaExit, Stdout: []byte(r.qaStdout), Stderr: []byte("PRIVATE_QA_TRACE")}
		}
		return CommandResult{Stdout: []byte(`{"status":"candidate_tests_passed","timers_activated":false,"live_effect":"none"}` + "\n")}
	}
	if r.finalizeExit != 0 {
		return CommandResult{ExitCode: r.finalizeExit, Stdout: []byte(r.finalizeStdout), Stderr: []byte("PRIVATE_FINALIZE_TRACE")}
	}
	qa := r.mountSource(name, containerWorkspace+"/qa")
	receipt := decisionArg(args, "--receipt")
	raw, err := os.ReadFile(filepath.Join(qa, filepath.FromSlash(strings.TrimPrefix(receipt, "workspace/qa/"))))
	if err != nil {
		return CommandResult{ExitCode: 5, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "trial_native_receipt_invalid"}})}
	}
	release := decisionArg(args, "--release-id")
	data := recoveryObject{"release_id": release, "state": "candidate_verified", "qa_decision": "workspace/qa/decisions/" + release + ".json", "receipt_sha256": recoveryHash(raw), "timers_activated": false, "live_effect": "none"}
	if err := repairWrite(filepath.Join(r.mountSource(name, containerWorkspace+"/qa/decisions"), release+".json"), recoveryCanonical(recoveryObject{"qa_decision_id": release, "receipt_sha256": recoveryHash(raw)})); err != nil {
		r.f.t.Fatal(err)
	}
	if r.finalizeTwist != nil {
		r.finalizeTwist(data)
	}
	return CommandResult{Stdout: recoveryCanonical(recoveryObject{"status": "ok", "data": data})}
}

func (r *trialRunner) inspect(name string) (CommandResult, error) {
	args, ok := r.creates[name]
	if !ok {
		return CommandResult{ExitCode: 1, Stderr: []byte("Error: No such object: " + name)}, nil
	}
	image := ""
	for _, arg := range args {
		if recoveryImage.MatchString(arg) {
			image = arg
		}
	}
	mounts := []any{}
	for i, arg := range args {
		if arg != "--mount" {
			continue
		}
		fields := map[string]string{}
		readonly := false
		for _, part := range strings.Split(args[i+1], ",") {
			key, value, found := strings.Cut(part, "=")
			if !found {
				readonly = readonly || part == "readonly"
				continue
			}
			fields[key] = value
		}
		mounts = append(mounts, recoveryObject{"Type": fields["type"], "Source": fields["source"], "Destination": fields["target"], "RW": !readonly})
	}
	network := "bridge"
	if recoveryHas(args, "--network") {
		network = decisionArg(args, "--network")
	}
	return recoveryTestObject([]any{recoveryObject{"Image": image, "HostConfig": recoveryObject{"NetworkMode": network, "ReadonlyRootfs": recoveryHas(args, "--read-only"), "Privileged": false}, "Mounts": mounts}}), nil
}

// trialHost is a Paper host with a frozen Trial request file for the fixture's
// Runtime image and the Trial containers answered by trialRunner.
func trialHost(t *testing.T) (*hostFixture, *Deployment, *trialRunner, string) {
	t.Helper()
	f, _ := capabilityHost(t)
	if err := os.MkdirAll(f.cfg.StateDir, 0o700); err != nil {
		t.Fatal(err)
	}
	f.cfg.Configuration["CONTROL_BUNDLE_SHA256"] = strings.Repeat("b", 64)
	ref := func(path string, raw []byte) recoveryObject {
		return recoveryObject{"path": path, "sha256": recoveryHash(raw)}
	}
	signalPath, contractPath := "workspace/research/cycles/fixture/signal.yaml", "workspace/research/cycles/fixture/contract.yaml"
	signal, contract := []byte("protective_stop_points: 380\n"), []byte("status: frozen\n")
	signalRef, contractRef := ref(signalPath, signal), ref(contractPath, contract)
	admission := recoveryCanonical(recoveryObject{"assessment": recoveryObject{"strategy_id": "sector", "version": "0.1.1", "paper_signal_config_reference": signalRef, "data_contract_reference": contractRef}})
	admissionPath := "workspace/validation/provisional-paper/sector-0.1.1.json"
	context := recoveryObject{"eligible_strategy_id": "sector", "eligible_strategy_version": "0.1.1", "trial_date": "2026-10-27", "exact_image_digest": f.image, "operational_release_id": "trial-r1", "qualification_reference": ref(admissionPath, admission), "paper_signal_config_reference": signalRef}
	files := map[string][]byte{"strategies/library/sector/0.1.1.yaml": []byte("strategy_id: sector\nversion: 0.1.1\n"), "strategies/state/sector/0.1.1.json": []byte(`{"strategy_id":"sector","version":"0.1.1"}`), admissionPath: admission, signalPath: signal, contractPath: contract}
	assets := []any{}
	for path, raw := range files {
		asset := ref(path, raw)
		asset["content_base64"] = base64.StdEncoding.EncodeToString(raw)
		assets = append(assets, asset)
	}
	request := recoveryObject{"control_schema_version": 2, "purpose": "trial_prepare", "release_id": "trial-r1", "runtime_context": context, "strategy_assets": assets, "manifest_path": "workspace/automation/runtime-control/releases/trial-r1.yaml"}
	requestPath := filepath.Join(f.root, "owner", "trial-request.json")
	if err := repairWrite(requestPath, recoveryCanonical(request)); err != nil {
		t.Fatal(err)
	}
	runner := &trialRunner{f: f, context: context, creates: map[string][]string{}}
	f.cfg.Runner = runner
	previous := hostMemoryAvailableKiB
	hostMemoryAvailableKiB = func() (int64, bool) { return 4 * 1024 * 1024, true }
	t.Cleanup(func() { hostMemoryAvailableKiB = previous })
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { unfreeze(d.candidates) })
	return f, d, runner, requestPath
}

func TestTrialCandidateIsVerifiedIsolatedFinalizedOnItsHostRecordAndLoadable(t *testing.T) {
	f, d, _, requestPath := trialHost(t)
	ctx := context.Background()
	lock := filepath.Join(f.cfg.StateDir, "candidate-control.lock")
	locked := false
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker start -a aiql-trial-candidate-") && f.locks.Owned(lock) {
			locked = true
		}
	}
	value, err := d.VerifyTrialCandidate(ctx, requestPath)
	if err != nil || value["status"] != "candidate_verified" || value["protected_paper_state_unchanged"] != true || value["timers_activated"] != false || !locked {
		t.Fatalf("value=%s err=%v locked=%v", recoveryCanonical(value), err, locked)
	}
	candidate := recoveryString(recoveryObject(value), "candidate")
	if !deploymentCandidatePattern.MatchString(candidate) || !strings.HasPrefix(candidate, "trial-r1/") {
		t.Fatalf("candidate %q", candidate)
	}
	release, nonce, _ := strings.Cut(candidate, "/")
	directory := filepath.Join(d.candidates, release, nonce)
	create := f.find("docker create --pull never --name aiql-trial-candidate-")
	requestRaw, _ := os.ReadFile(requestPath)
	for _, want := range []string{" --network none --read-only --user 10001:10001 --memory 768m --memory-swap 768m --cpus 1 --pids-limit 256 --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,nodev,size=384m --env AIQL_ENVIRONMENT=development --env AIQL_TRIAL_QA_ISOLATED=1 --env AIQL_IMAGE_DIGEST=" + f.image + " --mount type=bind,source=" + filepath.Join(directory, "request.json") + ",target=/run/aiql-candidate/request.json,readonly --mount type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=/opt/aiql/workspace/automation/runtime-control --mount type=bind,source=" + filepath.Join(directory, "qa") + ",target=/opt/aiql/workspace/qa --mount type=bind,source=" + filepath.Join(directory, "runtime") + ",target=/var/lib/aiql --mount type=bind,source=" + filepath.Join(directory, "assets"), ",target=/opt/aiql/strategies/library/sector/0.1.1.yaml,readonly", ",target=/opt/aiql/workspace/validation/provisional-paper/sector-0.1.1.json,readonly", " " + f.image + " /opt/venv/bin/python -B /opt/aiql/tools/ops/bin/ops.py --db /var/lib/aiql/runtime.sqlite3 paper-trial qa-candidate --output workspace/qa/evidence/native-trial/trial-r1/" + nonce + "/tests.json --image-digest " + f.image} {
		if !strings.Contains(create, want) {
			t.Fatalf("create lacks %q:\n%s", want, create)
		}
	}
	if strings.Count(create, ",readonly") != 6 || strings.Contains(create, "aiql-broker") || strings.Contains(create, "aiql-secrets") || strings.Contains(create, f.paper()) {
		t.Fatalf("candidate mounts: %s", create)
	}
	result := filepath.Join(directory, "qa", "evidence", "native-trial", release, nonce)
	observationRaw, err := os.ReadFile(filepath.Join(result, "observation.json"))
	if err != nil {
		t.Fatal(err)
	}
	verificationRaw, err := os.ReadFile(filepath.Join(result, "verification.json"))
	if err != nil {
		t.Fatal(err)
	}
	observation, _ := recoveryJSON(observationRaw)
	verification, _ := recoveryJSON(verificationRaw)
	if value["observation_sha256"] != recoveryHash(observationRaw) || value["verification_sha256"] != recoveryHash(verificationRaw) || verification["observation_sha256"] != recoveryHash(observationRaw) || verification["candidate"] != candidate || verification["status"] != "candidate_verified" || verification["request_sha256"] != recoveryHash(requestRaw) || recoveryMap(verification["host_control"])["bundle_sha256"] != strings.Repeat("b", 64) || !recoverySHA.MatchString(recoveryString(recoveryMap(verification["host_control"]), "binary_sha256")) {
		t.Fatalf("verification: %s", verificationRaw)
	}
	if observation["configuration_sha256"] != recoveryHash(requestRaw) || recoveryMap(observation["image"])["bound_image_id"] != f.image || recoveryMap(observation["image"])["qa_image_id"] != f.image || recoveryMap(observation["qa_isolation"])["network_mode"] != "none" || recoveryMap(observation["qa_isolation"])["readonly_rootfs"] != true || recoveryMap(observation["before"])["protected_paper_state_sha256"] != recoveryMap(observation["after"])["protected_paper_state_sha256"] {
		t.Fatalf("observation: %s", observationRaw)
	}
	if mounts, _ := recoveryMap(observation["qa_isolation"])["mounts"].([]any); len(mounts) != 9 {
		t.Fatalf("observed mounts: %s", observationRaw)
	}
	// Request, assets, results: files 0440; the QA and control trees frozen
	// with the finalize mount points in place; the private runtime untouched.
	for _, name := range []string{"request.json", "qa/evidence/native-trial/" + release + "/" + nonce + "/candidate-results.json", "qa/evidence/native-trial/" + release + "/" + nonce + "/observation.json", "runtime-control/contexts/trial-r1.json"} {
		if info, err := os.Lstat(filepath.Join(directory, filepath.FromSlash(name))); err != nil || info.Mode().Perm() != 0o440 {
			t.Fatalf("%s: %v %v", name, info, err)
		}
	}
	if matches, _ := filepath.Glob(filepath.Join(directory, "assets", "*.data")); len(matches) != 5 {
		t.Fatalf("assets: %v", matches)
	}
	for _, name := range []string{"qa", "qa/results", "qa/decisions", "runtime-control", "runtime-control/contexts"} {
		if info, err := os.Lstat(filepath.Join(directory, filepath.FromSlash(name))); err != nil || info.Mode().Perm() != 0o550 {
			t.Fatalf("%s not frozen: %v %v", name, info, err)
		}
	}
	if info, err := os.Lstat(filepath.Join(directory, "runtime")); err != nil || info.Mode().Perm() != 0o750 {
		t.Fatalf("runtime: %v %v", info, err)
	}
	if f.count("docker rm -f aiql-trial-candidate-") < 2 || f.count("docker ps -a --filter name=^/aiql-trial-candidate-") < 2 || f.containers["aiql-trial-candidate-"+nonce[:12]] != "" {
		t.Fatalf("helper cleanup: %v", f.calls)
	}
	assertPaperUntouched(t, f)
	f.commandHook = nil
	// Finalize: the receipt binds the observation and the host record, the
	// Repository's qa-finalize runs isolated on the frozen QA tree, and the
	// attestation records its decision.
	verificationSHA := recoveryString(recoveryObject(value), "verification_sha256")
	accepted, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa")
	if err != nil || accepted["status"] != "candidate_accepted" || accepted["candidate"] != candidate || accepted["timers_activated"] != false {
		t.Fatalf("accepted=%s err=%v", recoveryCanonical(accepted), err)
	}
	receiptRaw, err := os.ReadFile(filepath.Join(result, "receipt.json"))
	if err != nil {
		t.Fatal(err)
	}
	receipt, _ := recoveryJSON(receiptRaw)
	if accepted["receipt_sha256"] != recoveryHash(receiptRaw) || recoveryMap(receipt["local_verification"])["sha256"] != verificationSHA || recoveryMap(receipt["local_verification"])["path"] != "workspace/qa/evidence/native-trial/"+release+"/"+nonce+"/verification.json" || recoveryMap(receipt["source_observation"])["sha256"] != recoveryHash(observationRaw) || receipt["configuration_sha256"] != recoveryHash(requestRaw) || receipt["status"] != "passed" || receipt["offline_verified"] != true {
		t.Fatalf("receipt: %s", receiptRaw)
	}
	if info, err := os.Lstat(filepath.Join(result, "receipt.json")); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("receipt mode %v %v", info, err)
	}
	if info, err := os.Lstat(result); err != nil || info.Mode().Perm() != 0o550 {
		t.Fatalf("result directory left open: %v %v", info, err)
	}
	finalize := f.find("docker create --pull never --name aiql-trial-finalize-")
	for _, want := range []string{" --network none --read-only --user 10001:10001 --memory 512m --memory-swap 512m --cpus 1 --pids-limit 128 --cap-drop ALL --security-opt no-new-privileges:true --tmpfs /tmp:rw,nosuid,nodev,size=128m --env AIQL_ENVIRONMENT=development --mount type=bind,source=" + filepath.Join(directory, "runtime-control") + ",target=/opt/aiql/workspace/automation/runtime-control,readonly --mount type=bind,source=" + filepath.Join(directory, "qa") + ",target=/opt/aiql/workspace/qa,readonly --mount type=bind,source=" + filepath.Join(directory, "finalize-results") + ",target=/opt/aiql/workspace/qa/results --mount type=bind,source=" + filepath.Join(directory, "finalize-decisions") + ",target=/opt/aiql/workspace/qa/decisions --mount type=bind,source=" + filepath.Join(directory, "assets"), " " + f.image + " /opt/venv/bin/python -B /opt/aiql/tools/ops/bin/ops.py paper-trial qa-finalize --release-id trial-r1 --receipt workspace/qa/evidence/native-trial/trial-r1/" + nonce + "/receipt.json --qa-owner fixture-independent-qa"} {
		if !strings.Contains(finalize, want) {
			t.Fatalf("finalize lacks %q:\n%s", want, finalize)
		}
	}
	finalizedRaw, err := os.ReadFile(filepath.Join(directory, "attestation", "finalized.json"))
	if err != nil {
		t.Fatal(err)
	}
	finalized, _ := recoveryJSON(finalizedRaw)
	if finalized["state"] != "candidate_verified" || finalized["receipt_sha256"] != recoveryHash(receiptRaw) || finalized["qa_decision"] != "workspace/qa/decisions/trial-r1.json" {
		t.Fatalf("attestation: %s", finalizedRaw)
	}
	// The finalize outputs are frozen and the attestation binds the decision
	// bytes; finalizing again returns the recorded result without a new run.
	decisionPath := filepath.Join(directory, "finalize-decisions", "trial-r1.json")
	decisionRaw, err := os.ReadFile(decisionPath)
	if err != nil || finalized["qa_decision_sha256"] != recoveryHash(decisionRaw) {
		t.Fatalf("decision binding: %s %v", finalizedRaw, err)
	}
	for _, name := range []string{"finalize-results", "finalize-decisions"} {
		if info, err := os.Lstat(filepath.Join(directory, name)); err != nil || info.Mode().Perm() != 0o550 {
			t.Fatalf("%s not frozen: %v %v", name, info, err)
		}
	}
	if info, err := os.Lstat(directory); err != nil || info.Mode().Perm() != 0o750 {
		t.Fatalf("candidate directory: %v %v", info, err)
	}
	runs := f.count("docker start -a aiql-trial-finalize-")
	if again, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err != nil || again["receipt_sha256"] != accepted["receipt_sha256"] || f.count("docker start -a aiql-trial-finalize-") != runs {
		t.Fatalf("second finalize: %s %v", recoveryCanonical(again), err)
	}
	if raw, _ := os.ReadFile(filepath.Join(result, "receipt.json")); string(raw) != string(receiptRaw) {
		t.Fatal("receipt rewritten by the second finalize")
	}
	if raw, _ := os.ReadFile(filepath.Join(directory, "attestation", "finalized.json")); string(raw) != string(finalizedRaw) {
		t.Fatal("attestation replaced")
	}
	// The switch path loads exactly this candidate.
	loaded, err := d.loadCandidate(directory)
	if err != nil || loaded["candidate"] != candidate || loaded["request_sha256"] != recoveryHash(requestRaw) || loaded["qa_decision"] != "workspace/qa/decisions/trial-r1.json" {
		t.Fatalf("loadCandidate: %s %v", recoveryCanonical(loaded), err)
	}
	// A decision changed after the attestation is refused by finalize and by
	// the switch alike.
	unfreeze(filepath.Join(directory, "finalize-decisions"))
	// The frozen decision is read-only; an unprivileged test process must
	// make it writable before it can forge it.
	if err := os.Chmod(decisionPath, 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(decisionPath, []byte(`{"qa_decision_id":"forged"}`+"\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_attestation_conflict" {
		t.Fatalf("changed decision at finalize: %v", err)
	}
	if _, err := d.loadCandidate(directory); err == nil || PublicError(err, nil).Code != "paper_candidate_qa_decision_invalid" {
		t.Fatalf("changed decision at the switch: %v", err)
	}
	assertPaperUntouched(t, f)
	f.assertNoPrivateOutput()
}

func TestTrialCandidateVerifyAndFinalizeFailClosed(t *testing.T) {
	f, d, runner, requestPath := trialHost(t)
	ctx := context.Background()
	// Requests: a relative path, a link, an oversized or malformed file, a
	// foreign purpose.
	if _, err := d.VerifyTrialCandidate(ctx, "owner/trial-request.json"); err == nil || PublicError(err, nil).Code != "paper_candidate_request_invalid" {
		t.Fatalf("relative path: %v", err)
	}
	link := filepath.Join(f.root, "owner", "link.json")
	if err := os.Symlink(requestPath, link); err != nil {
		t.Fatal(err)
	}
	if _, err := d.VerifyTrialCandidate(ctx, link); err == nil || PublicError(err, nil).Code != "paper_candidate_request_invalid" {
		t.Fatalf("linked request: %v", err)
	}
	foreign := filepath.Join(f.root, "owner", "foreign.json")
	if err := repairWrite(foreign, recoveryCanonical(recoveryObject{"release_id": "trial-r1", "purpose": "other", "runtime_context": recoveryObject{"exact_image_digest": f.image}})); err != nil {
		t.Fatal(err)
	}
	if _, err := d.VerifyTrialCandidate(ctx, foreign); err == nil || PublicError(err, nil).Code != "paper_candidate_request_invalid" || f.count("docker create") != 0 {
		t.Fatalf("foreign purpose: %v", err)
	}
	// Not enough memory headroom for the isolated QA: nothing is created.
	hostMemoryAvailableKiB = func() (int64, bool) { return trialMemoryHeadroom - 1, true }
	if _, err := d.VerifyTrialCandidate(ctx, requestPath); err == nil || PublicError(err, nil).Code != "paper_candidate_memory_insufficient" || f.count("docker create") != 0 {
		t.Fatalf("memory: %v", err)
	}
	hostMemoryAvailableKiB = func() (int64, bool) { return 4 * 1024 * 1024, true }
	// A failed QA keeps its bounded error code in the event stream, the
	// container is gone, and the candidate directory holds no verification.
	var events []Event
	f.cfg.Emit = func(event Event) { events = append(events, event) }
	d, err := NewDeployment(f.cfg)
	if err != nil {
		t.Fatal(err)
	}
	runner.qaExit, runner.qaStdout = 4, string(recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "trial_candidate_control_failed", "message": "PRIVATE_TOOL_TRACE"}}))
	if _, err := d.VerifyTrialCandidate(ctx, requestPath); err == nil || PublicError(err, nil).Code != "paper_candidate_qa_failed" {
		t.Fatalf("failed QA: %v", err)
	}
	coded := false
	for _, event := range events {
		if event.Stage == "candidate.verify" && event.ErrorCode == "trial_candidate_control_failed" && event.Details["tool_exit_code"] == 4 {
			coded = true
		}
		if strings.Contains(string(recoveryCanonical(event)), "PRIVATE") {
			t.Fatalf("private tool output in an event: %+v", event)
		}
	}
	if !coded || f.containers["aiql-trial-candidate-"] != "" {
		t.Fatalf("QA failure not recorded: %+v", events)
	}
	if matches, _ := filepath.Glob(filepath.Join(d.candidates, "trial-r1", "*", "qa", "evidence", "native-trial", "trial-r1", "*", "verification.json")); len(matches) != 0 {
		t.Fatalf("verification written for a failed QA: %v", matches)
	}
	runner.qaExit = 0
	// A link the candidate planted discards the proof.
	runner.plant = func(directory string) {
		if err := os.Symlink("/etc/hostname", filepath.Join(directory, "qa", "planted")); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := d.VerifyTrialCandidate(ctx, requestPath); err == nil || PublicError(err, nil).Code != "paper_candidate_directory_invalid" {
		t.Fatalf("planted link: %v", err)
	}
	// A host record name or a finalize mount point the QA container created
	// is refused before the host writes anything.
	for _, planted := range []string{"qa/decisions", "qa/results"} {
		runner.plant = func(directory string) {
			if err := os.MkdirAll(filepath.Join(directory, filepath.FromSlash(planted)), 0o750); err != nil {
				t.Fatal(err)
			}
		}
		if _, err := d.VerifyTrialCandidate(ctx, requestPath); err == nil || PublicError(err, nil).Code != "paper_candidate_directory_invalid" {
			t.Fatalf("planted %s: %v", planted, err)
		}
	}
	runner.plant = nil
	// Protected state that moves during the QA discards the proof.
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker start -a aiql-trial-candidate-") {
			f.timersActive = true
		}
	}
	if _, err := d.VerifyTrialCandidate(ctx, requestPath); err == nil || PublicError(err, nil).Code != "paper_candidate_protected_state_changed" {
		t.Fatalf("moved state: %v", err)
	}
	f.commandHook, f.timersActive = nil, false
	// A good verification, then finalize refusals: a bad owner, a wrong or
	// foreign verification hash, an unverified candidate, a failed finalize.
	value, err := d.VerifyTrialCandidate(ctx, requestPath)
	if err != nil {
		t.Fatal(err)
	}
	candidate, verificationSHA := recoveryString(recoveryObject(value), "candidate"), recoveryString(recoveryObject(value), "verification_sha256")
	for _, item := range []struct{ candidate, sha, owner, code string }{
		{candidate, verificationSHA, "bad owner", "paper_candidate_request_invalid"},
		{"trial-r1/" + strings.Repeat("0", 32), verificationSHA, "fixture-independent-qa", "paper_candidate_directory_invalid"},
		{candidate, strings.Repeat("0", 64), "fixture-independent-qa", "paper_candidate_verification_invalid"},
	} {
		if _, err := d.FinalizeTrialCandidate(ctx, item.candidate, item.sha, item.owner); err == nil || PublicError(err, nil).Code != item.code {
			t.Fatalf("%+v: %v", item, err)
		}
	}
	if f.count("docker create --pull never --name aiql-trial-finalize-") != 0 {
		t.Fatalf("a refused finalize created a container: %v", f.calls)
	}
	runner.finalizeExit, runner.finalizeStdout = 5, string(recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "trial_qa_owner_mismatch", "message": "PRIVATE"}}))
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "someone-else"); err == nil || PublicError(err, nil).Code != "paper_candidate_finalize_failed" {
		t.Fatalf("failed finalize: %v", err)
	}
	release, nonce, _ := strings.Cut(candidate, "/")
	if recoveryExists(filepath.Join(d.candidates, release, nonce, "attestation", "finalized.json")) {
		t.Fatal("attestation written for a failed finalize")
	}
	runner.finalizeExit = 0
	directory := filepath.Join(d.candidates, release, nonce)
	// The finalize container must run the bound image.
	f.commandHook = func(text string) {
		if strings.HasPrefix(text, "docker inspect --format {{.Image}} aiql-trial-finalize-") {
			f.containerImages["aiql-trial-finalize-"+nonce[:12]] = f.other
		}
	}
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_image_mismatch" {
		t.Fatalf("finalize image: %v", err)
	}
	f.commandHook = nil
	// A verification record claiming Broker access is refused even under its
	// own hash; the release name must be a plain identifier.
	resultDir := filepath.Join(directory, "qa", "evidence", "native-trial", release, nonce)
	verificationPath := filepath.Join(resultDir, "verification.json")
	verificationRaw, _ := os.ReadFile(verificationPath)
	forged, _ := recoveryJSON(verificationRaw)
	forged["broker_access"] = true
	forgedRaw, _ := canonicalJSON(forged)
	if err := os.Chmod(resultDir, 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(verificationPath, 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(verificationPath, forgedRaw, 0o640); err != nil {
		t.Fatal(err)
	}
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, recoveryHash(forgedRaw), "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_verification_invalid" {
		t.Fatalf("broker access: %v", err)
	}
	if err := os.WriteFile(verificationPath, verificationRaw, 0o440); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(resultDir, 0o550); err != nil {
		t.Fatal(err)
	}
	if _, err := d.FinalizeTrialCandidate(ctx, "../"+strings.Repeat("0", 32), verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_request_invalid" {
		t.Fatalf("dotted release: %v", err)
	}
	// A request changed after the verification, a QA tree no longer frozen, a
	// finalize answer for another receipt or one claiming the host's decision
	// hash: each is refused and no attestation is written.
	requestRaw, _ := os.ReadFile(filepath.Join(directory, "request.json"))
	if err := os.Chmod(filepath.Join(directory, "request.json"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "request.json"), append(append([]byte{}, requestRaw...), ' '), 0o640); err != nil {
		t.Fatal(err)
	}
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_verification_invalid" {
		t.Fatalf("changed request: %v", err)
	}
	if err := os.WriteFile(filepath.Join(directory, "request.json"), requestRaw, 0o440); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(filepath.Join(directory, "qa"), 0o750); err != nil {
		t.Fatal(err)
	}
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_directory_invalid" {
		t.Fatalf("unfrozen QA tree: %v", err)
	}
	if err := os.Chmod(filepath.Join(directory, "qa"), 0o550); err != nil {
		t.Fatal(err)
	}
	// A QA tree with the frozen mode but the Runtime user as owner is not the
	// tree the host froze.
	f.chowns = append(f.chowns, chownRecord{path: filepath.Join(directory, "qa"), uid: runtimeImageUID, gid: runtimeImageUID})
	if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_directory_invalid" {
		t.Fatalf("QA tree owned by the Runtime user: %v", err)
	}
	f.chowns = append(f.chowns, chownRecord{path: filepath.Join(directory, "qa"), uid: 0, gid: runtimeImageUID})
	for _, twist := range []func(recoveryObject){
		func(data recoveryObject) { data["receipt_sha256"] = strings.Repeat("0", 64) },
		func(data recoveryObject) { data["qa_decision_sha256"] = strings.Repeat("0", 64) },
		func(data recoveryObject) { data["qa_decision"] = "workspace/qa/decisions/../escape.json" },
	} {
		runner.finalizeTwist = twist
		if _, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err == nil || PublicError(err, nil).Code != "paper_candidate_finalize_invalid" || recoveryExists(filepath.Join(directory, "attestation", "finalized.json")) {
			t.Fatalf("twisted finalize answer: %v", err)
		}
	}
	runner.finalizeTwist = nil
	// The receipt the failed finalize wrote is kept for the retry and reused;
	// what an unproven finalize left in its output trees is replaced.
	planted := filepath.Join(directory, "finalize-decisions", "planted.json")
	unfreeze(filepath.Join(directory, "finalize-decisions"))
	if err := os.WriteFile(planted, []byte("{}\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(filepath.Join(directory, "finalize-decisions"), 0o550); err != nil {
		t.Fatal(err)
	}
	if accepted, err := d.FinalizeTrialCandidate(ctx, candidate, verificationSHA, "fixture-independent-qa"); err != nil || accepted["status"] != "candidate_accepted" || recoveryExists(planted) {
		t.Fatalf("retry: %s %v planted=%v", recoveryCanonical(accepted), err, recoveryExists(planted))
	}
	assertPaperUntouched(t, f)
	f.assertNoPrivateOutput()
}
