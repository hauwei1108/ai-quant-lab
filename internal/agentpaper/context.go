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
	"slices"
	"strings"
	"time"

	"gopkg.in/yaml.v3"
)

var imageDigestPattern = regexp.MustCompile(`^[^[:space:]@]+@sha256:[0-9a-f]{64}$`)

const paperDayPlanPath = "workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml"

const paperTrialQueueContractPath = "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml"
const provisionalPaperRosterContractPath = "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml"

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
	SchemaVersion              int               `json:"trial_context_schema_version"`
	ContextID                  string            `json:"context_id"`
	Version                    string            `json:"version"`
	TaskID                     string            `json:"task_id"`
	Mode                       string            `json:"mode"`
	Status                     string            `json:"status"`
	Product                    string            `json:"product"`
	ExecutionSession           string            `json:"execution_session"`
	MaximumTotalContracts      int               `json:"maximum_total_contracts"`
	MaximumPlannedLossTWD      float64           `json:"maximum_planned_loss_twd"`
	EligibleStrategyID         string            `json:"eligible_strategy_id"`
	EligibleStrategyVersion    string            `json:"eligible_strategy_version"`
	EligibleStrategyStage      string            `json:"eligible_strategy_stage"`
	TrialDate                  string            `json:"trial_date"`
	NotBefore                  time.Time         `json:"not_before"`
	ExpiresAt                  time.Time         `json:"expires_at"`
	OperationalReleaseID       string            `json:"operational_release_id"`
	ExactImageDigest           string            `json:"exact_image_digest"`
	DecisionSHA256             string            `json:"decision_sha256"`
	QueueContractSHA256        string            `json:"queue_contract_sha256"`
	MarketEvidenceRoots        []string          `json:"market_evidence_roots"`
	PaperSignalConfigReference EvidenceReference `json:"paper_signal_config_reference"`
	QualificationReference     EvidenceReference `json:"qualification_reference"`
	Simulation                 bool              `json:"simulation"`
	LiveEffect                 string            `json:"live_effect"`
	AutomationInitialState     string            `json:"automation_initial_state"`
	roundTripCostsTWD          float64
}

// EvidenceReference binds a non-executable repository artifact by its exact
// path and content hash.  A Trial uses it for its frozen signal configuration;
// it is deliberately not a shell command or an arbitrary code reference.
type EvidenceReference struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// ExecutionContext is the small seam consumed by all Paper Runtime phases.
// It hides whether the Context is the existing fixed daily Paper or a disabled
// one-day Trial; callers only receive exact identity and validation behavior.
type ExecutionContext struct {
	daily      *DailyRuntimeContext
	strategies []DailyStrategy
	selected   *DailyStrategy
	fixed      *RuntimeContext
	trial      *TrialRuntimeContext
	rehearsal  bool
}

// ExecutionProfileKind is the caller-visible meaning of an already-validated
// Context. It does not expose the underlying Context schema to runtime phases.
type ExecutionProfileKind string

const (
	ExecutionProfileDaily ExecutionProfileKind = "daily_selection"
	ExecutionProfileFixed ExecutionProfileKind = "fixed_daily_paper"
	ExecutionProfileTrial ExecutionProfileKind = "single_day_trial"
)

func LoadExecutionContext(path, repositoryRoot, runningImageDigest string, now time.Time) (ExecutionContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	var kind struct {
		TrialSchemaVersion int `json:"trial_context_schema_version"`
		DailySchemaVersion int `json:"daily_context_schema_version"`
	}
	if json.Unmarshal(raw, &kind) != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if kind.DailySchemaVersion == 1 {
		return loadDailyContext(path, repositoryRoot, runningImageDigest, now, false)
	}
	if kind.TrialSchemaVersion == 1 {
		value, sha, loadErr := LoadTrialRuntimeContext(path, repositoryRoot, runningImageDigest, now)
		return ExecutionContext{trial: &value}, sha, loadErr
	}
	value, sha, loadErr := LoadRuntimeContext(path, repositoryRoot, runningImageDigest, now)
	return ExecutionContext{fixed: &value}, sha, loadErr
}

// LoadControlRehearsalContext is the only loader that accepts a future Trial
// Context for rehearsal or pre-open installation. The returned value cannot validate a
// decision and is used exclusively by the zero-transaction control smoke.
func LoadControlRehearsalContext(path, repositoryRoot, runningImageDigest string, now time.Time) (ExecutionContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	var kind struct {
		TrialSchemaVersion int    `json:"trial_context_schema_version"`
		DailySchemaVersion int    `json:"daily_context_schema_version"`
		Status             string `json:"status"`
	}
	if json.Unmarshal(raw, &kind) != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if kind.DailySchemaVersion == 1 {
		return loadDailyContext(path, repositoryRoot, runningImageDigest, now, true)
	}
	if kind.TrialSchemaVersion == 1 && kind.Status == "rehearsal" {
		value, sha, loadErr := LoadTrialRehearsalContext(path, repositoryRoot, runningImageDigest, now)
		return ExecutionContext{trial: &value, rehearsal: true}, sha, loadErr
	}
	if kind.TrialSchemaVersion == 1 {
		value, sha, loadErr := loadTrialRuntimeContext(path, repositoryRoot, runningImageDigest, now, false, true)
		return ExecutionContext{trial: &value, rehearsal: true}, sha, loadErr
	}
	return LoadExecutionContext(path, repositoryRoot, runningImageDigest, now)
}

func (c ExecutionContext) TaskID() string {
	if c.daily != nil && c.selected != nil {
		return c.dailyExecutionTaskID(*c.selected)
	}
	if c.daily != nil {
		return c.daily.TaskID
	}
	if c.trial != nil {
		return c.trial.TaskID
	}
	if c.fixed != nil {
		return c.fixed.TaskID
	}
	return ""
}
func (c ExecutionContext) ReleaseID() string {
	if c.daily != nil {
		return c.daily.OperationalReleaseID
	}
	if c.trial != nil {
		return c.trial.OperationalReleaseID
	}
	if c.fixed != nil {
		return c.fixed.OperationalReleaseID
	}
	return ""
}
func (c ExecutionContext) MaximumPlannedLossTWD() float64 {
	if c.selected != nil {
		return c.selected.MaximumPlannedLossTWD
	}
	if c.daily != nil {
		return c.daily.MaximumPlannedLossTWD
	}
	if c.trial != nil {
		return c.trial.MaximumPlannedLossTWD
	}
	if c.fixed != nil {
		return c.fixed.MaximumPlannedLossTWD
	}
	return 0
}
func (c ExecutionContext) RoundTripCostsTWD() float64 {
	if c.selected != nil {
		return c.selected.RoundTripCostsTWD
	}
	if c.trial != nil && c.trial.roundTripCostsTWD > 0 {
		return c.trial.roundTripCostsTWD
	}
	return 80
}
func (c ExecutionContext) StrategyID() string {
	if c.selected != nil {
		return c.selected.Strategy.ID
	}
	if c.trial != nil {
		return c.trial.EligibleStrategyID
	}
	if c.fixed != nil {
		return c.fixed.EligibleStrategyID
	}
	return ""
}
func (c ExecutionContext) StrategyVersion() string {
	if c.selected != nil {
		return c.selected.Strategy.Version
	}
	if c.trial != nil {
		return c.trial.EligibleStrategyVersion
	}
	if c.fixed != nil {
		return c.fixed.EligibleStrategyVersion
	}
	return ""
}
func (c ExecutionContext) StrategyStage() string {
	if c.selected != nil {
		return c.selected.Strategy.Stage
	}
	if c.trial != nil {
		return c.trial.EligibleStrategyStage
	}
	if c.fixed != nil {
		return "experimental_paper"
	}
	return ""
}
func (c ExecutionContext) MarketEvidenceRoots() []string {
	if c.daily != nil {
		return c.dailyRoots()
	}
	if c.trial != nil {
		return append([]string(nil), c.trial.MarketEvidenceRoots...)
	}
	return []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"}
}
func (c ExecutionContext) PaperSignalConfigReference() EvidenceReference {
	if c.selected != nil {
		return c.selected.SignalConfig
	}
	if c.trial != nil {
		return c.trial.PaperSignalConfigReference
	}
	return EvidenceReference{}
}
func (c ExecutionContext) IsTrial() bool     { return c.trial != nil }
func (c ExecutionContext) IsRehearsal() bool { return c.rehearsal }
func (c ExecutionContext) ProfileKind() ExecutionProfileKind {
	if c.daily != nil {
		return ExecutionProfileDaily
	}
	if c.trial != nil {
		return ExecutionProfileTrial
	}
	return ExecutionProfileFixed
}
func (c ExecutionContext) ExecutionSession() string {
	if c.daily != nil {
		return c.daily.ExecutionSession
	}
	if c.trial != nil {
		return c.trial.ExecutionSession
	}
	if c.fixed != nil {
		return c.fixed.ExecutionSession
	}
	return ""
}
func (c ExecutionContext) ValidateDecision(root, sha string, decision Decision, now time.Time) error {
	if c.rehearsal {
		return ErrSessionInvalid
	}
	if c.daily != nil {
		return c.validateDailyDecision(root, sha, decision, now)
	}
	if c.trial != nil {
		return ValidateTrialDecision(root, *c.trial, sha, decision, now)
	}
	if c.fixed != nil {
		if err := ValidateDecision(root, decision, now); err != nil {
			return err
		}
		return ValidateContextDecision(*c.fixed, sha, decision)
	}
	return ErrSessionInvalid
}

func LoadTrialRuntimeContext(path, repositoryRoot, runningImageDigest string, now time.Time) (TrialRuntimeContext, string, error) {
	return loadTrialRuntimeContext(path, repositoryRoot, runningImageDigest, now, false, false)
}

func LoadTrialRehearsalContext(path, repositoryRoot, runningImageDigest string, now time.Time) (TrialRuntimeContext, string, error) {
	return loadTrialRuntimeContext(path, repositoryRoot, runningImageDigest, now, true, false)
}

func loadTrialRuntimeContext(path, repositoryRoot, runningImageDigest string, now time.Time, rehearsal, setupOnly bool) (TrialRuntimeContext, string, error) {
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
	statusValid := value.Status == "active"
	timeValid := value.TrialDate == now.Format(time.DateOnly) && !now.Before(value.NotBefore) && now.Before(value.ExpiresAt)
	if rehearsal {
		statusValid = value.Status == "rehearsal"
		timeValid = now.Before(value.ExpiresAt)
	}
	if setupOnly {
		day, err := time.ParseInLocation(time.DateOnly, value.TrialDate, taipeiLocation())
		if err != nil {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
		start, end := day.Add(8*time.Hour), day.Add(15*time.Hour)
		timeValid = value.NotBefore.Equal(start) && value.ExpiresAt.Equal(end) &&
			(value.TrialDate == now.Format(time.DateOnly) && now.Before(start.Add(15*time.Minute)) ||
				value.TrialDate == now.AddDate(0, 0, 1).Format(time.DateOnly) && now.Hour() >= 14)
	}
	if value.SchemaVersion != 1 || value.ContextID != "qualified-single-day-paper-trial" || value.Version != "1.0.0" || !identifierPattern.MatchString(value.TaskID) || value.Mode != "paper" || !statusValid || value.Product != "TMF" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || value.MaximumPlannedLossTWD <= 0 || value.MaximumPlannedLossTWD > 6000 || !identifierPattern.MatchString(value.EligibleStrategyID) || !versionPattern.MatchString(value.EligibleStrategyVersion) || value.EligibleStrategyStage != "experimental_paper" && value.EligibleStrategyStage != "provisional_paper" || !validMarketEvidenceRoots(value.MarketEvidenceRoots) || !validEvidenceReference(value.PaperSignalConfigReference) || !validEvidenceReference(value.QualificationReference) || !value.Simulation || value.LiveEffect != "none" || value.AutomationInitialState != "PAUSED" || !validDate(value.TrialDate) || value.NotBefore.IsZero() || value.ExpiresAt.IsZero() || !timeValid || !value.NotBefore.Before(value.ExpiresAt) || !identifierPattern.MatchString(value.OperationalReleaseID) || !imageDigestPattern.MatchString(value.ExactImageDigest) || value.ExactImageDigest != runningImageDigest {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	qualifiedBindings := matchesRepositoryBinding(repositoryRoot, value.DecisionSHA256, []string{"workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md"}) && matchesRepositoryBinding(repositoryRoot, value.QueueContractSHA256, []string{paperTrialQueueContractPath})
	provisionalBindings := matchesRepositoryBinding(repositoryRoot, value.DecisionSHA256, []string{"workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md"}) && matchesRepositoryBinding(repositoryRoot, value.QueueContractSHA256, []string{provisionalPaperRosterContractPath})
	if !qualifiedBindings && !provisionalBindings {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	config, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(value.PaperSignalConfigReference.Path)))
	if readErr != nil || digest(config) != value.PaperSignalConfigReference.SHA256 {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	qualification, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(value.QualificationReference.Path)))
	if readErr != nil || digest(qualification) != value.QualificationReference.SHA256 {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	var qualificationValue struct {
		Decision         string `yaml:"decision"`
		StrategyID       string `yaml:"strategy_id"`
		StrategyVersion  string `yaml:"strategy_version"`
		RiskApproved     bool   `yaml:"risk_approved"`
		BrokerAuthorized bool   `yaml:"broker_authorized"`
		LiveEffect       string `yaml:"live_effect"`
		Assessment       struct {
			QualificationDecision      string            `yaml:"qualification_decision"`
			QualificationAuthority     bool              `yaml:"qualification_authority"`
			StrategyID                 string            `yaml:"strategy_id"`
			Version                    string            `yaml:"version"`
			Status                     string            `yaml:"status"`
			FrozenPlannedLossTWD       float64           `yaml:"frozen_planned_loss_twd"`
			DataContractReference      EvidenceReference `yaml:"data_contract_reference"`
			PaperSignalConfigReference EvidenceReference `yaml:"paper_signal_config_reference"`
		} `yaml:"assessment"`
	}
	if yaml.Unmarshal(qualification, &qualificationValue) != nil {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	qualified := qualificationValue.Decision == "eligible_for_experimental_paper" && qualificationValue.StrategyID == value.EligibleStrategyID && qualificationValue.StrategyVersion == value.EligibleStrategyVersion
	provisional := qualificationValue.Assessment.QualificationDecision == "eligible_for_provisional_paper_observation" && !qualificationValue.Assessment.QualificationAuthority && qualificationValue.Assessment.StrategyID == value.EligibleStrategyID && qualificationValue.Assessment.Version == value.EligibleStrategyVersion && (qualificationValue.Assessment.Status == "pending" || qualificationValue.Assessment.Status == "reserved_for_observation" || qualificationValue.Assessment.Status == "active_roster") && !qualificationValue.RiskApproved && !qualificationValue.BrokerAuthorized && qualificationValue.LiveEffect == "none"
	if !qualified && !provisional || qualified && (!qualifiedBindings || value.EligibleStrategyStage != "experimental_paper") || provisional && (!provisionalBindings || value.EligibleStrategyStage != "provisional_paper") {
		return TrialRuntimeContext{}, "", ErrSessionInvalid
	}
	if provisional {
		assessment := qualificationValue.Assessment
		if value.MaximumPlannedLossTWD > 4000 || value.MaximumPlannedLossTWD != assessment.FrozenPlannedLossTWD || value.PaperSignalConfigReference != assessment.PaperSignalConfigReference || !validEvidenceReference(assessment.DataContractReference) {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
		contract, readErr := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(assessment.DataContractReference.Path)))
		if readErr != nil || digest(contract) != assessment.DataContractReference.SHA256 {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
		var safety struct {
			StrategyID          string   `yaml:"strategy_id"`
			Version             string   `yaml:"version"`
			Product             string   `yaml:"product"`
			Session             string   `yaml:"session"`
			Status              string   `yaml:"status"`
			MarketEvidenceRoots []string `yaml:"market_evidence_roots"`
			Risk                struct {
				MaximumContracts      int     `yaml:"maximum_contracts"`
				ProtectiveStopPoints  float64 `yaml:"protective_stop_points"`
				StressCostBufferTWD   float64 `yaml:"stress_cost_buffer_twd"`
				MaximumPlannedLossTWD float64 `yaml:"maximum_planned_loss_twd"`
				AbsolutePaperCapTWD   float64 `yaml:"absolute_paper_cap_twd"`
				Simulation            bool    `yaml:"simulation"`
				LiveEffect            string  `yaml:"live_effect"`
			} `yaml:"risk"`
		}
		var signalConfig struct {
			ProtectiveStopPoints float64 `yaml:"protective_stop_points"`
		}
		if yaml.Unmarshal(contract, &safety) != nil || yaml.Unmarshal(config, &signalConfig) != nil || safety.StrategyID != value.EligibleStrategyID || safety.Version != value.EligibleStrategyVersion || safety.Product != "TMF" || safety.Session != "day" || safety.Status != "frozen" || !slices.Equal(safety.MarketEvidenceRoots, value.MarketEvidenceRoots) || safety.Risk.MaximumContracts != 1 || !finitePositive(safety.Risk.ProtectiveStopPoints) || safety.Risk.ProtectiveStopPoints != signalConfig.ProtectiveStopPoints || !finite(safety.Risk.StressCostBufferTWD) || safety.Risk.StressCostBufferTWD < 80 || safety.Risk.MaximumPlannedLossTWD != value.MaximumPlannedLossTWD || safety.Risk.AbsolutePaperCapTWD != 4000 || safety.Risk.ProtectiveStopPoints*10+safety.Risk.StressCostBufferTWD != value.MaximumPlannedLossTWD || !safety.Risk.Simulation || safety.Risk.LiveEffect != "none" {
			return TrialRuntimeContext{}, "", ErrSessionInvalid
		}
		value.roundTripCostsTWD = safety.Risk.StressCostBufferTWD
	}
	digestValue := sha256.Sum256(raw)
	return value, hex.EncodeToString(digestValue[:]), nil
}

func validEvidenceReference(value EvidenceReference) bool {
	clean := filepath.ToSlash(filepath.Clean(value.Path))
	return clean == value.Path && strings.HasPrefix(value.Path, "workspace/") && hashPattern.MatchString(value.SHA256)
}

func matchesRepositoryBinding(repositoryRoot, expected string, candidates []string) bool {
	if !hashPattern.MatchString(expected) {
		return false
	}
	for _, relative := range candidates {
		content, err := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(relative)))
		if err == nil && digest(content) == expected {
			return true
		}
	}
	return false
}

func validMarketEvidenceRoots(roots []string) bool {
	if len(roots) == 0 || len(roots) > 8 {
		return false
	}
	supported := map[string]bool{
		"workspace/data/market/finmind/TaiwanFuturesDaily/TMF":                                                          true,
		"workspace/data/market/finmind/TaiwanFuturesDaily/TX":                                                           true,
		"workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT": true,
		"workspace/data/market/finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING":       true,
		"workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL":                                       true,
		"workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN":                       true,
	}
	seen := map[string]bool{}
	for _, root := range roots {
		clean := filepath.ToSlash(filepath.Clean(root))
		if clean != root || !supported[root] || seen[root] {
			return false
		}
		seen[root] = true
	}
	return true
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
