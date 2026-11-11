package paperday

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

// RuntimeRegimeDecider names the deterministic Runtime as the Market Regime
// authority in every artifact the premarket worker writes.
const RuntimeRegimeDecider = "Runtime"

// intentToolTimeout bounds one strategy's read-only signal calculation so a
// slow candidate cannot consume the whole premarket window; the others still
// get their own budget.
const intentToolTimeout = 90 * time.Second

// StrategyIntentInputs is what the Runtime needs to let every frozen roster
// strategy judge the day on its own: the snapshot the Owner's selection and
// eligibility came from, the observed deterministic regime and the read-only
// signal seam. Nothing here can place an order or touch Risk.
type StrategyIntentInputs struct {
	Root     string
	Snapshot agentpaper.InputSnapshot
	Regime   RegimeShadowObservation
	Evaluate runtimeintegration.PaperEvaluationSource
}

// RegimeArtifact turns the observed deterministic regime into the Market
// Regime artifact bound to the TX market root the snapshot fingerprinted.
func RegimeArtifact(snapshot agentpaper.InputSnapshot, regime RegimeShadowObservation) (*papercontract.MarketRegime, bool) {
	if regime.Status != "observed" || regime.SpecVersion != RegimeSpecVersion || regime.SpecSHA256 != regimeShadowSpecSHA256 {
		return nil, false
	}
	for _, root := range snapshot.MarketRoots {
		if root.Path == agentpaper.ActiveDailyRegimeMarketRoot {
			return &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: snapshot.TradingDate, Product: "TMF", Session: "day", Direction: regime.Direction, Volatility: regime.Volatility, Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: RuntimeRegimeDecider, Evidence: []papercontract.Evidence{{Type: "market_root", Path: root.Path, SHA256: root.SHA256}}}, true
		}
	}
	return nil, false
}

// writeRegimeArtifact stores the regime under the day's calculations directory
// keyed by its own hash, so the worker, the receiver and the ledger all hand
// `strategy evaluate` byte-identical input. A different artifact under the same
// hash name is a conflict, never overwritten.
func writeRegimeArtifact(root, tradingDate string, regime *papercontract.MarketRegime) (string, error) {
	raw, err := json.Marshal(regime)
	if err != nil {
		return "", err
	}
	directory := filepath.Join(root, "workspace", "automation", "agent-paper-inbox", tradingDate, "calculations")
	if err = os.MkdirAll(directory, 0o750); err != nil {
		return "", err
	}
	digest := sha256.Sum256(raw)
	path := filepath.Join(directory, "regime-"+hex.EncodeToString(digest[:])+".json")
	if existing, readErr := os.ReadFile(path); readErr == nil {
		if !bytes.Equal(existing, raw) {
			return "", agentpaper.ErrInvalidDecision
		}
	} else if !os.IsNotExist(readErr) {
		return "", readErr
	} else if err = os.WriteFile(path, raw, 0o440); err != nil {
		return "", err
	}
	relative, err := filepath.Rel(root, path)
	if err != nil {
		return "", err
	}
	return filepath.ToSlash(relative), nil
}

// ErrIntentEvaluationUnavailable means one allowed strategy's frozen signal
// could not be calculated. Every strategy now trades its own lot, so only that
// strategy stays flat for the day; the others keep their own intents.
var ErrIntentEvaluationUnavailable = errors.New("strategy intent evaluation unavailable")

// ComputeStrategyIntents evaluates every roster candidate the snapshot allows
// against the deterministic regime. Each candidate yields exactly one intent:
// an ineligible or excluded one is flat with its reason, and only a
// Paper-eligible long or short signal with a positive protective stop carries
// one contract. A strategy whose calculation fails is flat with reason
// evaluation_unavailable.
// The order is the roster order, which is also the order the representative
// is chosen in.
func ComputeStrategyIntents(ctx context.Context, in StrategyIntentInputs) ([]agentpaper.StrategyIntent, error) {
	regime, ok := RegimeArtifact(in.Snapshot, in.Regime)
	if !ok {
		return nil, agentpaper.ErrInvalidDecision
	}
	regimePath, err := writeRegimeArtifact(in.Root, in.Snapshot.TradingDate, regime)
	if err != nil {
		return nil, err
	}
	selection := in.Snapshot.Selection
	intents := make([]agentpaper.StrategyIntent, 0, len(in.Snapshot.Candidates))
	for _, candidate := range in.Snapshot.Candidates {
		intent := agentpaper.StrategyIntent{Strategy: candidate.Strategy, Side: "flat"}
		switch {
		case !candidate.Eligible:
			intent.Reason = firstReason(candidate.Reason, "candidate_ineligible")
		case selection.IsCash():
			intent.Reason = "manual_cash"
		case in.Evaluate == nil || strings.TrimSpace(candidate.SignalConfig.Path) == "":
			intent.Reason = "evaluation_unavailable"
		default:
			intent, err = evaluateIntent(ctx, in, candidate, regimePath)
			if errors.Is(err, ErrIntentEvaluationUnavailable) {
				intent = agentpaper.StrategyIntent{Strategy: candidate.Strategy, Side: "flat", Reason: "evaluation_unavailable"}
			} else if err != nil {
				return nil, err
			}
		}
		intents = append(intents, intent)
	}
	return intents, nil
}

func evaluateIntent(ctx context.Context, in StrategyIntentInputs, candidate agentpaper.DailyCandidate, regimePath string) (agentpaper.StrategyIntent, error) {
	intent := agentpaper.StrategyIntent{Strategy: candidate.Strategy, Side: "flat"}
	if ctx.Err() != nil {
		return intent, fmt.Errorf("%w: %s budget exhausted", ErrIntentEvaluationUnavailable, candidate.Strategy.ID)
	}
	identity := runtimeintegration.StrategyIdentity{ID: candidate.Strategy.ID, Version: candidate.Strategy.Version, DefinitionPath: filepath.ToSlash(filepath.Join("strategies", "library", candidate.Strategy.ID, candidate.Strategy.Version+".yaml"))}
	evaluateCtx, cancel := context.WithTimeout(ctx, intentToolTimeout)
	result, err := in.Evaluate.EvaluatePaper(evaluateCtx, runtimeintegration.PaperEvaluationRequest{EvaluationRequest: runtimeintegration.EvaluationRequest{Identity: identity, Product: "TMF", Session: "day", AsOf: in.Snapshot.TradingDate, ConfigPath: candidate.SignalConfig.Path}, MarketRegimePath: regimePath})
	cancel()
	if err != nil || result.Authority != runtimeintegration.PaperReadOnlyAuthority() || result.Identity != identity || result.AsOf != in.Snapshot.TradingDate {
		return intent, fmt.Errorf("%w: %s evaluation failed", ErrIntentEvaluationUnavailable, candidate.Strategy.ID)
	}
	signal := result.Signal
	intent.SignalID, intent.ArtifactSHA256, intent.RawSignal = signal.ID, signal.ArtifactSHA256, signal.Raw
	if !result.PortfolioEligible {
		intent.Reason = "portfolio_ineligible"
		return intent, nil
	}
	if signal.Effective != "long" && signal.Effective != "short" {
		intent.Reason = "signal_not_triggered"
		return intent, nil
	}
	if signal.OpeningGapGuard == nil && signal.Execution == nil || signal.ProtectiveStopDistancePoints <= 0 {
		intent.Reason = "signal_binding_incomplete"
		return intent, nil
	}
	intent.Side, intent.Contracts = signal.Effective, 1
	intent.ProtectiveStopDistancePoints = math.Min(signal.ProtectiveStopDistancePoints, (candidate.MaximumPlannedLossTWD-candidate.RoundTripCostsTWD)/10)
	return intent, nil
}

func firstReason(values ...string) string {
	for _, value := range values {
		if value != "" {
			return value
		}
	}
	return ""
}

// IntentProposal records every strategy's own intent. A day with any long or
// short intent is a select whose representative is the first strategy on the
// net side, or the first non-flat strategy when the intents offset exactly;
// the Decision receiver then recalculates every non-flat intent as its own leg.
// A day with only flat intents is cash.
func IntentProposal(snapshot agentpaper.InputSnapshot, inputSHA string, regime *papercontract.MarketRegime, intents []agentpaper.StrategyIntent) agentpaper.DailyProposal {
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: snapshot.TradingDate, Phase: agentpaper.PhasePremarket, Action: "cash", Intents: intents, NetTarget: agentpaper.NetIntentTarget(intents), InputSHA256: inputSHA}
	longs, shorts := 0, 0
	for index := range intents {
		switch intents[index].Side {
		case "long":
			longs++
		case "short":
			shorts++
		}
	}
	summary := intentSummary(longs, shorts, len(intents))
	representative, ok := agentpaper.RepresentativeIntent(intents)
	if !ok {
		// A cash day still carries the Regime: the Host's own entry rules
		// (E1, T1, B1, D1) read it from the accepted premarket decision, and
		// without it every all-flat day left them regime_unavailable
		// (observed on the first judgment record, 2026-11-11).
		proposal.Regime = regime
		proposal.Rationale = "Every strategy is flat today; remain cash. " + summary
		return proposal
	}
	proposal.Action, proposal.StrategyID, proposal.StrategyVersion, proposal.Regime = "select", representative.Strategy.ID, representative.Strategy.Version, regime
	proposal.Rationale = "Each strategy trades its own lot; the account holds only their net of " + strconv.Itoa(proposal.NetTarget) + ". " + summary
	return proposal
}

func intentSummary(longs, shorts, total int) string {
	return "Intents: " + strconv.Itoa(longs) + " long, " + strconv.Itoa(shorts) + " short, " + strconv.Itoa(total-longs-shorts) + " flat of " + strconv.Itoa(total) + " roster strategies."
}
