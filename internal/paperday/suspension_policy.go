package paperday

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"regexp"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"gopkg.in/yaml.v3"
)

// SuspensionPolicyPointer names the active per-strategy auto-disable policy;
// the pointer binds the frozen policy file by SHA-256 like the validation
// policy pointer does.
const SuspensionPolicyPointer = "rules/active-strategy-suspension-policy.yaml"

var ErrSuspensionPolicyInvalid = errors.New("strategy suspension policy is invalid")

var suspensionSHAPattern = regexp.MustCompile(`^[a-f0-9]{64}$`)

type SuspensionBaseline struct {
	StrategyID          string  `yaml:"strategy_id" json:"strategy_id"`
	Version             string  `yaml:"version" json:"version"`
	RunID               string  `yaml:"run_id" json:"run_id"`
	ArtifactSHA256      string  `yaml:"artifact_sha256" json:"artifact_sha256"`
	RoundTrips          int     `yaml:"round_trips" json:"round_trips"`
	MaxDrawdownTWD      float64 `yaml:"max_drawdown_twd" json:"max_drawdown_twd"`
	LongestLosingStreak int     `yaml:"longest_losing_streak" json:"longest_losing_streak"`
}

type SuspensionPolicy struct {
	SchemaVersion int    `yaml:"strategy_suspension_policy_schema_version"`
	PolicyID      string `yaml:"policy_id"`
	Version       string `yaml:"version"`
	Status        string `yaml:"status"`
	Product       string `yaml:"product"`
	Session       string `yaml:"session"`
	Rules         struct {
		MaxDrawdown struct {
			Multiplier float64 `yaml:"baseline_multiplier"`
		} `yaml:"max_drawdown"`
		LosingStreak struct {
			Extra int `yaml:"extra_losses"`
		} `yaml:"losing_streak"`
	} `yaml:"rules"`
	SuspensionEffect string               `yaml:"suspension_effect"`
	Baselines        []SuspensionBaseline `yaml:"baselines"`
	SelectorEffect   string               `yaml:"selector_effect"`
	PaperEffect      string               `yaml:"paper_effect"`
	RiskEffect       string               `yaml:"risk_effect"`
	BrokerEffect     string               `yaml:"broker_effect"`
	LiveEffect       string               `yaml:"live_effect"`
	Path             string               `yaml:"-"`
	SHA256           string               `yaml:"-"`
}

// LoadSuspensionPolicy reads the pointer, proves the frozen policy file's
// SHA-256 and validates the fixed program; any doubt is an error and the
// caller then suspends nothing.
func LoadSuspensionPolicy(root string) (SuspensionPolicy, error) {
	pointerRaw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(SuspensionPolicyPointer)))
	if err != nil {
		return SuspensionPolicy{}, err
	}
	var pointer struct {
		Schema   int    `yaml:"selection_schema_version"`
		PolicyID string `yaml:"policy_id"`
		Version  string `yaml:"version"`
		Path     string `yaml:"path"`
		SHA256   string `yaml:"sha256"`
		Status   string `yaml:"status"`
	}
	if yaml.Unmarshal(pointerRaw, &pointer) != nil || pointer.Schema != 1 || pointer.Status != "active" || !suspensionSHAPattern.MatchString(pointer.SHA256) || filepath.IsAbs(pointer.Path) || filepath.ToSlash(filepath.Clean(pointer.Path)) != pointer.Path || filepath.Dir(pointer.Path) != "rules" {
		return SuspensionPolicy{}, ErrSuspensionPolicyInvalid
	}
	raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(pointer.Path)))
	if err != nil {
		return SuspensionPolicy{}, err
	}
	sum := sha256.Sum256(raw)
	policy := SuspensionPolicy{Path: pointer.Path, SHA256: hex.EncodeToString(sum[:])}
	if policy.SHA256 != pointer.SHA256 || yaml.Unmarshal(raw, &policy) != nil || !validSuspensionPolicy(policy) || policy.PolicyID != pointer.PolicyID || policy.Version != pointer.Version {
		return SuspensionPolicy{}, ErrSuspensionPolicyInvalid
	}
	return policy, nil
}

func validSuspensionPolicy(policy SuspensionPolicy) bool {
	if policy.SchemaVersion != 1 || policy.PolicyID == "" || policy.Version == "" || policy.Status != "frozen" || policy.Product != "TMF" || policy.Session != "day" || policy.SuspensionEffect != "roster_ineligible" {
		return false
	}
	if policy.Rules.MaxDrawdown.Multiplier < 1 || policy.Rules.LosingStreak.Extra < 0 {
		return false
	}
	if policy.SelectorEffect != "none" || policy.PaperEffect != "none" || policy.RiskEffect != "none" || policy.BrokerEffect != "none" || policy.LiveEffect != "none" {
		return false
	}
	seen := map[string]bool{}
	for _, baseline := range policy.Baselines {
		key := baseline.StrategyID + "@" + baseline.Version
		if baseline.StrategyID == "" || baseline.Version == "" || seen[key] || !regexp.MustCompile(`^bt-[a-f0-9]{20}$`).MatchString(baseline.RunID) || !suspensionSHAPattern.MatchString(baseline.ArtifactSHA256) || baseline.RoundTrips < 0 || baseline.MaxDrawdownTWD < 0 || baseline.LongestLosingStreak < 0 {
			return false
		}
		seen[key] = true
	}
	return true
}

// Baseline returns the frozen backtest numbers of one strategy version.
func (p SuspensionPolicy) Baseline(strategyID, version string) (SuspensionBaseline, bool) {
	for _, baseline := range p.Baselines {
		if baseline.StrategyID == strategyID && baseline.Version == version {
			return baseline, true
		}
	}
	return SuspensionBaseline{}, false
}

// SuspensionVerdict is the fixed comparison of one ledger with its baseline.
type SuspensionVerdict struct {
	Triggered     bool    `json:"triggered"`
	Rule          string  `json:"rule,omitempty"`
	Reason        string  `json:"reason,omitempty"`
	ObservedValue float64 `json:"observed_value,omitempty"`
	Threshold     float64 `json:"threshold,omitempty"`
	BaselineValue float64 `json:"baseline_value,omitempty"`
}

// Evaluate applies the two frozen rules in order; the first breach wins. A
// zero baseline drawdown or streak still yields a positive threshold only
// when the rule can be stated, otherwise that rule never fires.
func (p SuspensionPolicy) Evaluate(baseline SuspensionBaseline, ledger opsruntime.StrategyLedger) SuspensionVerdict {
	if ledger.Days == 0 {
		return SuspensionVerdict{}
	}
	if threshold := baseline.MaxDrawdownTWD * p.Rules.MaxDrawdown.Multiplier; threshold > 0 && ledger.MaxDrawdownTWD >= threshold {
		return SuspensionVerdict{Triggered: true, Rule: "max_drawdown", Reason: "max_drawdown_exceeded", ObservedValue: ledger.MaxDrawdownTWD, Threshold: threshold, BaselineValue: baseline.MaxDrawdownTWD}
	}
	if threshold := baseline.LongestLosingStreak + p.Rules.LosingStreak.Extra; threshold > 0 && ledger.ConsecutiveLosses >= threshold {
		return SuspensionVerdict{Triggered: true, Rule: "losing_streak", Reason: "losing_streak_exceeded", ObservedValue: float64(ledger.ConsecutiveLosses), Threshold: float64(threshold), BaselineValue: float64(baseline.LongestLosingStreak)}
	}
	return SuspensionVerdict{}
}
