package agentpaper

import (
	"encoding/json"
	"os"
	"path/filepath"

	"gopkg.in/yaml.v3"
)

// ValidateProvisionalDailyAdmission admits a frozen research candidate to its
// first Paper observation. Completed fills remain observations, not prerequisites.
// It does not grant Risk, Broker, order, or Live authority.
func ValidateProvisionalDailyAdmission(root string, profile DailyStrategy) error {
	if profile.Strategy.Stage != "provisional_paper" || validateDailyFrozenProfile(root, profile) != nil {
		return ErrSessionInvalid
	}
	raw, err := os.ReadFile(filepath.Join(root, "strategies", "state", profile.Strategy.ID, profile.Strategy.Version+".json"))
	if err != nil {
		return err
	}
	var state struct {
		Admission EvidenceReference `json:"provisional_paper_admission"`
	}
	if json.Unmarshal(raw, &state) != nil {
		return ErrSessionInvalid
	}
	raw, err = readFrozenReference(root, state.Admission)
	if err != nil {
		return err
	}
	// The frozen rerun ran in the Development environment: since 2026-10-22 the
	// Paper host's (development, the Tool's own status and exit code); before,
	// the AWS one (aws_development, the SSM command's status and response code),
	// whose frozen evidence stays valid. Each kind names its own reference and
	// carries only its own run fields.
	var admission struct {
		Assessment struct {
			Environment   string             `json:"evidence_environment"`
			DataIntegrity bool               `json:"data_integrity_passed"`
			RoundTrips    *int               `json:"complete_round_trips"`
			Development   *EvidenceReference `json:"development_evidence_reference"`
			AWS           *EvidenceReference `json:"aws_development_evidence_reference"`
		} `json:"assessment"`
	}
	if json.Unmarshal(raw, &admission) != nil || !admission.Assessment.DataIntegrity || admission.Assessment.RoundTrips == nil || *admission.Assessment.RoundTrips < 0 {
		return ErrSessionInvalid
	}
	environment := admission.Assessment.Environment
	var reference *EvidenceReference
	switch {
	case environment == "development" && admission.Assessment.Development != nil && admission.Assessment.AWS == nil:
		reference = admission.Assessment.Development
	case environment == "aws_development" && admission.Assessment.AWS != nil && admission.Assessment.Development == nil:
		reference = admission.Assessment.AWS
	default:
		return ErrSessionInvalid
	}
	raw, err = readFrozenReference(root, *reference)
	if err != nil {
		return err
	}
	type run struct {
		ID        string  `yaml:"run_id"`
		SHA256    string  `yaml:"artifact_sha256"`
		Status    *string `yaml:"run_status"`
		Exit      *int    `yaml:"exit_code"`
		SSMStatus *string `yaml:"ssm_status"`
		SSMExit   *int    `yaml:"ssm_response_code"`
	}
	var evidence struct {
		Environment string `yaml:"environment"`
		Subject     struct {
			Version       string `yaml:"version"`
			Product       string `yaml:"product"`
			Hypothesis    string `yaml:"hypothesis"`
			HypothesisSHA string `yaml:"hypothesis_sha256"`
		} `yaml:"frozen_subject"`
		Baseline run `yaml:"baseline"`
		Stress   run `yaml:"stress"`
	}
	if yaml.Unmarshal(raw, &evidence) != nil || evidence.Environment != environment || evidence.Subject.Version != profile.Strategy.Version || evidence.Subject.Product != "TMF" {
		return ErrSessionInvalid
	}
	definitionRaw, err := os.ReadFile(filepath.Join(root, "strategies", "library", profile.Strategy.ID, profile.Strategy.Version+".yaml"))
	if err != nil {
		return err
	}
	var definition struct {
		Candidate struct {
			EngineID string `yaml:"engine_id"`
			Market   struct {
				Product string `yaml:"product"`
				Session string `yaml:"session"`
			} `yaml:"market"`
			Lineage struct {
				ID          string `yaml:"hypothesis_id"`
				Fingerprint string `yaml:"hypothesis_fingerprint"`
			} `yaml:"research_lineage"`
		} `yaml:"candidate"`
	}
	if yaml.Unmarshal(definitionRaw, &definition) != nil || definition.Candidate.Lineage.ID == "" || definition.Candidate.Lineage.Fingerprint != evidence.Subject.HypothesisSHA {
		return ErrSessionInvalid
	}
	hypothesisRaw, err := readFrozenReference(root, EvidenceReference{Path: evidence.Subject.Hypothesis, SHA256: evidence.Subject.HypothesisSHA})
	if err != nil {
		return err
	}
	var hypothesis struct {
		ID       string `yaml:"hypothesis_id"`
		Version  string `yaml:"version"`
		EngineID string `yaml:"engine_id"`
		Market   struct {
			Product string `yaml:"product"`
			Session string `yaml:"session"`
		} `yaml:"market"`
	}
	if yaml.Unmarshal(hypothesisRaw, &hypothesis) != nil || hypothesis.ID != definition.Candidate.Lineage.ID || hypothesis.Version != profile.Strategy.Version {
		return ErrSessionInvalid
	}
	signalRaw, err := readFrozenReference(root, profile.SignalConfig)
	if err != nil {
		return err
	}
	var signal struct {
		EngineID string `yaml:"engine_id"`
		Product  string `yaml:"product"`
		Session  string `yaml:"session"`
		Status   string `yaml:"status"`
	}
	if yaml.Unmarshal(signalRaw, &signal) != nil || signal.Status != "frozen" || signal.Product != "TMF" || signal.Session != "day" || hypothesis.Market.Product != "TMF" || hypothesis.Market.Session != "day" || definition.Candidate.Market.Product != "TMF" || definition.Candidate.Market.Session != "day" || signal.EngineID == "" || signal.EngineID != definition.Candidate.EngineID || signal.EngineID != hypothesis.EngineID {
		return ErrSessionInvalid
	}
	for _, result := range []run{evidence.Baseline, evidence.Stress} {
		if !identifierPattern.MatchString(result.ID) || !hashPattern.MatchString(result.SHA256) || !developmentRunSucceeded(environment, result.Status, result.Exit, result.SSMStatus, result.SSMExit) {
			return ErrSessionInvalid
		}
	}
	return nil
}

// developmentRunSucceeded accepts a frozen run only with its own kind's fields:
// the host Tool's completed status and exit code 0 for development, the SSM
// command's Success and response code 0 for aws_development.
func developmentRunSucceeded(environment string, status *string, exit *int, ssmStatus *string, ssmExit *int) bool {
	switch environment {
	case "development":
		return status != nil && *status == "completed" && exit != nil && *exit == 0 && ssmStatus == nil && ssmExit == nil
	case "aws_development":
		return ssmStatus != nil && *ssmStatus == "Success" && ssmExit != nil && *ssmExit == 0 && status == nil && exit == nil
	}
	return false
}
