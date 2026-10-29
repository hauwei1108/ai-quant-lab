package agentpaperexecution

import (
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

func TestDailySelectionConvertsWithoutChangingStrategySideOrRegime(t *testing.T) {
	now := time.Date(2026, 9, 23, 8, 15, 0, 0, taipei())
	contextValue := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "daily-strategy", Mode: "paper", Status: "active", Product: "TMF",
		StrategyID: "daily", StrategyVersion: "1.0.0", StrategyStage: "experimental_paper", Lane: multidaypaper.DayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 1,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Sideway"}, RegimeThreshold: .7,
		OperationalReleaseID: "paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/daily/1.0.0.json", SHA256: strings.Repeat("a", 64)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: strings.Repeat("b", 64)}},
		Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none", path: "workspace/context/daily.json", sha256: strings.Repeat("c", 64),
	}
	binding := agentpaper.StrategyBinding{ID: "daily", Version: "1.0.0", Stage: "experimental_paper"}
	leg := agentpaper.DecisionLeg{Strategy: binding, Side: agentpaper.SideSell, Signal: agentpaper.SignalBinding{Execution: &agentpaper.SignalExecutionBinding{ExecutionDate: "2026-09-23", Contract: "202610"}}}
	decision := agentpaper.Decision{SchemaVersion: 3, CycleID: "agent-paper-20260923", TradingDate: "2026-09-23", Phase: agentpaper.PhasePremarket, IssuedAt: now, Action: agentpaper.ActionEnter, Legs: []agentpaper.DecisionLeg{leg}}
	input := agentpaper.InputSnapshot{TradingDate: "2026-09-23", IssuedAt: now}
	proposal := agentpaper.DailyProposal{TradingDate: "2026-09-23", Phase: agentpaper.PhasePremarket, StrategyID: "daily", StrategyVersion: "1.0.0", Regime: &papercontract.MarketRegime{Direction: "Sideway", Confidence: .8}}
	signal, err := PortfolioSignalFromDailyLeg("sqlite://agent-paper/agent-paper-20260923/premarket", strings.Repeat("d", 64), contextValue, decision, leg, input, proposal)
	if err != nil || signal.Side != Sell || signal.ContractID != "TMF202610" || signal.Regime != "Sideway" || signal.RegimeConfidence != .8 || signal.sha256 != strings.Repeat("d", 64) {
		t.Fatalf("signal=%+v err=%v", signal, err)
	}
	proposal.Regime.Direction = "Bull"
	if _, err = PortfolioSignalFromDailyLeg("sqlite://agent-paper/agent-paper-20260923/premarket", strings.Repeat("d", 64), contextValue, decision, leg, input, proposal); err == nil {
		t.Fatal("daily selection changed to a regime outside the strategy Context")
	}
	proposal.Regime.Direction = "Sideway"
	foreign := leg
	foreign.Side = agentpaper.SideBuy
	if _, err = PortfolioSignalFromDailyLeg("sqlite://agent-paper/agent-paper-20260923/premarket", strings.Repeat("d", 64), contextValue, decision, foreign, input, proposal); err == nil {
		t.Fatal("a leg absent from the accepted Decision converted")
	}
}
