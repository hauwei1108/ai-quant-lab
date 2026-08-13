package diagnosticpaper

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const (
	diagnosticDecisionPath   = "workspace/decisions/2026-08-13-unattended-one-time-aws-diagnostic-paper-cycle.md"
	diagnosticDefinitionPath = "workspace/automation/definitions/one-time-aws-diagnostic-paper.yaml"
)

var imageDigestPattern = regexp.MustCompile(`^[^[:space:]@]+@sha256:[0-9a-f]{64}$`)
var diagnosticIdentifierPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$`)

// TaskContext is written only by the later human-approved activation step. A
// deployed binary and an installed timer do not carry Paper authority by
// themselves.
type TaskContext struct {
	SchemaVersion         int    `json:"context_schema_version"`
	ContextID             string `json:"context_id"`
	Version               string `json:"version"`
	TaskID                string `json:"task_id"`
	Mode                  string `json:"mode"`
	Status                string `json:"status"`
	Product               string `json:"product"`
	Contract              string `json:"contract"`
	ExecutionSession      string `json:"execution_session"`
	MaximumTotalContracts int    `json:"maximum_total_contracts"`
	NotBefore             string `json:"not_before"`
	ExpiresAt             string `json:"expires_at"`
	DecisionSHA256        string `json:"decision_sha256"`
	DefinitionSHA256      string `json:"definition_sha256"`
	OperationalReleaseID  string `json:"operational_release_id"`
	ExactImageDigest      string `json:"exact_image_digest"`
	StartLedgerSHA256     string `json:"start_ledger_sha256"`
	StartLedgerPath       string `json:"start_ledger_path"`
	AutomationGateSHA256  string `json:"automation_gate_sha256"`
	AutomationGatePath    string `json:"automation_gate_path"`
	ControlPlaneSHA256    string `json:"control_plane_confirmation_sha256"`
	ControlPlanePath      string `json:"control_plane_confirmation_path"`
}

func LoadTaskContext(path, repositoryRoot, runningImageDigest string, now time.Time) (TaskContext, string, error) {
	if strings.TrimSpace(path) == "" || strings.TrimSpace(repositoryRoot) == "" || now.IsZero() {
		return TaskContext{}, "", ErrInvalidRequest
	}
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 32<<10 {
		return TaskContext{}, "", ErrInvalidRequest
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var value TaskContext
	if err = decoder.Decode(&value); err != nil {
		return TaskContext{}, "", ErrInvalidRequest
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return TaskContext{}, "", ErrInvalidRequest
	}
	notBefore, beforeErr := time.Parse(time.RFC3339, value.NotBefore)
	expiresAt, expiryErr := time.Parse(time.RFC3339, value.ExpiresAt)
	if beforeErr != nil || expiryErr != nil || now.Before(notBefore) || !now.Before(expiresAt) || !notBefore.Before(expiresAt) {
		return TaskContext{}, "", ErrInvalidRequest
	}
	if value.SchemaVersion != 1 || value.ContextID != "one-time-aws-diagnostic-paper" || value.Version != "1.0.0" || value.TaskID != "diagnostic-paper-activation" || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || value.Contract != "TMFR1" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || !diagnosticIdentifierPattern.MatchString(value.OperationalReleaseID) || !imageDigestPattern.MatchString(value.ExactImageDigest) || value.ExactImageDigest != runningImageDigest || !sha256Pattern.MatchString(value.StartLedgerSHA256) || !sha256Pattern.MatchString(value.AutomationGateSHA256) || !sha256Pattern.MatchString(value.ControlPlaneSHA256) {
		return TaskContext{}, "", ErrInvalidRequest
	}
	decisionHash, err := fileSHA256(filepath.Join(repositoryRoot, filepath.FromSlash(diagnosticDecisionPath)))
	if err != nil || decisionHash != value.DecisionSHA256 {
		return TaskContext{}, "", ErrInvalidRequest
	}
	definitionHash, err := fileSHA256(filepath.Join(repositoryRoot, filepath.FromSlash(diagnosticDefinitionPath)))
	if err != nil || definitionHash != value.DefinitionSHA256 {
		return TaskContext{}, "", ErrInvalidRequest
	}
	if err = verifyActivationEvidence(repositoryRoot, value, now); err != nil {
		return TaskContext{}, "", ErrInvalidRequest
	}
	digest := sha256.Sum256(raw)
	return value, hex.EncodeToString(digest[:]), nil
}

func verifyActivationEvidence(repositoryRoot string, value TaskContext, now time.Time) error {
	startRaw, err := boundedRepositoryArtifact(repositoryRoot, value.StartLedgerPath, value.StartLedgerSHA256)
	if err != nil {
		return err
	}
	gateRaw, err := boundedRepositoryArtifact(repositoryRoot, value.AutomationGatePath, value.AutomationGateSHA256)
	if err != nil {
		return err
	}
	controlRaw, err := boundedRepositoryArtifact(repositoryRoot, value.ControlPlanePath, value.ControlPlaneSHA256)
	if err != nil {
		return err
	}
	var start, gate, control map[string]any
	if json.Unmarshal(startRaw, &start) != nil || json.Unmarshal(gateRaw, &gate) != nil || json.Unmarshal(controlRaw, &control) != nil {
		return ErrInvalidRequest
	}
	cycle := now.Format(time.DateOnly)
	const scheduleID = "one-time-aws-diagnostic-paper"
	if start["automation_run_ledger_schema_version"] != float64(1) || start["phase"] != "start" || start["cycle"] != cycle || start["schedule_id"] != scheduleID || start["automation_id"] != scheduleID || start["within_start_deadline"] != true || start["new_risk_permitted"] != false {
		return ErrInvalidRequest
	}
	startRef, ok := gate["start_record"].(map[string]any)
	controlRef, controlRefOK := gate["control_plane_record"].(map[string]any)
	checks, checksOK := gate["checks"].([]any)
	if gate["automation_run_ledger_schema_version"] != float64(1) || gate["phase"] != "gate" || gate["cycle"] != cycle || gate["schedule_id"] != scheduleID || gate["automation_id"] != scheduleID || gate["new_risk_requested"] != true || gate["new_risk_permitted"] != true || gate["control_plane_status"] != "verified_active" || !ok || startRef["sha256"] != value.StartLedgerSHA256 || !controlRefOK || controlRef["sha256"] != value.ControlPlaneSHA256 || !checksOK || !allChecksPassed(checks) {
		return ErrInvalidRequest
	}
	createdAt, err := time.Parse(time.RFC3339, stringField(control, "created_at"))
	if err != nil || createdAt.After(now) || now.Sub(createdAt) > 5*time.Minute || control["automation_control_plane_confirmation_schema_version"] != float64(1) || control["automation_id"] != scheduleID || control["expected_status"] != "ACTIVE" || control["official_update_result"] != "succeeded" || control["paper_transition_verified"] != true || control["scheduler_execution_verified"] != false || control["live_acceptable"] != false {
		return ErrInvalidRequest
	}
	return nil
}

func boundedRepositoryArtifact(repositoryRoot, relativePath, expectedSHA string) ([]byte, error) {
	if strings.TrimSpace(relativePath) == "" || filepath.IsAbs(relativePath) || !sha256Pattern.MatchString(expectedSHA) {
		return nil, ErrInvalidRequest
	}
	root, err := filepath.Abs(repositoryRoot)
	if err != nil {
		return nil, err
	}
	path, err := filepath.Abs(filepath.Join(root, filepath.FromSlash(relativePath)))
	if err != nil {
		return nil, err
	}
	workspaceRoot := filepath.Join(root, "workspace", "automation") + string(filepath.Separator)
	if !strings.HasPrefix(path, workspaceRoot) {
		return nil, ErrInvalidRequest
	}
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 128<<10 {
		return nil, ErrInvalidRequest
	}
	digest := sha256.Sum256(raw)
	if hex.EncodeToString(digest[:]) != expectedSHA {
		return nil, ErrInvalidRequest
	}
	return raw, nil
}

func allChecksPassed(checks []any) bool {
	if len(checks) == 0 {
		return false
	}
	for _, raw := range checks {
		check, ok := raw.(map[string]any)
		if !ok || check["passed"] != true {
			return false
		}
	}
	return true
}

func stringField(value map[string]any, key string) string {
	text, _ := value[key].(string)
	return text
}

func fileSHA256(path string) (string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	digest := sha256.Sum256(raw)
	return hex.EncodeToString(digest[:]), nil
}
