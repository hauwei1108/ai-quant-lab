package agentpaper

import (
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

var imageDigestPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

const provisionalPaperRosterContractPath = "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml"

// EvidenceReference binds a non-executable repository artifact by its exact
// path and content hash.  A roster strategy uses it for its frozen signal
// configuration; it is deliberately not a shell command or an arbitrary code reference.
type EvidenceReference struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// ExecutionContext is the small seam consumed by all Paper Runtime phases.
// Callers only receive exact identity and validation behavior.
type ExecutionContext struct {
	daily         *DailyRuntimeContext
	strategies    []DailyStrategy
	multiDayRoots []string
	selected      *DailyStrategy
	rehearsal     bool
}

// ExecutionProfileKind is the caller-visible meaning of an already-validated
// Context. It does not expose the underlying Context schema to runtime phases.
type ExecutionProfileKind string

const (
	ExecutionProfileDaily ExecutionProfileKind = "daily_selection"
)

func LoadExecutionContext(path, repositoryRoot, runningImageDigest string, now time.Time) (ExecutionContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	var kind struct {
		DailySchemaVersion int `json:"daily_context_schema_version"`
	}
	if json.Unmarshal(raw, &kind) != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if kind.DailySchemaVersion == 1 {
		return loadDailyContext(path, repositoryRoot, runningImageDigest, now, false)
	}
	// Only the daily selection lane exists; anything else, including a
	// retired single-day Trial Context, is not an executable Context.
	return ExecutionContext{}, "", ErrSessionInvalid
}

// LoadControlRehearsalContext is the only loader that accepts a daily Context
// for rehearsal or pre-open installation. The returned value cannot validate a
// decision and is used exclusively by the zero-transaction control smoke.
func LoadControlRehearsalContext(path, repositoryRoot, runningImageDigest string, now time.Time) (ExecutionContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	var kind struct {
		DailySchemaVersion int `json:"daily_context_schema_version"`
	}
	if json.Unmarshal(raw, &kind) != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if kind.DailySchemaVersion == 1 {
		return loadDailyContext(path, repositoryRoot, runningImageDigest, now, true)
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
	return ""
}
func (c ExecutionContext) ReleaseID() string {
	if c.daily != nil {
		return c.daily.OperationalReleaseID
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
	return 0
}
func (c ExecutionContext) RoundTripCostsTWD() float64 {
	if c.selected != nil {
		return c.selected.RoundTripCostsTWD
	}
	return 80
}
func (c ExecutionContext) StrategyID() string {
	if c.selected != nil {
		return c.selected.Strategy.ID
	}
	return ""
}
func (c ExecutionContext) StrategyVersion() string {
	if c.selected != nil {
		return c.selected.Strategy.Version
	}
	return ""
}
func (c ExecutionContext) StrategyStage() string {
	if c.selected != nil {
		return c.selected.Strategy.Stage
	}
	return ""
}
func (c ExecutionContext) MarketEvidenceRoots() []string {
	if c.daily != nil {
		return c.dailyRoots()
	}
	return []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"}
}
func (c ExecutionContext) PaperSignalConfigReference() EvidenceReference {
	if c.selected != nil {
		return c.selected.SignalConfig
	}
	return EvidenceReference{}
}
func (c ExecutionContext) IsRehearsal() bool { return c.rehearsal }
func (c ExecutionContext) ProfileKind() ExecutionProfileKind {
	if c.daily != nil {
		return ExecutionProfileDaily
	}
	return ""
}
func (c ExecutionContext) ExecutionSession() string {
	if c.daily != nil {
		return c.daily.ExecutionSession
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
	return ErrSessionInvalid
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
		"workspace/data/market/finmind/FuturesKbars1mFromTick/TX":                                                       true,
		"workspace/data/market/finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX":                                              true,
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
