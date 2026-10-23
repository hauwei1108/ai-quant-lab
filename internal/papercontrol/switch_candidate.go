package papercontrol

import (
	"bytes"
	"encoding/base64"
	"io/fs"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

var deploymentDataPath = regexp.MustCompile(`^workspace/research/cycles/[A-Za-z0-9_./-]+\.(json|yaml)$`)

func deploymentValidDataPath(path string) bool {
	return deploymentDataPath.MatchString(path) && filepath.ToSlash(filepath.Clean(path)) == path && !strings.Contains(path, "/../")
}
func (d *Deployment) configurationMounts(directory string) ([]deploymentMount, error) {
	raw, err := deploymentRead(filepath.Join(directory, "request.json"), 128*1024)
	if err != nil {
		return nil, err
	}
	request, err := recoveryJSON(raw)
	if err != nil {
		return nil, fail("paper_candidate_request_invalid")
	}
	contextValue := recoveryMap(request["runtime_context"])
	strategy, version := recoveryString(contextValue, "eligible_strategy_id"), recoveryString(contextValue, "eligible_strategy_version")
	if !deploymentStrategyID.MatchString(strategy) || !deploymentVersion.MatchString(version) {
		return nil, fail("paper_candidate_strategy_invalid")
	}
	admission := "workspace/validation/provisional-paper/" + strategy + "-" + version + ".json"
	qualification := recoveryMap(contextValue["qualification_reference"])
	if qualification["path"] != admission {
		return nil, fail("paper_candidate_admission_invalid")
	}
	assets, ok := request["strategy_assets"].([]any)
	if !ok || len(assets) != 5 {
		return nil, fail("paper_candidate_configuration_incomplete")
	}
	files := map[string][]byte{}
	for _, value := range assets {
		asset := recoveryMap(value)
		path := recoveryString(asset, "path")
		raw, err := base64.StdEncoding.Strict().DecodeString(recoveryString(asset, "content_base64"))
		if err != nil || len(raw) == 0 || len(raw) > 32768 || recoveryHash(raw) != asset["sha256"] || files[path] != nil {
			return nil, fail("paper_candidate_configuration_changed")
		}
		files[path] = raw
	}
	if recoveryHash(files[admission]) != qualification["sha256"] {
		return nil, fail("paper_candidate_admission_invalid")
	}
	admissionValue, err := recoveryJSON(files[admission])
	if err != nil {
		return nil, fail("paper_candidate_admission_invalid")
	}
	assessment := recoveryMap(admissionValue["assessment"])
	if assessment["strategy_id"] != strategy || assessment["version"] != version || !recoveryEqual(contextValue["paper_signal_config_reference"], assessment["paper_signal_config_reference"]) {
		return nil, fail("paper_candidate_admission_invalid")
	}
	expected := map[string]bool{"strategies/library/" + strategy + "/" + version + ".yaml": true, "strategies/state/" + strategy + "/" + version + ".json": true, admission: true}
	for _, reference := range []any{contextValue["paper_signal_config_reference"], assessment["data_contract_reference"]} {
		ref := recoveryMap(reference)
		path := recoveryString(ref, "path")
		if !deploymentValidDataPath(path) || files[path] == nil || recoveryHash(files[path]) != ref["sha256"] {
			return nil, fail("paper_candidate_research_reference_invalid")
		}
		expected[path] = true
	}
	if len(expected) != 5 {
		return nil, fail("paper_candidate_configuration_invalid")
	}
	paths := []string{}
	for path := range files {
		if !expected[path] {
			return nil, fail("paper_candidate_configuration_scope_invalid")
		}
		paths = append(paths, path)
	}
	sort.Strings(paths)
	mounts := []deploymentMount{}
	for _, path := range paths {
		raw := files[path]
		source := filepath.Join(directory, "assets", recoveryHash(raw)+".data")
		actual, err := deploymentRead(source, 32768)
		if err != nil || !bytes.Equal(actual, raw) {
			return nil, fail("paper_candidate_materialized_bytes_changed")
		}
		mounts = append(mounts, deploymentMount{source, "/opt/aiql/" + path})
	}
	return mounts, nil
}
func (d *Deployment) loadCandidate(directory string) (recoveryObject, error) {
	relative, err := filepath.Rel(d.candidates, directory)
	name := filepath.ToSlash(relative)
	if err != nil || !deploymentCandidatePattern.MatchString(name) {
		return nil, fail("paper_candidate_path_invalid")
	}
	if err = filepath.WalkDir(directory, func(path string, item fs.DirEntry, walkErr error) error {
		if walkErr != nil || item.Type()&fs.ModeSymlink != 0 {
			return fail("paper_candidate_symlink")
		}
		return nil
	}); err != nil {
		return nil, err
	}
	parts := strings.Split(name, "/")
	release, nonce := parts[0], parts[1]
	raw, err := deploymentRead(filepath.Join(directory, "request.json"), 128*1024)
	if err != nil {
		return nil, err
	}
	request, err := recoveryJSON(raw)
	if err != nil {
		return nil, err
	}
	contextValue := recoveryMap(request["runtime_context"])
	acceptedRaw, err := deploymentRead(filepath.Join(directory, "attestation/finalized.json"), 128*1024)
	if err != nil {
		return nil, err
	}
	accepted, err := recoveryJSON(acceptedRaw)
	if err != nil {
		return nil, err
	}
	receiptRaw, err := deploymentRead(filepath.Join(directory, "qa/evidence/native-trial", release, nonce, "receipt.json"), 128*1024)
	if err != nil {
		return nil, err
	}
	receipt, err := recoveryJSON(receiptRaw)
	if err != nil {
		return nil, err
	}
	if accepted["state"] != "candidate_verified" || accepted["release_id"] != release || accepted["timers_activated"] != false || accepted["receipt_sha256"] != recoveryHash(receiptRaw) || contextValue["operational_release_id"] != release || receipt["configuration_sha256"] != recoveryHash(raw) {
		return nil, fail("paper_candidate_acceptance_invalid")
	}
	active := recoveryMap(receipt["active_context"])
	canonical, err := deploymentRead(filepath.Join(directory, "runtime-control/contexts", release+".json"), 128*1024)
	if err != nil {
		return nil, err
	}
	canonicalContext, err := recoveryJSON(canonical)
	if err != nil || active["path"] != "workspace/automation/runtime-control/contexts/"+release+".json" || active["sha256"] != recoveryHash(canonical) || !recoveryEqual(canonicalContext, contextValue) || !recoveryEqual(recoveryMap(receipt["image"])["bound_digest"], contextValue["exact_image_digest"]) {
		return nil, fail("paper_candidate_context_changed")
	}
	if _, err = d.configurationMounts(directory); err != nil {
		return nil, err
	}
	decision := recoveryString(accepted, "qa_decision")
	if !strings.HasPrefix(decision, "workspace/qa/decisions/") || filepath.ToSlash(filepath.Clean(decision)) != decision || !trialDecisionBound(directory, accepted) {
		return nil, fail("paper_candidate_qa_decision_invalid")
	}
	// The receipt names the host's own verification record of this candidate.
	result := "workspace/qa/evidence/native-trial/" + release + "/" + nonce
	verificationRaw, err := deploymentRead(filepath.Join(directory, "qa/evidence/native-trial", release, nonce, "verification.json"), 128*1024)
	if err != nil {
		return nil, fail("paper_candidate_acceptance_invalid")
	}
	verification, err := recoveryJSON(verificationRaw)
	local := recoveryMap(receipt["local_verification"])
	if err != nil || local["path"] != result+"/verification.json" || local["sha256"] != recoveryHash(verificationRaw) || verification["candidate"] != name || verification["request_sha256"] != recoveryHash(raw) || verification["status"] != "candidate_verified" {
		return nil, fail("paper_candidate_acceptance_invalid")
	}
	return recoveryObject{"candidate": name, "request_sha256": recoveryHash(raw), "context": contextValue, "context_sha256": active["sha256"], "receipt": "workspace/qa/evidence/native-trial/" + release + "/" + nonce + "/receipt.json", "qa_decision": decision}, nil
}
func (d *Deployment) resolve(request recoveryObject) (recoveryObject, error) {
	imageRaw, err := deploymentRead(filepath.Join(d.deployments, "paper.current"), 4096)
	if err != nil {
		return nil, err
	}
	image := strings.TrimSpace(string(imageRaw))
	paths, err := filepath.Glob(filepath.Join(d.candidates, "*", "*", "attestation", "finalized.json"))
	if err != nil {
		return nil, err
	}
	sort.Strings(paths)
	var selected recoveryObject
	var signature string
	for _, path := range paths {
		directory := filepath.Dir(filepath.Dir(path))
		relative, _ := filepath.Rel(d.candidates, directory)
		if !deploymentCandidatePattern.MatchString(filepath.ToSlash(relative)) {
			continue
		}
		raw, err := deploymentRead(filepath.Join(directory, "request.json"), 128*1024)
		if err != nil {
			return nil, err
		}
		value, err := recoveryJSON(raw)
		if err != nil {
			return nil, err
		}
		c := recoveryMap(value["runtime_context"])
		if c["eligible_strategy_id"] != request["strategy_id"] || c["eligible_strategy_version"] != request["strategy_version"] || c["trial_date"] != request["trial_date"] || c["exact_image_digest"] != image {
			continue
		}
		target, err := d.loadCandidate(directory)
		if err != nil {
			return nil, err
		}
		mounts, err := d.configurationMounts(directory)
		if err != nil {
			return nil, err
		}
		identity := recoveryString(target, "context_sha256")
		for _, mount := range mounts {
			identity += "|" + mount.Target + "|" + filepath.Base(mount.Source)
		}
		if selected != nil && identity != signature {
			return nil, fail("paper_candidate_ambiguous")
		}
		if selected == nil {
			selected, signature = target, identity
		}
	}
	if selected == nil {
		return nil, fail("paper_candidate_not_verified")
	}
	return selected, nil
}
