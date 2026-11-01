package agentpaperexecution

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

var portfolioImagePattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

// PortfolioProgramContext is the single active Paper binding for the shared
// portfolio runtime. Strategy contexts remain separately versioned so Risk can
// retain the exact strategy identity while Broker execution has one stable
// owner across day, night, and multi-day jobs.
type PortfolioProgramContext struct {
	SchemaVersion        int                    `json:"portfolio_program_context_schema_version"`
	ContextID            string                 `json:"context_id"`
	Version              string                 `json:"version"`
	TaskID               string                 `json:"task_id"`
	Mode                 string                 `json:"mode"`
	Status               string                 `json:"status"`
	Product              string                 `json:"product"`
	OperationalReleaseID string                 `json:"operational_release_id"`
	ExactImageDigest     string                 `json:"exact_image_digest"`
	NotBefore            time.Time              `json:"not_before"`
	ExpiresAt            time.Time              `json:"expires_at"`
	StrategyContexts     []PortfolioEvidenceRef `json:"strategy_contexts"`
	// The account limits come only from the Owner's versioned Decision, bound
	// by its SHA-256; the Runtime refuses a program whose file differs.
	MaximumDayContracts        int                  `json:"maximum_day_contracts"`
	MaximumMultiDayContracts   int                  `json:"maximum_multi_day_contracts,omitempty"`
	MaximumAccountContracts    int                  `json:"maximum_account_contracts"`
	MaximumTotalPlannedLossTWD int64                `json:"maximum_total_planned_loss_twd"`
	LimitsDecision             PortfolioEvidenceRef `json:"limits_decision"`
	Simulation                 bool                 `json:"simulation"`
	BrokerOrders               bool                 `json:"broker_orders"`
	AutomationInitialState     string               `json:"automation_initial_state"`
	LiveEffect                 string               `json:"live_effect"`
	path                       string
	sha256                     string
	strategies                 map[string]PortfolioRuntimeContext
	slots                      map[string]int
	riskReducingOnly           bool
}

func (c PortfolioProgramContext) SHA256() string { return c.sha256 }

// Limits are the Decision-bound account limits every Risk request carries.
func (c PortfolioProgramContext) Limits() multidaypaper.PortfolioLimits {
	return multidaypaper.PortfolioLimits{MaximumDayContracts: c.MaximumDayContracts, MaximumMultiDayContracts: c.MaximumMultiDayContracts, MaximumAccountContracts: c.MaximumAccountContracts, MaximumPlannedLossTWD: c.MaximumTotalPlannedLossTWD}
}

// Slot is a strategy's 1-based position in the program. It names that
// strategy's day-lane order identities for the whole Release.
func (c PortfolioProgramContext) Slot(strategyID, version string) (int, bool) {
	slot, ok := c.slots[strategyID+"@"+version]
	return slot, ok
}

func (c PortfolioProgramContext) RiskReducingOnly() bool { return c.riskReducingOnly }

func (c PortfolioProgramContext) StrategyKeys() map[string]bool {
	keys := make(map[string]bool, len(c.strategies))
	for key := range c.strategies {
		keys[key] = true
	}
	return keys
}

func (c PortfolioProgramContext) Strategy(strategyID, version string) (PortfolioRuntimeContext, bool) {
	value, ok := c.strategies[strategyID+"@"+version]
	return value, ok
}

func (c PortfolioProgramContext) OwnsTask(taskID string) bool {
	for _, strategy := range c.strategies {
		if strategy.TaskID == taskID {
			return true
		}
	}
	return false
}

func LoadActivePortfolioProgramContext(path, repositoryRoot, runningImageDigest string, now time.Time) (PortfolioProgramContext, error) {
	return loadPortfolioProgramContext(path, repositoryRoot, runningImageDigest, now, false)
}

// LoadPortfolioProgramForRiskReduction retains every binding check except the
// upper lease deadline. Expiry stops new risk, not closure of an owned lot.
// Callers must use the resulting scope to construct a close-only Broker.
func LoadPortfolioProgramForRiskReduction(path, repositoryRoot, runningImageDigest string, now time.Time) (PortfolioProgramContext, error) {
	return loadPortfolioProgramContext(path, repositoryRoot, runningImageDigest, now, true)
}

func loadPortfolioProgramContext(path, repositoryRoot, runningImageDigest string, now time.Time, riskReducingOnly bool) (PortfolioProgramContext, error) {
	root, rootErr := filepath.Abs(repositoryRoot)
	target, targetErr := filepath.Abs(path)
	relative, relErr := filepath.Rel(root, target)
	cleanRelative := filepath.ToSlash(relative)
	if rootErr != nil || targetErr != nil || relErr != nil || !strings.HasPrefix(cleanRelative, "workspace/automation/runtime-control/contexts/") || strings.HasPrefix(cleanRelative, "../") {
		return PortfolioProgramContext{}, ErrInvalidRequest
	}
	raw, err := readStrictPortfolioJSON(path, 64*1024)
	if err != nil {
		return PortfolioProgramContext{}, ErrInvalidRequest
	}
	var value PortfolioProgramContext
	if decodeStrictPortfolioJSON(raw, &value) != nil || value.SchemaVersion != 1 || value.ContextID != "tmf-portfolio-program" || value.Version != "1.1.0" || value.Limits().Validate() != nil || value.MaximumDayContracts == 0 || value.MaximumAccountContracts == 0 || value.MaximumTotalPlannedLossTWD == 0 || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || !portfolioIdentifierPattern.MatchString(value.TaskID) || !portfolioIdentifierPattern.MatchString(value.OperationalReleaseID) || !portfolioImagePattern.MatchString(value.ExactImageDigest) || value.ExactImageDigest != runningImageDigest || now.IsZero() || value.NotBefore.IsZero() || value.ExpiresAt.IsZero() || now.Before(value.NotBefore) || !riskReducingOnly && !now.Before(value.ExpiresAt) || !value.NotBefore.Before(value.ExpiresAt) || len(value.StrategyContexts) == 0 || len(value.StrategyContexts) > multidaypaper.MaximumProgramStrategies || !value.Simulation || !value.BrokerOrders || value.AutomationInitialState != "ACTIVE" || value.LiveEffect != "none" {
		return PortfolioProgramContext{}, ErrInvalidRequest
	}
	decisionPath := filepath.ToSlash(filepath.Clean(value.LimitsDecision.Path))
	if decisionPath != value.LimitsDecision.Path || !strings.HasPrefix(decisionPath, "workspace/decisions/") || !strings.HasSuffix(decisionPath, ".md") || !sha256Pattern.MatchString(value.LimitsDecision.SHA256) {
		return PortfolioProgramContext{}, ErrInvalidRequest
	}
	if decisionRaw, readErr := os.ReadFile(filepath.Join(root, filepath.FromSlash(decisionPath))); readErr != nil || digestPortfolioBytes(decisionRaw) != value.LimitsDecision.SHA256 {
		return PortfolioProgramContext{}, ErrInvalidRequest
	}
	value.strategies = make(map[string]PortfolioRuntimeContext, len(value.StrategyContexts))
	value.slots = make(map[string]int, len(value.StrategyContexts))
	seenPaths := make(map[string]bool, len(value.StrategyContexts))
	for _, reference := range value.StrategyContexts {
		clean := filepath.ToSlash(filepath.Clean(reference.Path))
		if clean != reference.Path || !strings.HasPrefix(clean, "workspace/automation/runtime-control/contexts/") || !sha256Pattern.MatchString(reference.SHA256) || seenPaths[clean] {
			return PortfolioProgramContext{}, ErrInvalidRequest
		}
		contextPath := filepath.Join(root, filepath.FromSlash(clean))
		contextRaw, readErr := os.ReadFile(contextPath)
		if readErr != nil || digestPortfolioBytes(contextRaw) != reference.SHA256 {
			return PortfolioProgramContext{}, ErrInvalidRequest
		}
		strategy, loadErr := LoadActivePortfolioRuntimeContext(contextPath, root)
		key := strategy.StrategyID + "@" + strategy.StrategyVersion
		if loadErr != nil || strategy.OperationalReleaseID != value.OperationalReleaseID || value.strategies[key].StrategyID != "" {
			return PortfolioProgramContext{}, ErrInvalidRequest
		}
		seenPaths[clean] = true
		value.strategies[key] = strategy
		value.slots[key] = len(value.slots) + 1
	}
	value.path, value.sha256 = path, digestPortfolioBytes(raw)
	value.riskReducingOnly = riskReducingOnly
	return value, nil
}

func LoadPortfolioSignalForProgram(path string, program PortfolioProgramContext, now time.Time) (PortfolioRuntimeContext, PortfolioSignal, error) {
	if program.riskReducingOnly {
		return PortfolioRuntimeContext{}, PortfolioSignal{}, ErrInvalidRequest
	}
	raw, err := readStrictPortfolioJSON(path, 32*1024)
	if err != nil {
		return PortfolioRuntimeContext{}, PortfolioSignal{}, ErrInvalidRequest
	}
	var identity struct {
		StrategyID      string `json:"strategy_id"`
		StrategyVersion string `json:"strategy_version"`
	}
	if json.Unmarshal(raw, &identity) != nil {
		return PortfolioRuntimeContext{}, PortfolioSignal{}, ErrInvalidRequest
	}
	strategy, ok := program.Strategy(identity.StrategyID, identity.StrategyVersion)
	if !ok {
		return PortfolioRuntimeContext{}, PortfolioSignal{}, ErrInvalidRequest
	}
	signal, err := LoadPortfolioSignal(path, strategy, now)
	return strategy, signal, err
}
