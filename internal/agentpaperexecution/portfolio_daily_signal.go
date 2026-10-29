package agentpaperexecution

import (
	"path/filepath"
	"reflect"
	"slices"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// PortfolioSignalFromDailyLeg converts one leg of an already-validated daily
// selection into the shared portfolio signal contract. It does not select a
// strategy, alter the side, or create new evidence; the leg must be one of the
// accepted Decision's own legs.
func PortfolioSignalFromDailyLeg(decisionPath, decisionSHA string, context PortfolioRuntimeContext, decision agentpaper.Decision, leg agentpaper.DecisionLeg, input agentpaper.InputSnapshot, proposal agentpaper.DailyProposal) (PortfolioSignal, error) {
	if context.validate(false) != nil || context.sha256 == "" || decision.Action != agentpaper.ActionEnter || decision.Phase != agentpaper.PhasePremarket || !decisionHasLeg(decision, leg) || leg.Strategy.ID != context.StrategyID || leg.Strategy.Version != context.StrategyVersion || leg.Strategy.Stage != context.StrategyStage || decision.TradingDate != input.TradingDate || decision.TradingDate != proposal.TradingDate || proposal.Regime == nil || !sha256Pattern.MatchString(decisionSHA) || decisionPath == "" {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	identity := leg.Signal.ExecutionIdentity()
	contractID := "TMF" + identity.Contract
	if identity.ExecutionDate != decision.TradingDate || !validPortfolioContractID(contractID) || !slices.Contains(context.HeldRegimes, proposal.Regime.Direction) || proposal.Regime.Confidence < context.RegimeThreshold || proposal.Regime.Confidence > 1 {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	side := Buy
	if leg.Side == agentpaper.SideSell {
		side = Sell
	} else if leg.Side != agentpaper.SideBuy {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	return PortfolioSignal{
		SchemaVersion: 1, StrategyID: context.StrategyID, StrategyVersion: context.StrategyVersion,
		TradingDate: decision.TradingDate, ContractID: contractID, Side: side, ObservedAt: input.IssuedAt,
		Regime: proposal.Regime.Direction, RegimeConfidence: proposal.Regime.Confidence, Simulation: true, LiveEffect: "none",
		path: filepath.ToSlash(decisionPath), sha256: decisionSHA,
	}, nil
}

func decisionHasLeg(decision agentpaper.Decision, leg agentpaper.DecisionLeg) bool {
	for _, candidate := range decision.Legs {
		if reflect.DeepEqual(candidate, leg) {
			return true
		}
	}
	return false
}
