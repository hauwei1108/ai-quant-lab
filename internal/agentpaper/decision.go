// Package agentpaper owns the narrow trust boundary between a scheduled Agent
// decision and the AWS Paper runtime. It validates decisions; it never chooses
// a strategy and it never grants Live authority.
package agentpaper

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

const (
	PremarketAutomationID = "ai-quant-lab-paper-premarket"
	IntradayAutomationID  = "ai-quant-lab-paper-intraday"
)

type Phase string
type Action string
type Side string

const (
	PhasePremarket Phase = "premarket"
	PhaseIntraday  Phase = "intraday"

	ActionCash    Action = "cash"
	ActionEnter   Action = "enter"
	ActionHold    Action = "hold"
	ActionFlatten Action = "flatten"

	SideBuy  Side = "Buy"
	SideSell Side = "Sell"
)

var (
	ErrInvalidDecision = errors.New("agent Paper decision invalid")
	identifierPattern  = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)
	versionPattern     = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)
	hashPattern        = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

type Limits struct {
	MaximumContracts      int     `json:"maximum_contracts"`
	MaximumPlannedLossTWD float64 `json:"maximum_planned_loss_twd"`
}

type StrategyBinding struct {
	ID               string `json:"strategy_id"`
	Version          string `json:"strategy_version"`
	Stage            string `json:"stage"`
	DefinitionSHA256 string `json:"definition_sha256"`
	StateSHA256      string `json:"state_sha256"`
}

type OpeningGapGuard struct {
	ExecutionDate               string  `json:"execution_date"`
	Contract                    string  `json:"contract"`
	PriorClose                  float64 `json:"prior_close"`
	MaximumDirectionalGapReturn float64 `json:"maximum_directional_gap_return"`
}

type SignalExecutionBinding struct {
	ExecutionDate string `json:"execution_date"`
	Contract      string `json:"contract"`
}

// SignalBinding carries the exact, already-produced Strategy Signal selected
// by the Agent. Runtime still revalidates the frozen strategy identity and can
// only reduce this signal to cash after the completed 08:46 observation.
type SignalBinding struct {
	SignalID                     string                  `json:"signal_id"`
	ArtifactSHA256               string                  `json:"artifact_sha256"`
	RawSignal                    string                  `json:"raw_signal"`
	EffectiveSignal              string                  `json:"effective_signal"`
	OpeningGapGuard              OpeningGapGuard         `json:"opening_gap_guard"`
	Execution                    *SignalExecutionBinding `json:"execution_binding,omitempty"`
	StrategyStopDistancePoints   float64                 `json:"strategy_stop_distance_points"`
	ProtectiveStopDistancePoints float64                 `json:"protective_stop_distance_points"`
}

// ExecutionIdentity is independent of a strategy's optional gap filter. The
// fallback reads the unchanged historical A/B decision format.
func (s SignalBinding) ExecutionIdentity() SignalExecutionBinding {
	if s.Execution != nil {
		return *s.Execution
	}
	return SignalExecutionBinding{ExecutionDate: s.OpeningGapGuard.ExecutionDate, Contract: s.OpeningGapGuard.Contract}
}

func (s SignalBinding) HasOpeningGapGuard() bool { return s.OpeningGapGuard != (OpeningGapGuard{}) }

type Decision struct {
	SchemaVersion int             `json:"agent_paper_decision_schema_version"`
	CycleID       string          `json:"cycle_id"`
	TradingDate   string          `json:"trading_date"`
	Phase         Phase           `json:"phase"`
	IssuedAt      time.Time       `json:"issued_at"`
	ExpiresAt     time.Time       `json:"expires_at"`
	AutomationID  string          `json:"automation_id"`
	Action        Action          `json:"action"`
	Side          Side            `json:"side,omitempty"`
	Strategy      StrategyBinding `json:"strategy,omitempty"`
	Signal        SignalBinding   `json:"signal,omitempty"`
	Rationale     string          `json:"rationale"`
	Origin        string          `json:"origin,omitempty"`
	Limits        Limits          `json:"limits"`
	Simulation    bool            `json:"simulation"`
	LiveEffect    string          `json:"live_effect"`
	Binding       InputBinding    `json:"input_binding,omitempty"`
	// Legs is the schema 3 daily premarket Decision: every roster strategy
	// that wants exposure today, one contract each, with its own frozen signal
	// and protective stop. The account only holds their net.
	Legs []DecisionLeg `json:"legs,omitempty"`
}

// DecisionLeg is one strategy's own executable entry inside a daily Decision.
type DecisionLeg struct {
	Strategy StrategyBinding `json:"strategy"`
	Side     Side            `json:"side"`
	Signal   SignalBinding   `json:"signal"`
}

// ValidateDecision revalidates all exposure-bearing fields against the exact
// strategy files embedded in the running image. Transport authentication alone
// is never treated as strategy or Risk authorization.
func ValidateDecision(repositoryRoot string, decision Decision, now time.Time) error {
	return validateDecision(repositoryRoot, decision, now, 4000, 392)
}

// ValidateTrialDecision accepts only the exact qualified strategy and capped
// risk bound in an already-validated one-day Trial Runtime Context.
func ValidateTrialDecision(repositoryRoot string, contextValue TrialRuntimeContext, contextSHA string, decision Decision, now time.Time) error {
	costs := ExecutionContext{trial: &contextValue}.RoundTripCostsTWD()
	if err := validateDecision(repositoryRoot, decision, now, contextValue.MaximumPlannedLossTWD, (contextValue.MaximumPlannedLossTWD-costs)/10); err != nil {
		return err
	}
	if decision.TradingDate != contextValue.TrialDate || !hashPattern.MatchString(contextSHA) || decision.Binding.OperationalReleaseID != contextValue.OperationalReleaseID || decision.Binding.TaskContextSHA256 != contextSHA {
		return ErrInvalidDecision
	}
	if requiresStrategy(decision.Action) && (decision.Strategy.ID != contextValue.EligibleStrategyID || decision.Strategy.Version != contextValue.EligibleStrategyVersion || decision.Strategy.Stage != contextValue.EligibleStrategyStage) {
		return ErrInvalidDecision
	}
	return nil
}

func validateDecision(repositoryRoot string, decision Decision, now time.Time, maximumPlannedLoss, maximumStopDistance float64, allowNoGap ...bool) error {
	now = now.In(taipeiLocation())
	issued := decision.IssuedAt.In(taipeiLocation())
	expires := decision.ExpiresAt.In(taipeiLocation())
	if decision.SchemaVersion != 2 || len(decision.Legs) != 0 || now.IsZero() || decision.CycleID != "agent-paper-"+strings.ReplaceAll(decision.TradingDate, "-", "") || !validDate(decision.TradingDate) || strings.TrimSpace(decision.Rationale) == "" || strings.TrimSpace(decision.Rationale) != decision.Rationale {
		return ErrInvalidDecision
	}
	if issued.After(now) || now.Before(issued) || !now.Before(expires) || !issued.Before(expires) || expires.Sub(issued) > 30*time.Minute || now.Format(time.DateOnly) != decision.TradingDate {
		return fmt.Errorf("%w: stale or future decision", ErrInvalidDecision)
	}
	if decision.Limits.MaximumContracts != 1 || decision.Limits.MaximumPlannedLossTWD != maximumPlannedLoss {
		return fmt.Errorf("%w: hard limits", ErrInvalidDecision)
	}
	if decision.LiveEffect != "none" || !decision.Simulation {
		return fmt.Errorf("%w: simulation isolation", ErrInvalidDecision)
	}
	if err := validatePhase(decision); err != nil {
		return err
	}
	if !requiresStrategy(decision.Action) {
		if decision.Strategy != (StrategyBinding{}) || decision.Signal != (SignalBinding{}) || decision.Side != "" {
			return fmt.Errorf("%w: no-exposure action carries strategy", ErrInvalidDecision)
		}
		return nil
	}
	if decision.Side != SideBuy && decision.Side != SideSell {
		return fmt.Errorf("%w: side", ErrInvalidDecision)
	}
	if err := validateStrategyBinding(repositoryRoot, decision.Strategy); err != nil {
		return err
	}
	return validateSignalBinding(decision, maximumStopDistance, allowNoGap...)
}

func validateSignalBinding(decision Decision, maximumStopDistance float64, allowNoGap ...bool) error {
	signal := decision.Signal
	guard := signal.OpeningGapGuard
	execution := signal.ExecutionIdentity()
	expected := "long"
	if decision.Side == SideSell {
		expected = "short"
	}
	month, monthErr := time.Parse("200601", execution.Contract)
	if !identifierPattern.MatchString(signal.SignalID) || !hashPattern.MatchString(signal.ArtifactSHA256) || signal.RawSignal != expected || signal.EffectiveSignal != expected || execution.ExecutionDate != decision.TradingDate || !validDate(execution.ExecutionDate) || monthErr != nil || month.Format("200601") != execution.Contract || !finitePositive(signal.StrategyStopDistancePoints) || !finitePositive(signal.ProtectiveStopDistancePoints) {
		return fmt.Errorf("%w: frozen signal binding", ErrInvalidDecision)
	}
	noGap := len(allowNoGap) == 1 && allowNoGap[0]
	if signal.HasOpeningGapGuard() {
		if noGap || guard.ExecutionDate != execution.ExecutionDate || guard.Contract != execution.Contract || !finitePositive(guard.PriorClose) || !finite(guard.MaximumDirectionalGapReturn) || guard.MaximumDirectionalGapReturn < 0 || guard.MaximumDirectionalGapReturn >= 1 {
			return fmt.Errorf("%w: opening gap filter differs", ErrInvalidDecision)
		}
	} else if !noGap || signal.Execution == nil {
		return fmt.Errorf("%w: required opening gap filter missing", ErrInvalidDecision)
	}
	if signal.ProtectiveStopDistancePoints != math.Min(signal.StrategyStopDistancePoints, maximumStopDistance) {
		return fmt.Errorf("%w: account stop overlay mismatch", ErrInvalidDecision)
	}
	plannedLoss := signal.ProtectiveStopDistancePoints*10 + 80
	if plannedLoss > decision.Limits.MaximumPlannedLossTWD {
		return fmt.Errorf("%w: protective stop exceeds hard loss limit", ErrInvalidDecision)
	}
	return nil
}

func finite(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0)
}

func finitePositive(value float64) bool {
	return finite(value) && value > 0
}

func LoadDecision(path string) (Decision, error) {
	value, _, err := LoadDecisionWithSHA(path)
	return value, err
}

func LoadDecisionWithSHA(path string) (Decision, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 32*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return Decision{}, "", ErrInvalidDecision
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var decision Decision
	if err = decoder.Decode(&decision); err != nil {
		return Decision{}, "", ErrInvalidDecision
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Decision{}, "", ErrInvalidDecision
	}
	return decision, digest(raw), nil
}

func validatePhase(decision Decision) error {
	switch decision.Phase {
	case PhasePremarket:
		if decision.AutomationID != PremarketAutomationID || decision.Action != ActionCash && decision.Action != ActionEnter {
			return fmt.Errorf("%w: premarket action", ErrInvalidDecision)
		}
	case PhaseIntraday:
		if decision.AutomationID != IntradayAutomationID || decision.Action != ActionHold && decision.Action != ActionFlatten {
			return fmt.Errorf("%w: intraday action", ErrInvalidDecision)
		}
	default:
		return fmt.Errorf("%w: phase", ErrInvalidDecision)
	}
	return nil
}

func requiresStrategy(action Action) bool {
	return action == ActionEnter || action == ActionHold
}

func validateStrategyBinding(root string, binding StrategyBinding) error {
	if strings.TrimSpace(root) == "" || !identifierPattern.MatchString(binding.ID) || !versionPattern.MatchString(binding.Version) || !hashPattern.MatchString(binding.DefinitionSHA256) || !hashPattern.MatchString(binding.StateSHA256) {
		return fmt.Errorf("%w: strategy binding", ErrInvalidDecision)
	}
	definitionPath := filepath.Join(root, "strategies", "library", binding.ID, binding.Version+".yaml")
	statePath := filepath.Join(root, "strategies", "state", binding.ID, binding.Version+".json")
	definition, err := os.ReadFile(definitionPath)
	if err != nil || digest(definition) != binding.DefinitionSHA256 {
		return fmt.Errorf("%w: strategy definition drift", ErrInvalidDecision)
	}
	stateRaw, err := os.ReadFile(statePath)
	if err != nil || digest(stateRaw) != binding.StateSHA256 {
		return fmt.Errorf("%w: strategy state drift", ErrInvalidDecision)
	}
	var state struct {
		StrategyID string `json:"strategy_id"`
		Version    string `json:"version"`
		Stage      string `json:"stage"`
	}
	if json.Unmarshal(stateRaw, &state) != nil || state.StrategyID != binding.ID || state.Version != binding.Version || state.Stage != binding.Stage || state.Stage != "provisional_paper" && state.Stage != "experimental_paper" && state.Stage != "paper" {
		return fmt.Errorf("%w: strategy is not Paper eligible", ErrInvalidDecision)
	}
	return nil
}

func digest(raw []byte) string {
	value := sha256.Sum256(raw)
	return hex.EncodeToString(value[:])
}

func validDate(value string) bool {
	parsed, err := time.Parse(time.DateOnly, value)
	return err == nil && parsed.Format(time.DateOnly) == value
}

func taipeiLocation() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }
