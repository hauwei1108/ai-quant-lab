package paperday

import (
	"context"
	"fmt"
	"math"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

// DailySelection builds a trading Decision from the same bounded proposal,
// whether the Runtime's strategy intents or the Owner chose the strategy. Its
// only external dependency calculates the frozen Strategy signal; it has no
// Broker or Risk capability.
type DailySelection struct {
	Root     string
	Evaluate runtimeintegration.PaperEvaluationSource
	Now      func() time.Time
}

func NewDailySelection(root string, now func() time.Time) (*DailySelection, error) {
	runner, err := toolclient.NewProductionAdapter(root)
	if err != nil {
		return nil, err
	}
	return &DailySelection{Root: root, Evaluate: strategypapereval.NewAdapter(runner), Now: now}, nil
}

func (s *DailySelection) Build(ctx context.Context, execution agentpaper.ExecutionContext, contextSHA string, snapshot agentpaper.InputSnapshot, inputSHA string, proposal agentpaper.DailyProposal, premarket *agentpaper.Decision) (agentpaper.Decision, error) {
	if s == nil || s.Now == nil || !execution.IsDailySelection() || proposal.Validate(snapshot, inputSHA) != nil || agentpaper.ValidateInputSnapshotForContext(s.Root, snapshot, execution, s.Now()) != nil {
		return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
	}
	profile, err := LoadExecutionProfile(s.Root, execution)
	if err != nil {
		return agentpaper.Decision{}, err
	}
	if proposal.Phase == agentpaper.PhaseIntraday {
		if premarket == nil || premarket.TradingDate != proposal.TradingDate || execution.ValidateDecision(s.Root, contextSHA, *premarket, premarket.IssuedAt) != nil {
			return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
		}
	}
	now := s.Now().In(Taipei())
	decision := agentpaper.Decision{SchemaVersion: 3, CycleID: "agent-paper-" + now.Format("20060102"), TradingDate: snapshot.TradingDate, Phase: proposal.Phase, IssuedAt: now, ExpiresAt: snapshot.ExpiresAt, AutomationID: agentpaper.PremarketAutomationID, Action: agentpaper.ActionCash, Rationale: proposal.Rationale, Origin: snapshot.Selection.Mode, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: execution.MaximumPlannedLossTWD()}, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: execution.ReleaseID(), TaskContextSHA256: contextSHA, InputSnapshotSHA256: inputSHA, PremarketDecisionSHA256: snapshot.PremarketDecisionSHA256}}
	if proposal.FallbackReason != "" {
		decision.Origin = "fallback"
	}
	if proposal.Phase == agentpaper.PhaseIntraday {
		// Every strategy holds its own lot under its own stop; the intraday
		// record is advice only and never names a strategy.
		decision.SchemaVersion, decision.AutomationID, decision.Action = 2, agentpaper.IntradayAutomationID, agentpaper.ActionFlatten
	} else if proposal.Action == "select" {
		if s.Evaluate == nil || !now.Before(profile.Plan().Phases.PremarketDecision.DeadlineAt.On(now, Taipei())) {
			return agentpaper.Decision{}, fmt.Errorf("daily selection deadline closed")
		}
		wanted := proposal.Intents
		if len(wanted) == 0 {
			wanted = []agentpaper.StrategyIntent{{Strategy: agentpaper.StrategyBinding{ID: proposal.StrategyID, Version: proposal.StrategyVersion}}}
		}
		regimeRelative, err := writeRegimeArtifact(s.Root, snapshot.TradingDate, proposal.Regime)
		if err != nil {
			return agentpaper.Decision{}, err
		}
		dropped := 0
		for _, intent := range wanted {
			if len(proposal.Intents) > 0 && intent.Side == "flat" {
				continue
			}
			leg, ok, legErr := s.recalculateLeg(ctx, snapshot, proposal, intent, regimeRelative)
			if legErr != nil {
				return agentpaper.Decision{}, legErr
			}
			if !ok {
				dropped++
				continue
			}
			decision.Legs = append(decision.Legs, leg)
		}
		if len(decision.Legs) > 0 {
			decision.Action = agentpaper.ActionEnter
		}
		if dropped > 0 || len(decision.Legs) == 0 {
			decision.Rationale = fmt.Sprintf("%d strateg%s had no eligible recalculated signal and stay flat. %s", dropped, map[bool]string{true: "y", false: "ies"}[dropped == 1], proposal.Rationale)
		}
	}
	if decision.Action == agentpaper.ActionEnter && !s.Now().Before(profile.Plan().Phases.PremarketDecision.DeadlineAt.On(s.Now(), Taipei())) {
		return agentpaper.Decision{}, fmt.Errorf("daily selection calculation finished after the deadline")
	}
	if err = execution.ValidateDecision(s.Root, contextSHA, decision, s.Now()); err != nil {
		return agentpaper.Decision{}, err
	}
	if err = agentpaper.ValidateDecisionInput(snapshot, inputSHA, decision); err != nil {
		return agentpaper.Decision{}, err
	}
	return decision, nil
}

// recalculateLeg evaluates one strategy's frozen signal again in the receiver.
// A recorded intent must match the recalculation exactly; anything else is a
// tampered or stale proposal and fails the whole Decision. A strategy whose
// recalculation is unavailable or no longer eligible stays flat (ok false).
func (s *DailySelection) recalculateLeg(ctx context.Context, snapshot agentpaper.InputSnapshot, proposal agentpaper.DailyProposal, intent agentpaper.StrategyIntent, regimeRelative string) (agentpaper.DecisionLeg, bool, error) {
	var selected agentpaper.DailyStrategy
	for _, candidate := range snapshot.Candidates {
		if candidate.Eligible && candidate.Strategy.ID == intent.Strategy.ID && candidate.Strategy.Version == intent.Strategy.Version {
			selected = candidate.DailyStrategy
		}
	}
	if selected.Strategy.ID == "" || len(proposal.Intents) > 0 && selected.Strategy != intent.Strategy {
		return agentpaper.DecisionLeg{}, false, agentpaper.ErrInvalidDecision
	}
	result, err := s.Evaluate.EvaluatePaper(ctx, runtimeintegration.PaperEvaluationRequest{EvaluationRequest: runtimeintegration.EvaluationRequest{Identity: runtimeintegration.StrategyIdentity{ID: selected.Strategy.ID, Version: selected.Strategy.Version, DefinitionPath: filepath.ToSlash(filepath.Join("strategies", "library", selected.Strategy.ID, selected.Strategy.Version+".yaml"))}, Product: "TMF", Session: "day", AsOf: snapshot.TradingDate, ConfigPath: selected.SignalConfig.Path}, MarketRegimePath: regimeRelative})
	if err != nil {
		if len(proposal.Intents) > 0 {
			return agentpaper.DecisionLeg{}, false, nil
		}
		return agentpaper.DecisionLeg{}, false, err
	}
	if result.Authority != runtimeintegration.PaperReadOnlyAuthority() || result.Identity.ID != selected.Strategy.ID || result.Identity.Version != selected.Strategy.Version || result.AsOf != snapshot.TradingDate {
		return agentpaper.DecisionLeg{}, false, agentpaper.ErrInvalidDecision
	}
	if len(proposal.Intents) > 0 && (intent.Side != result.Signal.Effective || intent.SignalID != result.Signal.ID || intent.ArtifactSHA256 != result.Signal.ArtifactSHA256 || !result.PortfolioEligible) {
		return agentpaper.DecisionLeg{}, false, fmt.Errorf("%w: intent differs from the recalculated signal", agentpaper.ErrInvalidDecision)
	}
	signal := result.Signal
	if !result.PortfolioEligible || signal.Effective != "long" && signal.Effective != "short" {
		return agentpaper.DecisionLeg{}, false, nil
	}
	if signal.OpeningGapGuard == nil && signal.Execution == nil || signal.ProtectiveStopDistancePoints <= 0 {
		return agentpaper.DecisionLeg{}, false, agentpaper.ErrInvalidDecision
	}
	leg := agentpaper.DecisionLeg{Strategy: selected.Strategy, Side: agentpaper.SideBuy}
	if signal.Effective == "short" {
		leg.Side = agentpaper.SideSell
	}
	leg.Signal = agentpaper.SignalBinding{SignalID: signal.ID, ArtifactSHA256: signal.ArtifactSHA256, RawSignal: signal.Raw, EffectiveSignal: signal.Effective, StrategyStopDistancePoints: signal.ProtectiveStopDistancePoints, ProtectiveStopDistancePoints: math.Min(signal.ProtectiveStopDistancePoints, (selected.MaximumPlannedLossTWD-selected.RoundTripCostsTWD)/10)}
	if guard := signal.OpeningGapGuard; guard != nil {
		leg.Signal.OpeningGapGuard = agentpaper.OpeningGapGuard{ExecutionDate: guard.ExecutionDate, Contract: guard.Contract, PriorClose: guard.PriorClose, MaximumDirectionalGapReturn: guard.MaximumDirectionalGapReturn}
	}
	if binding := signal.Execution; binding != nil {
		leg.Signal.Execution = &agentpaper.SignalExecutionBinding{ExecutionDate: binding.ExecutionDate, Contract: binding.Contract}
	}
	return leg, true, nil
}
