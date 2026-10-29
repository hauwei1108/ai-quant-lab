package paperday

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

// regimeObservationTimeout bounds the two read-only Market Tool calls behind
// the deterministic regime; without an observed regime no strategy is
// evaluated and the day is cash.
const regimeObservationTimeout = 60 * time.Second

// runDailySelectionWorker produces the premarket or intraday proposal for the
// daily roster. In runtime mode the Runtime itself observes the deterministic
// regime and lets every allowed strategy judge the day; the fallback mode
// writes the bounded cash (or flatten) proposal with its explicit reason. No
// mode can reach the Broker, Risk or the canonical SQLite.
func runDailySelectionWorker(ctx context.Context, config WorkerConfig, snapshot agentpaper.InputSnapshot, inputSHA string) (ProposalResult, error) {
	var err error
	if err = os.MkdirAll(filepath.Dir(config.OutputPath), 0o700); err != nil {
		return ProposalResult{}, err
	}
	if err = removeWorkerOutput(config.OutputPath); err != nil {
		return ProposalResult{}, err
	}
	reason := config.FallbackReason
	if reason == "" {
		reason = "chooser_unavailable"
	}
	if !agentpaper.ValidFallbackReason(reason) {
		return ProposalResult{}, agentpaper.ErrInvalidDecision
	}
	rationale := "Runtime did not produce a usable strategy intent proposal; remain cash."
	if reason == "selection_rejected" {
		rationale = "Runtime failed to accept or evaluate the strategy intents; remain cash."
	}
	if reason == "deadline" {
		rationale = "No accepted selection at the daily deadline; remain cash."
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: snapshot.TradingDate, Phase: config.Phase, Action: "cash", Rationale: rationale, InputSHA256: inputSHA, FallbackReason: reason}
	if config.Phase == agentpaper.PhaseIntraday {
		proposal.Action = "flatten"
		proposal.Rationale = "Intraday advice unavailable; execution still follows the frozen strategy."
	}
	if snapshot.CashOnlyReason != "" {
		config.Mode = ProposalModeFallback
		proposal.Rationale = "No new risk: " + snapshot.CashOnlyReason + "."
		proposal.FallbackReason = "input_unavailable"
	}
	if snapshot.Selection.IsCash() && config.Phase == agentpaper.PhasePremarket {
		config.Mode = ProposalModeFallback
		proposal.Rationale = "Owner selected cash for this trading day."
		proposal.FallbackReason = ""
	}
	if config.Mode == ProposalModeRuntime {
		switch config.Phase {
		case agentpaper.PhaseIntraday:
			// Independent strategies hold their own frozen signal through the
			// session; there is no intraday chooser to advise otherwise.
			proposal.FallbackReason = ""
			proposal.Rationale = "Independent strategies hold through the session; no intraday advice exists."
			if snapshot.Strategy.ID != "" {
				proposal.Action, proposal.StrategyID, proposal.StrategyVersion = "hold", snapshot.Strategy.ID, snapshot.Strategy.Version
			}
		default:
			proposal, err = runtimeIntentProposal(ctx, config, snapshot, inputSHA)
			if err != nil {
				return ProposalResult{}, err
			}
		}
	}
	if err = proposal.Validate(snapshot, inputSHA); err != nil {
		return ProposalResult{}, err
	}
	raw, err := json.Marshal(proposal)
	if err != nil {
		return ProposalResult{}, err
	}
	if err = os.WriteFile(config.OutputPath, append(raw, '\n'), 0o440); err != nil {
		return ProposalResult{}, err
	}
	sha, err := fileSHA256(config.OutputPath)
	if err != nil {
		return ProposalResult{}, err
	}
	return ProposalResult{Phase: config.Phase, Action: agentpaper.Action(proposal.Action), Mode: config.Mode, SHA256: sha, Simulation: true, LiveEffect: "none", IntentCount: len(proposal.Intents), NetTarget: proposal.NetTarget}, nil
}

// runtimeIntentProposal is the Runtime's own premarket judgement: observe the
// deterministic regime once, evaluate every allowed frozen strategy against it
// and derive the bounded proposal. An unobservable regime is explicit cash.
func runtimeIntentProposal(ctx context.Context, config WorkerConfig, snapshot agentpaper.InputSnapshot, inputSHA string) (agentpaper.DailyProposal, error) {
	observe := config.ObserveRegime
	if observe == nil {
		observe = func(ctx context.Context, root, tradingDate string) RegimeShadowObservation {
			return ObserveRegimeShadow(ctx, root, tradingDate, nil, nil)
		}
	}
	regimeCtx, cancel := context.WithTimeout(ctx, regimeObservationTimeout)
	regime := observe(regimeCtx, config.RepositoryRoot, snapshot.TradingDate)
	cancel()
	artifact, ok := RegimeArtifact(snapshot, regime)
	if !ok {
		reason := regime.Reason
		if reason == "" {
			reason = "regime_market_root_unbound"
		}
		return agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: snapshot.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "Deterministic Market Regime unavailable (" + reason + "); remain cash.", InputSHA256: inputSHA, FallbackReason: "regime_unavailable"}, nil
	}
	evaluate := config.Evaluate
	if evaluate == nil {
		runner, err := toolclient.NewProductionAdapter(config.RepositoryRoot)
		if err != nil {
			return agentpaper.DailyProposal{}, err
		}
		evaluate = strategypapereval.NewAdapter(runner)
	}
	intents, err := ComputeStrategyIntents(ctx, StrategyIntentInputs{Root: config.RepositoryRoot, Snapshot: snapshot, Regime: regime, Evaluate: evaluate})
	if errors.Is(err, ErrIntentEvaluationUnavailable) {
		return agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: snapshot.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "A roster strategy's frozen signal could not be calculated; the day fails closed to cash.", InputSHA256: inputSHA, FallbackReason: "evaluation_unavailable"}, nil
	}
	if err != nil {
		return agentpaper.DailyProposal{}, err
	}
	return IntentProposal(snapshot, inputSHA, artifact, intents), nil
}
