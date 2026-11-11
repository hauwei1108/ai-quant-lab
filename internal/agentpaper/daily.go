package agentpaper

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

const ActiveDailyRegimeID = "tmf-daily-tx-source-two-dimensional"
const ActiveDailyRegimeConfidence = 0.80
const ActiveDailyRegimeMarketRoot = "workspace/data/market/finmind/TaiwanFuturesDaily/TX"

// DailyRuntimeContext authorizes a bounded roster for an execution release.
// Individual trading dates and selections belong to Decision, not this file.
// DailyRuntimeContext keeps its activated field names. The context_id
// "paper-daily-selection" no longer means one strategy is chosen per day, and
// MaximumTotalContracts and MaximumPlannedLossTWD are each strategy's own
// limits (one lot, TWD 4,000); the account limits are the Portfolio Policy's.
type DailyRuntimeContext struct {
	SchemaVersion         int               `json:"daily_context_schema_version"`
	ContextID             string            `json:"context_id"`
	TaskID                string            `json:"task_id"`
	Mode                  string            `json:"mode"`
	Status                string            `json:"status"`
	Product               string            `json:"product"`
	ExecutionSession      string            `json:"execution_session"`
	MaximumTotalContracts int               `json:"maximum_total_contracts"`
	MaximumPlannedLossTWD float64           `json:"maximum_planned_loss_twd"`
	NotBefore             time.Time         `json:"not_before"`
	ExpiresAt             time.Time         `json:"expires_at"`
	OperationalReleaseID  string            `json:"operational_release_id"`
	ExactImageDigest      string            `json:"exact_image_digest"`
	DecisionSHA256        string            `json:"decision_sha256"`
	RosterReference       EvidenceReference `json:"roster_reference"`
	PlanReference         EvidenceReference `json:"plan_reference"`
	Simulation            bool              `json:"simulation"`
	LiveEffect            string            `json:"live_effect"`
}

// PaperObservation identifies canonical SQLite evidence. The decision container
// can read this reference but cannot create or verify the underlying evidence.
type PaperObservation struct {
	ReleaseID   string `json:"release_id"`
	CycleID     string `json:"cycle_id"`
	TradingDate string `json:"trading_date"`
}

// DailyStrategy contains frozen data only. A selector cannot supply costs,
// authority, arbitrary commands or replacement strategy definitions.
type DailyStrategy struct {
	Strategy              StrategyBinding   `json:"strategy"`
	SignalConfig          EvidenceReference `json:"signal_config"`
	MarketRoots           []string          `json:"market_roots"`
	MaximumPlannedLossTWD float64           `json:"maximum_planned_loss_twd"`
	RoundTripCostsTWD     float64           `json:"round_trip_costs_twd"`
	PaperObservation      PaperObservation  `json:"paper_observation"`
	OpeningGapFilter      string            `json:"opening_gap_filter,omitempty"`
}

type DailyRoster struct {
	SchemaVersion int             `json:"paper_roster_schema_version"`
	Strategies    []DailyStrategy `json:"strategies"`
	// MultiDayMarketRoots are the frozen roots of the Release's multi-day lane
	// strategies that no day strategy reads (B1's basis inputs). The Host
	// refreshes and fingerprints them with the daily input; no day strategy's
	// availability depends on them.
	MultiDayMarketRoots []string `json:"multi_day_market_roots,omitempty"`
}

type DailyCandidate struct {
	DailyStrategy
	Eligible bool   `json:"eligible"`
	Reason   string `json:"reason,omitempty"`
}

// IntentFor returns the intent recorded for one strategy, if any.
func (p DailyProposal) IntentFor(strategy StrategyBinding) (StrategyIntent, bool) {
	for _, intent := range p.Intents {
		if intent.Strategy == strategy {
			return intent, true
		}
	}
	return StrategyIntent{}, false
}

// StrategyIntent is one frozen roster strategy's own premarket judgement for
// the trading date: long, short or flat, one contract at most, evaluated by the
// Runtime against the deterministic Market Regime. It is evidence of what the
// strategy wanted; the accepted Decision still binds the executable signal.
type StrategyIntent struct {
	Strategy                     StrategyBinding `json:"strategy"`
	Side                         string          `json:"side"`
	Contracts                    int             `json:"contracts"`
	Reason                       string          `json:"reason,omitempty"`
	SignalID                     string          `json:"signal_id,omitempty"`
	ArtifactSHA256               string          `json:"artifact_sha256,omitempty"`
	RawSignal                    string          `json:"raw_signal,omitempty"`
	ProtectiveStopDistancePoints float64         `json:"protective_stop_distance_points,omitempty"`
}

// Exposure is the intent's signed contract count: +1 long, -1 short, 0 flat.
func (i StrategyIntent) Exposure() int {
	switch i.Side {
	case "long":
		return i.Contracts
	case "short":
		return -i.Contracts
	}
	return 0
}

// NetIntentTarget sums every intent's exposure. Offsetting strategies cancel.
func NetIntentTarget(intents []StrategyIntent) int {
	total := 0
	for _, intent := range intents {
		total += intent.Exposure()
	}
	return total
}

// RepresentativeIntent is the first strategy on the net side, or the first
// non-flat strategy when the intents offset exactly. It only names the
// proposal; every non-flat intent becomes its own Decision leg.
func RepresentativeIntent(intents []StrategyIntent) (StrategyIntent, bool) {
	net := NetIntentTarget(intents)
	var first *StrategyIntent
	for index := range intents {
		intent := &intents[index]
		if intent.Side == "flat" {
			continue
		}
		if first == nil {
			first = intent
		}
		if net > 0 && intent.Side == "long" || net < 0 && intent.Side == "short" {
			return *intent, true
		}
	}
	if first == nil {
		return StrategyIntent{}, false
	}
	return *first, true
}

// DailyProposal is the premarket handoff into the Decision receiver. The
// Runtime fills it from every strategy's own intent; the Owner can still force
// cash or one strategy. It carries no costs, stops or order authority.
type DailyProposal struct {
	SchemaVersion   int                         `json:"daily_proposal_schema_version"`
	TradingDate     string                      `json:"trading_date"`
	Phase           Phase                       `json:"phase"`
	Action          string                      `json:"action"`
	StrategyID      string                      `json:"strategy_id,omitempty"`
	StrategyVersion string                      `json:"strategy_version,omitempty"`
	Regime          *papercontract.MarketRegime `json:"regime,omitempty"`
	Intents         []StrategyIntent            `json:"intents,omitempty"`
	NetTarget       int                         `json:"net_target,omitempty"`
	Rationale       string                      `json:"rationale"`
	InputSHA256     string                      `json:"input_sha256"`
	FallbackReason  string                      `json:"fallback_reason,omitempty"`
}

func LoadDailyProposal(path string) (DailyProposal, []byte, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return DailyProposal{}, nil, err
	}
	var value DailyProposal
	if decodeDailyJSON(raw, &value) != nil {
		return DailyProposal{}, nil, ErrInvalidDecision
	}
	return value, raw, nil
}

func (p DailyProposal) Validate(input InputSnapshot, inputSHA string) error {
	if p.FallbackReason != "" {
		if p.Action != "cash" || !ValidFallbackReason(p.FallbackReason) {
			return ErrInvalidDecision
		}
	}
	if p.SchemaVersion != 1 || input.SchemaVersion != 3 || p.TradingDate != input.TradingDate || p.Phase != input.Phase || p.InputSHA256 != inputSHA || !hashPattern.MatchString(inputSHA) || len(p.Rationale) == 0 || len(p.Rationale) > 4000 {
		return ErrInvalidDecision
	}
	if p.Phase != PhasePremarket || p.Action != "select" && p.Action != "cash" {
		return ErrInvalidDecision
	}
	if err := p.validateIntents(input); err != nil {
		return err
	}
	if p.Action == "cash" {
		if p.StrategyID != "" || p.StrategyVersion != "" {
			return ErrInvalidDecision
		}
		if p.Regime == nil {
			return nil
		}
		// Only the runtime's own all-flat day carries a Regime (the Host's
		// E1/T1/B1/D1 entry rules read it): one intent per candidate, no
		// fallback, new risk permitted and no Owner cash. A fallback or an
		// Owner-selected cash day stays without one, so those rules stay out.
		if p.FallbackReason != "" || !input.NewRiskPermitted || input.CashOnlyReason != "" || input.Selection.IsCash() || len(p.Intents) != len(input.Candidates) {
			return ErrInvalidDecision
		}
		return p.validateRegime(input)
	}
	if !input.NewRiskPermitted || input.CashOnlyReason != "" || input.Selection.IsCash() {
		return ErrInvalidDecision
	}
	found := false
	for _, candidate := range input.Candidates {
		found = found || candidate.Eligible && candidate.Strategy.ID == p.StrategyID && candidate.Strategy.Version == p.StrategyVersion
	}
	if !found {
		return ErrInvalidDecision
	}
	return p.validateRegime(input)
}

// validateRegime requires the active deterministic Regime, bound to the
// market root the input snapshot carries.
func (p DailyProposal) validateRegime(input InputSnapshot) error {
	if p.Regime == nil || !finite(p.Regime.Confidence) || p.Regime.RegimeID != ActiveDailyRegimeID || p.Regime.Confidence != ActiveDailyRegimeConfidence || papercontract.ValidateRegime(*p.Regime, "TMF", "day", p.TradingDate) != nil || len(p.Regime.Evidence) != 1 || p.Regime.Evidence[0].Type != "market_root" || p.Regime.Evidence[0].Path != ActiveDailyRegimeMarketRoot {
		return ErrInvalidDecision
	}
	for _, ref := range p.Regime.Evidence {
		bound := false
		for _, root := range input.MarketRoots {
			bound = bound || ref.Path == root.Path && ref.SHA256 == root.SHA256
		}
		if !bound {
			return ErrInvalidDecision
		}
	}
	return nil
}

// validateIntents checks the per-strategy intents against the same snapshot
// the proposal binds: the intents are exactly the roster candidates in roster
// order, only an eligible candidate can carry a contract, the net target is
// their sum, a select names the representative intent and a cash proposal has
// only flat intents. A dropped or reordered intent would change the legs, so
// both are rejected.
func (p DailyProposal) validateIntents(input InputSnapshot) error {
	if len(p.Intents) == 0 {
		if p.NetTarget != 0 {
			return ErrInvalidDecision
		}
		return nil
	}
	if p.Phase != PhasePremarket || p.FallbackReason != "" || len(p.Intents) != len(input.Candidates) {
		return ErrInvalidDecision
	}
	seen := map[string]bool{}
	for index, intent := range p.Intents {
		key := intent.Strategy.ID + "@" + intent.Strategy.Version
		candidate := &input.Candidates[index]
		if candidate.Strategy != intent.Strategy {
			return ErrInvalidDecision
		}
		if seen[key] || intent.Side != "long" && intent.Side != "short" && intent.Side != "flat" || intent.Side == "flat" && intent.Contracts != 0 || intent.Side != "flat" && (intent.Contracts != 1 || !candidate.Eligible || !hashPattern.MatchString(intent.ArtifactSHA256) || intent.SignalID == "" || !finitePositive(intent.ProtectiveStopDistancePoints)) || len(intent.Reason) > 400 {
			return ErrInvalidDecision
		}
		seen[key] = true
	}
	if p.NetTarget != NetIntentTarget(p.Intents) {
		return ErrInvalidDecision
	}
	representative, exposed := RepresentativeIntent(p.Intents)
	if p.Action == "select" && (!exposed || p.StrategyID != representative.Strategy.ID || p.StrategyVersion != representative.Strategy.Version) || p.Action == "cash" && exposed {
		return ErrInvalidDecision
	}
	return nil
}

func ValidFallbackReason(value string) bool {
	return value == "chooser_unavailable" || value == "selection_rejected" || value == "input_unavailable" || value == "deadline" || value == "regime_unavailable" || value == "evaluation_unavailable"
}

// DailySelectionSource is "ai" by default: every roster strategy judges the
// day on its own rules (the name predates the retired AI chooser and stays
// because recorded snapshots carry it). The Owner may only make a day cash.
type DailySelectionSource struct {
	Mode            string `json:"mode"`
	StrategyID      string `json:"strategy_id,omitempty"`
	StrategyVersion string `json:"strategy_version,omitempty"`
}

func (s DailySelectionSource) Validate() error {
	if s.IsCash() || s.Mode == "ai" && s.StrategyID == "" && s.StrategyVersion == "" {
		return nil
	}
	return ErrInvalidDecision
}

func (s DailySelectionSource) IsCash() bool {
	return s.Mode == "manual" && s.StrategyID == "cash" && s.StrategyVersion == ""
}

func decodeDailyJSON(raw []byte, target any) error {
	if len(raw) == 0 || len(raw) > 128*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return ErrSessionInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return ErrSessionInvalid
	}
	var extra any
	if decoder.Decode(&extra) != io.EOF {
		return ErrSessionInvalid
	}
	return nil
}

func loadDailyContext(path, root, image string, now time.Time, controlOnly bool) (ExecutionContext, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	var value DailyRuntimeContext
	if decodeDailyJSON(raw, &value) != nil || value.SchemaVersion != 1 || value.ContextID != "paper-daily-selection" || !identifierPattern.MatchString(value.TaskID) || value.Mode != "paper" || value.Status != "active" || value.Product != "TMF" || value.ExecutionSession != "day" || value.MaximumTotalContracts != 1 || value.MaximumPlannedLossTWD != 4000 || !value.Simulation || value.LiveEffect != "none" || !identifierPattern.MatchString(value.OperationalReleaseID) || !imageDigestPattern.MatchString(value.ExactImageDigest) || value.ExactImageDigest != image || value.NotBefore.IsZero() || !value.NotBefore.Before(value.ExpiresAt) || !now.Before(value.ExpiresAt) || !controlOnly && now.Before(value.NotBefore) {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if !matchesRepositoryBinding(root, value.DecisionSHA256, []string{"workspace/decisions/2026-09-10-independent-component-releases.md", "workspace/decisions/2026-09-15-experimental-paper-candidate-expansion.md", "workspace/decisions/2026-09-23-portfolio-runtime-paper-activation.md"}) {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	read := func(ref EvidenceReference) ([]byte, error) {
		if !validEvidenceReference(ref) {
			return nil, ErrSessionInvalid
		}
		content, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(ref.Path)))
		if err != nil || digest(content) != ref.SHA256 {
			return nil, ErrSessionInvalid
		}
		return content, nil
	}
	if value.PlanReference.Path != "workspace/automation/definitions/paper-day-plan-4.0.0.yaml" {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	if _, err = read(value.PlanReference); err != nil {
		return ExecutionContext{}, "", err
	}
	rosterRaw, err := read(value.RosterReference)
	if err != nil {
		return ExecutionContext{}, "", err
	}
	var roster DailyRoster
	if decodeDailyJSON(rosterRaw, &roster) != nil || roster.SchemaVersion != 1 || len(roster.Strategies) == 0 || len(roster.Strategies) > 16 || roster.MultiDayMarketRoots != nil && !validMarketEvidenceRoots(roster.MultiDayMarketRoots) {
		return ExecutionContext{}, "", ErrSessionInvalid
	}
	seen := map[string]bool{}
	for _, profile := range roster.Strategies {
		key := profile.Strategy.ID + "@" + profile.Strategy.Version
		observation := profile.PaperObservation
		observationValid := identifierPattern.MatchString(observation.ReleaseID) && validDate(observation.TradingDate) && observation.CycleID == "agent-paper-"+observation.TradingDate[0:4]+observation.TradingDate[5:7]+observation.TradingDate[8:10]
		admittedForFirstObservation := observation == (PaperObservation{}) && ValidateProvisionalDailyAdmission(root, profile) == nil
		if seen[key] || validateStrategyBinding(root, profile.Strategy) != nil || !validMarketEvidenceRoots(profile.MarketRoots) || !finitePositive(profile.MaximumPlannedLossTWD) || profile.MaximumPlannedLossTWD > value.MaximumPlannedLossTWD || !finite(profile.RoundTripCostsTWD) || profile.RoundTripCostsTWD < 80 || profile.RoundTripCostsTWD >= profile.MaximumPlannedLossTWD || !observationValid && !admittedForFirstObservation {
			return ExecutionContext{}, "", fmt.Errorf("%w: frozen daily strategy", ErrSessionInvalid)
		}
		if _, err = read(profile.SignalConfig); err != nil {
			return ExecutionContext{}, "", err
		}
		if err = validateDailyFrozenProfile(root, profile); err != nil {
			return ExecutionContext{}, "", err
		}
		seen[key] = true
	}
	return ExecutionContext{daily: &value, strategies: roster.Strategies, multiDayRoots: roster.MultiDayMarketRoots, rehearsal: controlOnly}, digest(raw), nil
}

func (c ExecutionContext) IsDailySelection() bool { return c.daily != nil }

func (c ExecutionContext) DailyStrategies() []DailyStrategy {
	result := append([]DailyStrategy(nil), c.strategies...)
	for index := range result {
		result[index].MarketRoots = append([]string(nil), result[index].MarketRoots...)
	}
	return result
}

func (c ExecutionContext) ForDecision(decision Decision) (ExecutionContext, error) {
	if c.daily == nil || !requiresStrategy(decision.Action) {
		return c, nil
	}
	for _, profile := range c.strategies {
		if profile.Strategy == decision.Strategy && (c.selected == nil || c.selected.Strategy == profile.Strategy) {
			c.selected = &profile
			return c, nil
		}
	}
	return ExecutionContext{}, ErrInvalidDecision
}

func (c ExecutionContext) dailyExecutionTaskID(profile DailyStrategy) string {
	return "daily-execution-" + digest([]byte(c.daily.TaskID + "/" + c.daily.OperationalReleaseID + "/" + profile.Strategy.ID + "@" + profile.Strategy.Version))[:32]
}

// ForExecutionOwner resolves the strategy from the Broker-verified execution
// owner. Independent flattening does not wait for an AI output or SQLite read.
func (c ExecutionContext) ForExecutionOwner(owner string) (ExecutionContext, error) {
	if c.daily == nil {
		return c, nil
	}
	for _, profile := range c.strategies {
		if c.dailyExecutionTaskID(profile) == owner {
			c.selected = &profile
			return c, nil
		}
	}
	if owner == c.daily.TaskID {
		return c, nil
	} // cash/no submitted execution
	return ExecutionContext{}, ErrInvalidDecision
}

func (c ExecutionContext) dailyRoots() []string {
	seen := map[string]bool{}
	for _, profile := range c.strategies {
		for _, root := range profile.MarketRoots {
			seen[root] = true
		}
	}
	for _, root := range c.multiDayRoots {
		seen[root] = true
	}
	result := make([]string, 0, len(seen))
	for root := range seen {
		result = append(result, root)
	}
	sort.Strings(result)
	return result
}

func (c ExecutionContext) validateDailyDecision(root, sha string, decision Decision, now time.Time) error {
	if !hashPattern.MatchString(sha) || decision.Binding.TaskContextSHA256 != sha {
		return fmt.Errorf("%w: daily context binding", ErrInvalidDecision)
	}
	if decision.Binding.OperationalReleaseID != c.ReleaseID() {
		return fmt.Errorf("%w: daily release binding", ErrInvalidDecision)
	}
	if !hashPattern.MatchString(decision.Binding.InputSnapshotSHA256) {
		return fmt.Errorf("%w: daily input binding", ErrInvalidDecision)
	}
	if decision.Phase == PhasePremarket {
		return c.validateDailyLegs(root, decision, now)
	}
	selected, err := c.ForDecision(decision)
	if err != nil {
		return fmt.Errorf("%w: daily selected strategy", ErrInvalidDecision)
	}
	loss, costs := selected.MaximumPlannedLossTWD(), selected.RoundTripCostsTWD()
	return validateDecision(root, decision, now, loss, (loss-costs)/10, selected.OpeningGapFilter() == "none")
}

// validateDailyLegs checks a schema 3 premarket Decision: the shared envelope
// as a cash Decision, then each leg exactly as a single-strategy entry against
// its own frozen roster profile. A strategy appears at most once.
func (c ExecutionContext) validateDailyLegs(root string, decision Decision, now time.Time) error {
	if decision.SchemaVersion != 3 || decision.Strategy != (StrategyBinding{}) || decision.Signal != (SignalBinding{}) || decision.Side != "" || len(decision.Legs) > len(c.strategies) || (decision.Action == ActionEnter) != (len(decision.Legs) > 0) {
		return fmt.Errorf("%w: daily legs", ErrInvalidDecision)
	}
	envelope := decision
	envelope.SchemaVersion, envelope.Action, envelope.Legs = 2, ActionCash, nil
	if err := validateDecision(root, envelope, now, c.daily.MaximumPlannedLossTWD, 0); err != nil {
		return err
	}
	seen := map[string]bool{}
	for _, leg := range decision.Legs {
		profile, err := c.ForLeg(leg)
		key := leg.Strategy.ID + "@" + leg.Strategy.Version
		if err != nil || seen[key] {
			return fmt.Errorf("%w: daily leg strategy", ErrInvalidDecision)
		}
		seen[key] = true
		single := envelope
		single.Action, single.Strategy, single.Side, single.Signal = ActionEnter, leg.Strategy, leg.Side, leg.Signal
		single.Limits.MaximumPlannedLossTWD = profile.MaximumPlannedLossTWD()
		loss, costs := profile.MaximumPlannedLossTWD(), profile.RoundTripCostsTWD()
		if err := validateDecision(root, single, now, loss, (loss-costs)/10, profile.OpeningGapFilter() == "none"); err != nil {
			return err
		}
	}
	return nil
}

// ForLeg selects the roster profile that owns one Decision leg.
func (c ExecutionContext) ForLeg(leg DecisionLeg) (ExecutionContext, error) {
	if c.daily == nil {
		return ExecutionContext{}, ErrInvalidDecision
	}
	for _, profile := range c.strategies {
		if profile.Strategy == leg.Strategy {
			selected := profile
			c.selected = &selected
			return c, nil
		}
	}
	return ExecutionContext{}, ErrInvalidDecision
}

func (c ExecutionContext) OpeningGapFilter() string {
	if c.selected != nil && c.selected.OpeningGapFilter == "none" {
		return "none"
	}
	return "required"
}
