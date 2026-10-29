package agentpaperexecution

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func TestActivePortfolioProgramBindsOnlyExactActiveStrategyContexts(t *testing.T) {
	root := t.TempDir()
	evidencePath := filepath.Join(root, "workspace", "evidence.yaml")
	if err := os.MkdirAll(filepath.Dir(evidencePath), 0o750); err != nil {
		t.Fatal(err)
	}
	evidenceRaw := []byte("status: frozen\n")
	if err := os.WriteFile(evidencePath, evidenceRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	stateRaw, _ := json.Marshal(map[string]any{"strategy_id": "tmf-program-test", "version": "1.0.0", "stage": "experimental_paper"})
	statePath := filepath.Join(root, "strategies", "state", "tmf-program-test", "1.0.0.json")
	if err := os.MkdirAll(filepath.Dir(statePath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(statePath, stateRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	strategyPath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "tmf-program-test.json")
	if err := os.MkdirAll(filepath.Dir(strategyPath), 0o750); err != nil {
		t.Fatal(err)
	}
	strategy := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "tmf-program-test-task", Mode: "paper", Status: "active", Product: "TMF",
		StrategyID: "tmf-program-test", StrategyVersion: "1.0.0", StrategyStage: "experimental_paper", Lane: multidaypaper.DayLane, ExecutionSession: multidaypaper.DaySession,
		MaximumContracts: 1, PlannedLossTWD: 3960, RoundTripCostsTWD: 160, StopDistancePoints: 380, MaximumHoldingDays: 1,
		RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, HeldRegimes: []string{"Sideway"}, RegimeThreshold: .7,
		OperationalReleaseID: "portfolio-paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/tmf-program-test/1.0.0.json", SHA256: digestPortfolioBytes(stateRaw)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: digestPortfolioBytes(evidenceRaw)}},
		Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	}
	writePortfolioJSON(t, strategyPath, strategy)
	strategyRaw, _ := os.ReadFile(strategyPath)
	programPath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "tmf-portfolio-program.json")
	now := time.Date(2026, 9, 23, 8, 47, 0, 0, taipei())
	image := "sha256:" + "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	decisionPath := filepath.Join(root, "workspace", "decisions", "limits.md")
	if err := os.MkdirAll(filepath.Dir(decisionPath), 0o750); err != nil {
		t.Fatal(err)
	}
	decisionRaw := []byte("Owner contract-cap Decision fixture\n")
	if err := os.WriteFile(decisionPath, decisionRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	writePortfolioJSON(t, programPath, PortfolioProgramContext{
		MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumTotalPlannedLossTWD: 16000, LimitsDecision: PortfolioEvidenceRef{Path: "workspace/decisions/limits.md", SHA256: digestPortfolioBytes(decisionRaw)},
		SchemaVersion: 1, ContextID: "tmf-portfolio-program", Version: "1.1.0", TaskID: "tmf-portfolio-paper", Mode: "paper", Status: "active", Product: "TMF", OperationalReleaseID: "portfolio-paper-release",
		ExactImageDigest: image, NotBefore: now.Add(-time.Hour), ExpiresAt: now.AddDate(1, 0, 0), StrategyContexts: []PortfolioEvidenceRef{{Path: "workspace/automation/runtime-control/contexts/tmf-program-test.json", SHA256: digestPortfolioBytes(strategyRaw)}}, Simulation: true, BrokerOrders: true, AutomationInitialState: "ACTIVE", LiveEffect: "none",
	})
	program, err := LoadActivePortfolioProgramContext(programPath, root, image, now)
	if err != nil || !program.OwnsTask(strategy.TaskID) || program.Limits() != (multidaypaper.PortfolioLimits{MaximumDayContracts: 4, MaximumAccountContracts: 5, MaximumPlannedLossTWD: 16000}) {
		t.Fatalf("program=%+v err=%v", program, err)
	}
	if slot, ok := program.Slot(strategy.StrategyID, strategy.StrategyVersion); !ok || slot != 1 {
		t.Fatalf("slot=%d ok=%v", slot, ok)
	}
	loaded, ok := program.Strategy(strategy.StrategyID, strategy.StrategyVersion)
	if !ok || loaded.StrategyID != strategy.StrategyID {
		t.Fatalf("active strategy missing: %+v", loaded)
	}
	if _, err = LoadActivePortfolioProgramContext(programPath, root, "sha256:"+"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", now); err == nil {
		t.Fatal("program accepted a different running image")
	}
	if _, err = LoadActivePortfolioProgramContext(programPath, root, image, now.AddDate(2, 0, 0)); err == nil {
		t.Fatal("expired program remained active")
	}
	safety, err := LoadPortfolioProgramForRiskReduction(programPath, root, image, now.AddDate(2, 0, 0))
	if err != nil || !safety.RiskReducingOnly() || safety.SHA256() != program.SHA256() || program.RiskReducingOnly() {
		t.Fatalf("expiry changed the frozen binding or opened the safety scope: %+v %v", safety, err)
	}
	for _, at := range []time.Time{{}, now.Add(-2 * time.Hour)} {
		if _, err := LoadPortfolioProgramForRiskReduction(programPath, root, image, at); err == nil {
			t.Fatal("safety loader accepted an unknown or pre-authority time")
		}
	}
	if _, err := LoadPortfolioProgramForRiskReduction(programPath, root, image+"0", now); err == nil {
		t.Fatal("safety loader accepted another image")
	}
	programRaw, _ := os.ReadFile(programPath)
	for name, mutate := range map[string]func(*PortfolioProgramContext){
		"live":           func(c *PortfolioProgramContext) { c.Mode = "live" },
		"inactive":       func(c *PortfolioProgramContext) { c.Status = "inactive" },
		"simulation_off": func(c *PortfolioProgramContext) { c.Simulation = false },
		"live_effect":    func(c *PortfolioProgramContext) { c.LiveEffect = "orders" },
		"strategy_hash":  func(c *PortfolioProgramContext) { c.StrategyContexts[0].SHA256 = "bad" },
		"invalid_lease":  func(c *PortfolioProgramContext) { c.ExpiresAt = c.NotBefore },
		"old_version":    func(c *PortfolioProgramContext) { c.Version = "1.0.0" },
		"no_limits":      func(c *PortfolioProgramContext) { c.MaximumDayContracts = 0 },
		"account_cap":    func(c *PortfolioProgramContext) { c.MaximumAccountContracts = c.MaximumDayContracts + 2 },
		"decision_hash":  func(c *PortfolioProgramContext) { c.LimitsDecision.SHA256 = strings.Repeat("0", 64) },
		"decision_path":  func(c *PortfolioProgramContext) { c.LimitsDecision.Path = "rules/limits.md" },
	} {
		t.Run(name, func(t *testing.T) {
			var invalid PortfolioProgramContext
			if err := json.Unmarshal(programRaw, &invalid); err != nil {
				t.Fatal(err)
			}
			mutate(&invalid)
			writePortfolioJSON(t, programPath, invalid)
			if _, err := LoadPortfolioProgramForRiskReduction(programPath, root, image, now); err == nil {
				t.Fatal("safety scope relaxed a binding other than expiry")
			}
		})
	}
	if err := os.WriteFile(programPath, programRaw, 0600); err != nil {
		t.Fatal(err)
	}
	signalPath := filepath.Join(root, "signal.json")
	writePortfolioJSON(t, signalPath, PortfolioSignal{SchemaVersion: 1, StrategyID: strategy.StrategyID, StrategyVersion: strategy.StrategyVersion, TradingDate: "2026-09-23", ContractID: "TMF202610", Side: Buy, ObservedAt: now.Add(-time.Minute), Regime: "Sideway", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	selected, signal, err := LoadPortfolioSignalForProgram(signalPath, program, now)
	if err != nil || selected.StrategyID != strategy.StrategyID || signal.ContractID != "TMF202610" {
		t.Fatalf("selected=%+v signal=%+v err=%v", selected, signal, err)
	}
	if _, _, err := LoadPortfolioSignalForProgram(signalPath, safety, now); err == nil {
		t.Fatal("risk reduction scope admitted a new strategy Signal")
	}

	strategy.Status = "rehearsal"
	strategy.Mode = "development"
	strategy.BrokerOrders = false
	strategy.AutomationInitialState = "PAUSED"
	writePortfolioJSON(t, strategyPath, strategy)
	if _, err = LoadActivePortfolioProgramContext(programPath, root, image, now); err == nil {
		t.Fatal("changed or rehearsal strategy Context remained active through the program")
	}
	if _, err = LoadPortfolioProgramForRiskReduction(programPath, root, image, now); err == nil {
		t.Fatal("safety loader accepted a changed strategy Context")
	}
}
