package agentpaperexecution

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func TestVersionedPortfolioContextBuildsOnlyBoundedNoOrderRehearsal(t *testing.T) {
	root := t.TempDir()
	evidencePath := filepath.Join(root, "workspace", "evidence.yaml")
	if err := os.MkdirAll(filepath.Dir(evidencePath), 0o750); err != nil {
		t.Fatal(err)
	}
	evidenceRaw := []byte("status: frozen\n")
	if err := os.WriteFile(evidencePath, evidenceRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	stateRaw, _ := json.Marshal(map[string]any{"strategy_id": "tmf-bull-test", "version": "0.3.0", "stage": "experimental_paper"})
	statePath := filepath.Join(root, "strategies", "state", "tmf-bull-test", "0.3.0.json")
	if err := os.MkdirAll(filepath.Dir(statePath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(statePath, stateRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	contextValue := PortfolioRuntimeContext{
		SchemaVersion: 1, ContextID: "tmf-portfolio-runtime", Version: "1.0.0", TaskID: "bull-multi-day-rehearsal", Mode: "development", Status: "rehearsal", Product: "TMF",
		StrategyID: "tmf-bull-test", StrategyVersion: "0.3.0", StrategyStage: "experimental_paper", Lane: multidaypaper.MultiDayLane, ExecutionSession: multidaypaper.NightSession,
		MaximumContracts: 1, PlannedLossTWD: 6000, RoundTripCostsTWD: 160, StopDistancePoints: 584, MaximumHoldingDays: 20,
		RegimePolicy: multidaypaper.ExitOutsideHeldRegimes, HeldRegimes: []string{"Bull"}, RegimeThreshold: .7, OvernightStressTWD: 6000,
		OperationalReleaseID: "paper-release", StrategyStateReference: PortfolioEvidenceRef{Path: "strategies/state/tmf-bull-test/0.3.0.json", SHA256: digestPortfolioBytes(stateRaw)}, RepositoryEvidence: []PortfolioEvidenceRef{{Path: "workspace/evidence.yaml", SHA256: digestPortfolioBytes(evidenceRaw)}},
		Simulation: true, BrokerOrders: false, AutomationInitialState: "PAUSED", LiveEffect: "none",
	}
	contextPath := filepath.Join(root, "workspace", "context", "portfolio-runtime.json")
	if err := os.MkdirAll(filepath.Dir(contextPath), 0o750); err != nil {
		t.Fatal(err)
	}
	writePortfolioJSON(t, contextPath, contextValue)
	loaded, err := LoadPortfolioRuntimeContext(contextPath, root)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = LoadActivePortfolioRuntimeContext(contextPath, root); err == nil {
		t.Fatal("rehearsal Context obtained active Paper authority")
	}
	now := time.Date(2026, 9, 22, 15, 0, 0, 0, taipei())
	signalPath := filepath.Join(root, "signal.json")
	writePortfolioJSON(t, signalPath, PortfolioSignal{SchemaVersion: 1, StrategyID: contextValue.StrategyID, StrategyVersion: contextValue.StrategyVersion, TradingDate: "2026-09-23", ContractID: "TMF202610", Side: Buy, ObservedAt: now, Regime: "Bull", RegimeConfidence: .8, Simulation: true, LiveEffect: "none"})
	signal, err := LoadPortfolioSignal(signalPath, loaded, now)
	if err != nil {
		t.Fatal(err)
	}
	request, err := loaded.OpenRequest(signal, 45_000, multidaypaper.PortfolioLimits{})
	if err != nil || request.Opening.Lane != multidaypaper.MultiDayLane || request.Opening.MaximumHoldingDays != 20 || request.Risk.Order.PlannedLossTWD != 6000 || request.Risk.Order.ProtectiveStopTWD != 44_416 || !request.Risk.Order.OvernightPosition || !request.Risk.Stress.Passed {
		t.Fatalf("request=%+v err=%v", request, err)
	}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(now, 370_000, map[string]int{}), portfolioSnapshot(now, 370_000, map[string]int{})}}
	store := &portfolioStoreFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: loaded.OperationalReleaseID, CycleID: "agent-paper-20260923", SourceSHA256: loaded.sha256, Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.RehearseOpen(context.Background(), PortfolioOpenCommand{ClientOrderID: "agent-paper-20260923-multi-day-entry", TradingDate: signal.TradingDate, Calendar: &calendar, Risk: request})
	if err != nil || result.State != "prepared_no_submit" || result.PendingOrder || broker.submitted || len(store.ledger.State.Positions) != 0 {
		t.Fatalf("result=%+v broker=%+v ledger=%+v err=%v", result, broker, store.ledger, err)
	}

	contextValue.StrategyStage = "backtested"
	writePortfolioJSON(t, contextPath, contextValue)
	if _, err = LoadPortfolioRuntimeContext(contextPath, root); err == nil {
		t.Fatal("a backtested-only strategy obtained Runtime rehearsal authority")
	}

	contextValue.StrategyStage = "experimental_paper"
	contextValue.Mode = "paper"
	contextValue.Status = "active"
	contextValue.BrokerOrders = true
	contextValue.AutomationInitialState = "ACTIVE"
	activePath := filepath.Join(root, "workspace", "automation", "runtime-control", "contexts", "portfolio-runtime.json")
	if err := os.MkdirAll(filepath.Dir(activePath), 0o750); err != nil {
		t.Fatal(err)
	}
	writePortfolioJSON(t, activePath, contextValue)
	active, err := LoadActivePortfolioRuntimeContext(activePath, root)
	if err != nil || !active.BrokerOrders || active.Mode != "paper" || active.Status != "active" {
		t.Fatalf("active Paper Context was not loaded: context=%+v err=%v", active, err)
	}
	if _, err = LoadPortfolioRuntimeContext(activePath, root); err == nil {
		t.Fatal("active Paper Context was accepted by the no-order rehearsal loader")
	}
}

func TestCheckedInSectorPortfolioRehearsalContextBindsFrozenStrategyFacts(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "workspace", "context", "tmf-sector-relative-portfolio-runtime-rehearsal-0.1.0.json")
	value, err := LoadPortfolioRuntimeContext(path, root)
	if err != nil {
		t.Fatal(err)
	}
	if value.StrategyID != "tmf-sector-relative-sideway-reversal-provisional" || value.StrategyVersion != "0.1.0" || value.StrategyStage != "provisional_paper" || value.Lane != multidaypaper.DayLane || value.ExecutionSession != multidaypaper.DaySession || value.PlannedLossTWD != 3960 || value.StopDistancePoints != 380 || value.RoundTripCostsTWD != 160 || value.BrokerOrders || value.AutomationInitialState != "PAUSED" {
		t.Fatalf("checked-in rehearsal context drifted: %+v", value)
	}
}

func writePortfolioJSON(t *testing.T, path string, value any) {
	t.Helper()
	raw, err := json.MarshalIndent(value, "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
}
