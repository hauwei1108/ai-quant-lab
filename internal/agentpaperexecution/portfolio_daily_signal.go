package agentpaperexecution

import (
	"path/filepath"
	"slices"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

// PortfolioSignalFromDailySelection converts an already-validated daily
// selection into the shared portfolio signal contract. It does not select a
// strategy, alter the side, or create new evidence.
func PortfolioSignalFromDailySelection(decisionPath, decisionSHA string, context PortfolioRuntimeContext, decision agentpaper.Decision, input agentpaper.InputSnapshot, proposal agentpaper.DailyProposal) (PortfolioSignal, error) {
	if context.validate(false) != nil || context.sha256 == "" || decision.Action != agentpaper.ActionEnter || decision.Phase != agentpaper.PhasePremarket || decision.Strategy.ID != context.StrategyID || decision.Strategy.Version != context.StrategyVersion || decision.Strategy.Stage != context.StrategyStage || decision.TradingDate != input.TradingDate || decision.TradingDate != proposal.TradingDate || proposal.Regime == nil || proposal.StrategyID != decision.Strategy.ID || proposal.StrategyVersion != decision.Strategy.Version || !sha256Pattern.MatchString(decisionSHA) || decisionPath == "" {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	identity := decision.Signal.ExecutionIdentity()
	contractID := "TMF" + identity.Contract
	if identity.ExecutionDate != decision.TradingDate || !validPortfolioContractID(contractID) || !slices.Contains(context.HeldRegimes, proposal.Regime.Direction) || proposal.Regime.Confidence < context.RegimeThreshold || proposal.Regime.Confidence > 1 {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	side := Buy
	if decision.Side == agentpaper.SideSell {
		side = Sell
	} else if decision.Side != agentpaper.SideBuy {
		return PortfolioSignal{}, ErrInvalidRequest
	}
	return PortfolioSignal{
		SchemaVersion: 1, StrategyID: context.StrategyID, StrategyVersion: context.StrategyVersion,
		TradingDate: decision.TradingDate, ContractID: contractID, Side: side, ObservedAt: input.IssuedAt,
		Regime: proposal.Regime.Direction, RegimeConfidence: proposal.Regime.Confidence, Simulation: true, LiveEffect: "none",
		path: filepath.ToSlash(decisionPath), sha256: decisionSHA,
	}, nil
}
