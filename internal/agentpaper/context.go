package agentpaper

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
	"time"
)

var imageDigestPattern = regexp.MustCompile(`^[^[:space:]@]+@sha256:[0-9a-f]{64}$`)

const paperDayPlanPath = "workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml"

const paperTrialQueueContractPath = "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml"

type RuntimeContext struct {
	SchemaVersion             int       `json:"context_schema_version"`
	ContextID                 string    `json:"context_id"`
	Version                   string    `json:"version"`
	TaskID                    string    `json:"task_id"`
	Mode                      string    `json:"mode"`
	Status                    string    `json:"status"`
	Product                   string    `json:"product"`
	ExecutionSession          string    `json:"execution_session"`
	MaximumTotalContracts     int       `json:"maximum_total_contracts"`
	MaximumPlannedLossTWD     float64   `json:"maximum_planned_loss_twd"`
	EligibleStrategyID        string    `json:"eligible_strategy_id"`
	EligibleStrategyVersion   string    `json:"eligible_strategy_version"`
	MaximumSwitchesPerDay     int       `json:"maximum_switches_per_day"`
	NotBefore                 time.Time `json:"not_before"`
	ExpiresAt                 time.Time `json:"expires_at"`
	OperationalReleaseID      string    `json:"operational_release_id"`
	ExactImageDigest          string    `json:"exact_image_digest"`
	DecisionSHA256            string    `json:"decision_sha256"`
	PremarketDefinitionSHA256 string    `json:"premarket_definition_sha256"`
	IntradayDefinitionSHA256  string    `json:"intraday_definition_sha256"`
	DayPlanSHA256             string    `json:"day_plan_sha256"`
}

// TrialRuntimeContext is intentionally separate from the fixed daily Paper
// context. It binds one already-qualified strategy to exactly one future day;
// it does not authorize a scheduler, an order, or Live trading by itself.
type TrialRuntimeContext struct {
	SchemaVersion           int       `json:"trial_context_schema_version"`
	ContextID               string    `json:"context_id"`
	Version                 string    `json:"version"`
	Mode                    string    `json:"mode"`
	Status                  string    `json:"status"`
	Product                 string    `json:"product"`
	ExecutionSession        string    `json:"execution_session"`
	MaximumTotalContracts   int       `json:"maximum_total_contracts"`
	MaximumPlannedLossTWD   float64   `json:"maximum_planned_loss_twd"`
	EligibleStrategyID      string    `json:"eligible_strategy_id"`
	EligibleStrategyVersion string    `json:"eligible_strategy_version"`
	TrialDate               string    `json:"trial_date"`
	NotBefore               time.Time `json:"not_before"`
	ExpiresAt               time.Time `json:"expires_at"`
	OperationalReleaseID    string    `json:"operational_release_id"`
	ExactImageDigest        string    `json:"exact_image_digest"`
	DecisionSHA256          string    `json:"decision_sha256"`
	QueueContractSHA256     string    `json:"queue_contract_sha256"`
}

func LoadTrialRuntimeContext(path, repositoryRoot, runningImageDigest string, now time.Time) (TrialRuntimeContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 32*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var value TrialRuntimeContext
	if err = decoder.Decode(&value); err != nil {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	now = now.In(taipeiLocation())
	if value.SchemaVersion != 1 || value.ContextID != "qualified-single-day-paper-trial" || value.Version != "1.0.0" || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || value.MaximumPlannedLossTWD <= 0 || value.MaximumPlannedLossTWD > 6000 || !identifierPattern.MatchString(value.EligibleStrategyID) || !versionPattern.MatchString(value.EligibleStrategyVersion) || !validDate(value.TrialDate) || value.TrialDate != now.Format(time.DateOnly) || value.NotBefore.IsZero() || value.ExpiresAt.IsZero() || now.Before(value.NotBefore) || !now.Before(value.ExpiresAt) || !value.NotBefore.Before(value.ExpiresAt) || !identifierPattern.MatchString(value.OperationalReleaseID) || !imageDigestPattern.MatchString(value.ExactImageDigest) || value.ExactImageDigest != runningImageDigest {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	bindings := []struct{ relative, expected string }{{"workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md", value.DecisionSHA256}, {paperTrialQueueContractPath, value.QueueContractSHA256}}
	for _, binding := range bindings {
		if !hashPattern.MatchString(binding.expected) {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
		content, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(binding.relative)))
		if readErr != nil || digest(content) != binding.expected {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
	}
	digestValue := sha256.Sum256(raw)
	return value, hex.EncodeToString(digestValue[:]), nil
}

func LoadRuntimeContext(path, repositoryRoot, runningImageDigest string, now time.Time) (RuntimeContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 32*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return RuntimeContext{}, "", ErrSessionInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var contextValue RuntimeContext
	if err = decoder.Decode(&contextValue); err != nil {
		return RuntimeContext{}, "", ErrSessionInvalid
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return RuntimeContext{}, "", ErrSessionInvalid
	}
	now = now.In(taipeiLocation())
	if contextValue.SchemaVersion != 3 || contextValue.ContextID != "tmf-agent-paper-canary" || contextValue.Version != "1.3.0" || contextValue.TaskID != "tmf-agent-paper-canary-operational-release" || contextValue.Mode != "paper" || contextValue.Status != "active" || contextValue.Product != "TMF" || contextValue.ExecutionSession != "day" || contextValue.MaximumTotalContracts != 1 || contextValue.MaximumPlannedLossTWD != 4000 || contextValue.EligibleStrategyID != "tmf-foreign-options-agreement-only" || contextValue.EligibleStrategyVersion != "0.1.0" || contextValue.MaximumSwitchesPerDay != 0 || contextValue.NotBefore.IsZero() || contextValue.ExpiresAt.IsZero() || now.Before(contextValue.NotBefore) || !now.Before(contextValue.ExpiresAt) || !contextValue.NotBefore.Before(contextValue.ExpiresAt) || !identifierPattern.MatchString(contextValue.OperationalReleaseID) || !imageDigestPattern.MatchString(contextValue.ExactImageDigest) || contextValue.ExactImageDigest != runningImageDigest {
		return RuntimeContext{}, "", ErrSessionInvalid
	}
	bindings := []struct{ relative, expected string }{
		{"workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md", contextValue.DecisionSHA256},
		{"workspace/automation/definitions/agent-paper-premarket.yaml", contextValue.PremarketDefinitionSHA256},
		{"workspace/automation/definitions/agent-paper-intraday.yaml", contextValue.IntradayDefinitionSHA256},
		{paperDayPlanPath, contextValue.DayPlanSHA256},
	}
	for _, binding := range bindings {
		if !hashPattern.MatchString(binding.expected) {
			return RuntimeContext{}, "", ErrSessionInvalid
		}
		content, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(binding.relative)))
		if readErr != nil || digest(content) != binding.expected {
			return RuntimeContext{}, "", ErrSessionInvalid
		}
	}
	value := sha256.Sum256(raw)
	return contextValue, hex.EncodeToString(value[:]), nil
}

// ValidateContextDecision narrows generic Paper-eligible decisions to the one
// strategy version and zero-switch scope approved for this canary.
func ValidateContextDecision(contextValue RuntimeContext, contextSHA string, decision Decision) error {
	if contextValue.MaximumSwitchesPerDay != 0 {
		return ErrSessionInvalid
	}
	if requiresStrategy(decision.Action) && (decision.Strategy.ID != contextValue.EligibleStrategyID || decision.Strategy.Version != contextValue.EligibleStrategyVersion) {
		return ErrSessionInvalid
	}
	if !hashPattern.MatchString(contextSHA) || decision.Binding.OperationalReleaseID != contextValue.OperationalReleaseID || decision.Binding.TaskContextSHA256 != contextSHA || !hashPattern.MatchString(decision.Binding.InputSnapshotSHA256) {
		return ErrSessionInvalid
	}
	return nil
}
