package paperday

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

// DailySelection builds a trading Decision from the same bounded proposal,
// whether a person or an AI chose the strategy. Its only external dependency
// calculates the frozen Strategy signal; it has no Broker or Risk capability.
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
		execution, err = execution.ForDecision(*premarket)
		if err != nil {
			return agentpaper.Decision{}, err
		}
	}
	now := s.Now().In(Taipei())
	decision := agentpaper.Decision{SchemaVersion: 2, CycleID: "agent-paper-" + now.Format("20060102"), TradingDate: snapshot.TradingDate, Phase: proposal.Phase, IssuedAt: now, ExpiresAt: snapshot.ExpiresAt, AutomationID: agentpaper.PremarketAutomationID, Action: agentpaper.ActionCash, Rationale: proposal.Rationale, Origin: snapshot.Selection.Mode, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: execution.MaximumPlannedLossTWD()}, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: execution.ReleaseID(), TaskContextSHA256: contextSHA, InputSnapshotSHA256: inputSHA, PremarketDecisionSHA256: snapshot.PremarketDecisionSHA256}}
	if proposal.FallbackReason != "" {
		decision.Origin = "fallback"
	}
	if proposal.Phase == agentpaper.PhaseIntraday {
		decision.AutomationID = agentpaper.IntradayAutomationID
		decision.Action = agentpaper.ActionFlatten
		if proposal.Action == "hold" {
			decision.Action = agentpaper.ActionHold
			decision.Strategy = premarket.Strategy
			decision.Signal = premarket.Signal
			decision.Side = premarket.Side
		}
	} else if proposal.Action == "select" {
		if s.Evaluate == nil || !now.Before(profile.Plan().Phases.PremarketDecision.DeadlineAt.On(now, Taipei())) {
			return agentpaper.Decision{}, fmt.Errorf("daily selection deadline closed")
		}
		var selected agentpaper.DailyStrategy
		for _, candidate := range snapshot.Candidates {
			if candidate.Eligible && candidate.Strategy.ID == proposal.StrategyID && candidate.Strategy.Version == proposal.StrategyVersion {
				selected = candidate.DailyStrategy
			}
		}
		if selected.Strategy.ID == "" {
			return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
		}
		regimeRaw, err := json.Marshal(proposal.Regime)
		if err != nil {
			return agentpaper.Decision{}, err
		}
		directory := filepath.Join(s.Root, "workspace", "automation", "agent-paper-inbox", snapshot.TradingDate, "calculations")
		if err = os.MkdirAll(directory, 0o750); err != nil {
			return agentpaper.Decision{}, err
		}
		regimeDigest := sha256.Sum256(regimeRaw)
		regimePath := filepath.Join(directory, "regime-"+hex.EncodeToString(regimeDigest[:])+".json")
		if existing, readErr := os.ReadFile(regimePath); readErr == nil {
			if !bytes.Equal(existing, regimeRaw) {
				return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
			}
		} else if !os.IsNotExist(readErr) {
			return agentpaper.Decision{}, readErr
		} else {
			if err = os.WriteFile(regimePath, regimeRaw, 0o440); err != nil {
				return agentpaper.Decision{}, err
			}
		}
		regimeRelative, err := filepath.Rel(s.Root, regimePath)
		if err != nil {
			return agentpaper.Decision{}, err
		}
		result, err := s.Evaluate.EvaluatePaper(ctx, runtimeintegration.PaperEvaluationRequest{EvaluationRequest: runtimeintegration.EvaluationRequest{Identity: runtimeintegration.StrategyIdentity{ID: selected.Strategy.ID, Version: selected.Strategy.Version, DefinitionPath: filepath.ToSlash(filepath.Join("strategies", "library", selected.Strategy.ID, selected.Strategy.Version+".yaml"))}, Product: "TMF", Session: "day", AsOf: snapshot.TradingDate, ConfigPath: selected.SignalConfig.Path}, MarketRegimePath: filepath.ToSlash(regimeRelative)})
		if err != nil {
			return agentpaper.Decision{}, err
		}
		if result.Authority != runtimeintegration.PaperReadOnlyAuthority() || result.Identity.ID != selected.Strategy.ID || result.Identity.Version != selected.Strategy.Version || result.AsOf != snapshot.TradingDate {
			return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
		}
		if result.PortfolioEligible && (result.Signal.Effective == "long" || result.Signal.Effective == "short") {
			signal := result.Signal
			if signal.OpeningGapGuard == nil && signal.Execution == nil || signal.ProtectiveStopDistancePoints <= 0 {
				return agentpaper.Decision{}, agentpaper.ErrInvalidDecision
			}
			decision.Action = agentpaper.ActionEnter
			decision.Strategy = selected.Strategy
			decision.Side = agentpaper.SideBuy
			if signal.Effective == "short" {
				decision.Side = agentpaper.SideSell
			}
			decision.Limits.MaximumPlannedLossTWD = selected.MaximumPlannedLossTWD
			decision.Signal = agentpaper.SignalBinding{SignalID: signal.ID, ArtifactSHA256: signal.ArtifactSHA256, RawSignal: signal.Raw, EffectiveSignal: signal.Effective, StrategyStopDistancePoints: signal.ProtectiveStopDistancePoints, ProtectiveStopDistancePoints: math.Min(signal.ProtectiveStopDistancePoints, (selected.MaximumPlannedLossTWD-selected.RoundTripCostsTWD)/10)}
			if guard := signal.OpeningGapGuard; guard != nil {
				decision.Signal.OpeningGapGuard = agentpaper.OpeningGapGuard{ExecutionDate: guard.ExecutionDate, Contract: guard.Contract, PriorClose: guard.PriorClose, MaximumDirectionalGapReturn: guard.MaximumDirectionalGapReturn}
			}
			if binding := signal.Execution; binding != nil {
				decision.Signal.Execution = &agentpaper.SignalExecutionBinding{ExecutionDate: binding.ExecutionDate, Contract: binding.Contract}
			}
		} else {
			decision.Rationale = "Selected strategy has no currently eligible signal; remain cash. " + proposal.Rationale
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
