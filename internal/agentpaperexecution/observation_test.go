package agentpaperexecution

import (
	"context"
	"encoding/json"
	"math"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

func TestPaperPositionObservationUsesDailyCycleAndPreservesActiveSessionContext(t *testing.T) {
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	nowValue := time.Date(2026, 8, 25, 8, 50, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	var observedCycleID string
	var observationHost *fakeHostTool
	sessionBroker, err := NewShioajiBroker(ShioajiBrokerConfig{
		RepositoryRoot: root,
		WorkspaceRoot:  workspace,
		CycleID:        "agent-paper-20260825",
		TaskID:         "active-paper-task",
		Now:            func() time.Time { return nowValue },
		HostTool:       &fakeHostTool{},
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sessionBroker.Cleanup() })

	newBroker := func(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
		observedCycleID = config.CycleID
		output := filepath.Join(workspace, "risk", "snapshots", config.CycleID+"-simulation-"+nowValue.Format("20060102T150405.000000000")+".json")
		if err := os.MkdirAll(filepath.Dir(output), 0o750); err != nil {
			return nil, err
		}
		snapshot := simulationSnapshot{
			SourceTool:           "broker",
			Verified:             true,
			Simulation:           true,
			AsOf:                 nowValue.Format(time.RFC3339Nano),
			SchemaVersion:        1,
			SnapshotID:           "status-observation",
			Environment:          "simulation",
			AvailableMargin:      paperriskCapitalTWD,
			Equity:               paperriskCapitalTWD,
			EquityAmount:         paperriskCapitalTWD,
			IdentifiersRedacted:  true,
			ActiveStopConditions: []string{},
			Positions:            []simulationPosition{},
		}
		raw, err := json.Marshal(snapshot)
		if err != nil {
			return nil, err
		}
		if err = os.WriteFile(output, append(raw, '\n'), 0o600); err != nil {
			return nil, err
		}
		relative, relErr := filepath.Rel(workspace, output)
		if relErr != nil {
			return nil, relErr
		}
		envelope, err := json.Marshal(map[string]any{
			"schema_version": "1",
			"tool":           "broker",
			"command":        "simulation-snapshot",
			"status":         "ok",
			"data": map[string]any{
				"production_accessed": false,
				"artifact":            filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative),
			},
		})
		if err != nil {
			return nil, err
		}
		observationHost = &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}}
		config.HostTool = observationHost
		return NewShioajiBroker(config)
	}

	observation, err := observeAgentPaperPosition(context.Background(), root, workspace, "active-paper-task", func() time.Time { return nowValue }, newBroker)
	if err != nil {
		t.Fatal(err)
	}
	if observedCycleID != "agent-paper-20260825" {
		t.Fatalf("cycle ID = %q, want the active daily Paper cycle", observedCycleID)
	}
	if !observation.Verified || observation.Contracts != 0 || !observation.AsOf.Equal(nowValue) {
		t.Fatalf("observation = %#v", observation)
	}
	if len(observationHost.calls) != 1 || slices.Contains(observationHost.calls[0].arguments, "--check-orders") {
		t.Fatalf("position-only observation unexpectedly required order evidence: %#v", observationHost.calls)
	}
	for _, path := range []string{
		filepath.Join(workspace, "automation", "agent-paper-broker-context.json"),
		filepath.Join(workspace, "automation", "agent-paper-market-context.json"),
	} {
		if _, err = os.Stat(path); err != nil {
			t.Fatalf("status observation removed active session context %s: %v", path, err)
		}
	}
}

func TestBrokerSnapshotPreservesVerifiedAccountEquityAcrossTradingDates(t *testing.T) {
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	at := time.Date(2026, 9, 21, 15, 1, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	cycleID := "agent-paper-20260921"
	output := filepath.Join(workspace, "risk", "snapshots", cycleID+"-simulation-"+at.Format("20060102T150405.000000000")+".json")
	if err := os.MkdirAll(filepath.Dir(output), 0o750); err != nil {
		t.Fatal(err)
	}
	source := simulationSnapshot{
		SourceTool: "broker", Verified: true, Simulation: true, AsOf: at.Format(time.RFC3339Nano),
		SchemaVersion: 1, SnapshotID: "broker-account-across-days", Environment: "simulation",
		Equity: 0, EquityAmount: 333_500, AvailableMargin: 301_700, CurrentTotalContracts: 1,
		OrdersVerified: true, OrderCount: 1, ActiveOrderCount: 0, UnknownOrderCount: 0,
		DailyRealizedPNL: 1_250, DailyUnrealizedPNL: 50, IdentifiersRedacted: true,
		ActiveStopConditions: []string{}, Positions: []simulationPosition{{Code: "TMF202609", Direction: "Buy", Quantity: 1, Price: 1_000, LastPrice: 1_005, PNL: 50}},
	}
	raw, err := json.Marshal(source)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(output, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
	relative, err := filepath.Rel(workspace, output)
	if err != nil {
		t.Fatal(err)
	}
	envelope, err := json.Marshal(map[string]any{
		"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok",
		"data": map[string]any{"production_accessed": false, "artifact": filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)},
	})
	if err != nil {
		t.Fatal(err)
	}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{
		RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: cycleID, TaskID: "multi-day-paper",
		Now: func() time.Time { return at }, HostTool: &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}},
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = broker.Cleanup() })
	snapshot, err := broker.Snapshot(context.Background(), cycleID)
	if err != nil {
		t.Fatal(err)
	}
	if snapshot.SnapshotID != source.SnapshotID || snapshot.EquityTWD != 321_300 || snapshot.AvailableMarginTWD != 289_500 || snapshot.AccountHighWaterTWD != 321_300 || snapshot.BrokerEquityTWD != 333_500 || snapshot.BrokerAvailableTWD != 301_700 || snapshot.Position != 1 || snapshot.DailyRealizedPNLTWD != 1_250 || snapshot.DailyUnrealizedPNLTWD != 50 || snapshot.ActiveStopConditions == nil {
		t.Fatalf("mandate and Broker account facts were mixed or lost: %+v", snapshot)
	}
}

func TestSimulationMarginKeepsBrokerFactsObservationOnly(t *testing.T) {
	valid := simulationSnapshot{Equity: 370_000, EquityAmount: 333_500, AvailableMargin: 301_700}
	equity, available, err := simulationMarginFacts(valid)
	if err != nil || equity != 333_500 || available != 301_700 {
		t.Fatalf("margin facts equity=%v available=%v err=%v", equity, available, err)
	}
	zero := valid
	zero.EquityAmount, zero.AvailableMargin = 0, 0
	if equity, available, err = simulationMarginFacts(zero); err != nil || equity != 0 || available != 0 {
		t.Fatalf("zero-valued simulation facts were treated as Paper capital: equity=%v available=%v err=%v", equity, available, err)
	}
	for name, value := range map[string]float64{"negative": -100, "nan": math.NaN(), "infinite": math.Inf(1)} {
		t.Run(name, func(t *testing.T) {
			invalid := valid
			invalid.EquityAmount = value
			if _, _, err = simulationMarginFacts(invalid); err == nil {
				t.Fatal("malformed Broker total equity was accepted")
			}
		})
	}
}

func TestSimulationPaperAccountFactsPreserveDepletedEquityForCloseOnly(t *testing.T) {
	equity, available, err := simulationPaperAccountFacts(-330_000, 0, 0)
	if err != nil || equity != -10_000 || available != 0 {
		t.Fatalf("depleted simulation facts equity=%v available=%v err=%v", equity, available, err)
	}
}

func TestBrokerSnapshotPreservesTwoContractAccountNetForPortfolioReconciliation(t *testing.T) {
	summary, err := simulationTMFAccount([]simulationPosition{
		{Code: "TMF202609", Direction: "Buy", Quantity: 2, Price: 1_000, LastPrice: 1_005, PNL: 100},
	})
	if err != nil || summary.Position != 2 || summary.TotalContracts != 2 || summary.NetByContract["TMF202609"] != 2 {
		t.Fatalf("same-contract two-lane summary=%+v err=%v", summary, err)
	}
	summary, err = simulationTMFAccount([]simulationPosition{
		{Code: "TMF202609", Direction: "Buy", Quantity: 1, Price: 1_000, LastPrice: 1_005, PNL: 50},
		{Code: "TMF202610", Direction: "Buy", Quantity: 1, Price: 1_010, LastPrice: 1_015, PNL: 50},
	})
	if err != nil || summary.Position != 2 || summary.TotalContracts != 2 || len(summary.NetByContract) != 2 || summary.Contract != "" {
		t.Fatalf("cross-contract two-lane summary=%+v err=%v", summary, err)
	}
	if _, err = simulationTMFAccount([]simulationPosition{{Code: "TMF202609", Direction: "Buy", Quantity: 11, Price: 1_000, LastPrice: 1_005}}); err == nil {
		t.Fatal("account snapshot accepted more than every day lot plus every multi-day lot")
	}
	if summary, err := simulationTMFAccount([]simulationPosition{{Code: "TMF202609", Direction: "Sell", Quantity: 5, Price: 1_000, LastPrice: 1_005}}); err != nil || summary.Position != -5 || summary.TotalContracts != 5 {
		t.Fatalf("four day lots plus a multi-day lot were unreadable: %+v %v", summary, err)
	}
	if _, err = simulationTMFAccount([]simulationPosition{
		{Code: "TMF202609", Direction: "Buy", Quantity: 1, Price: 1_000, LastPrice: 1_005},
		{Code: "TMF202609", Direction: "Buy", Quantity: 1, Price: 1_100, LastPrice: 1_006},
	}); err == nil {
		t.Fatal("one contract received two incompatible current marks")
	}
}

func TestPortfolioAccountSnapshotRequiresExplicitReconciliation(t *testing.T) {
	at := time.Date(2026, 9, 21, 15, 1, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	source := AccountSnapshot{SnapshotID: "broker-account", Verified: true, AsOf: at, EquityTWD: 320_000, AvailableMarginTWD: 136_400, BrokerEquityTWD: 0, BrokerAvailableTWD: 0, Position: 2, CurrentTotalContracts: 2, NetByContract: map[string]int{"TMF202609": 2}, ActiveStopConditions: []string{}}
	if _, err := portfolioAccountSnapshot(source, at); err == nil {
		t.Fatal("an unreconciled Broker snapshot became portfolio authority")
	}
	source.OrdersVerified = true
	converted, err := portfolioAccountSnapshot(source, at)
	if err != nil || converted.VerifiedEquityTWD != 320000 || converted.NetByContract["TMF202609"] != 2 || !converted.Reconciled {
		t.Fatalf("portfolio snapshot=%+v err=%v", converted, err)
	}
	source.Position = 0
	if _, err = portfolioAccountSnapshot(source, at); err == nil {
		t.Fatal("portfolio snapshot accepted a net direction that disagrees with the account position")
	}
}

func TestLegacyDaySnapshotCannotMistakeTwoContractSpreadForFlat(t *testing.T) {
	at := time.Date(2026, 9, 21, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	snapshot := AccountSnapshot{
		Verified: true, AsOf: at, EquityTWD: 200000, AccountHighWaterTWD: 200000, AvailableMarginTWD: 136400,
		Position: 0, CurrentTotalContracts: 2, NetByContract: map[string]int{"TMF202609": 1, "TMF202610": -1},
	}
	if validSnapshot(snapshot, at) {
		t.Fatal("legacy day input treated a two-contract spread as a verified flat account")
	}
}

func TestProfitLossObservationUsesPrivateContextAndOnlyReadCommand(t *testing.T) {
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	at := time.Date(2026, 9, 9, 14, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	active, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: "agent-paper-20260909", TaskID: "active-task", Now: func() time.Time { return at }, HostTool: &fakeHostTool{}})
	if err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(active.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	defer active.Cleanup()
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: []byte(`{"schema_version":"1","tool":"broker","command":"simulation-profit-loss","status":"ok","data":{"trading_date":"2026-09-09","simulation":true,"production_accessed":false,"read_only":true,"records":[]}}`)}}}
	private := ""
	factory := func(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
		if !config.RiskReducingOnly {
			t.Fatal("report context can increase risk")
		}
		config.HostTool = host
		broker, err := NewShioajiBroker(config)
		if err == nil {
			private = broker.contextPath
		}
		return broker, err
	}
	_, err = observeAgentPaperProfitLoss(context.Background(), root, workspace, "report-task", "2026-09-09", func() time.Time { return at }, factory)
	if err != nil {
		t.Fatal(err)
	}
	if len(host.calls) != 1 || host.calls[0].arguments[0] != "simulation-profit-loss" {
		t.Fatalf("unexpected calls: %+v", host.calls)
	}
	after, err := os.ReadFile(active.contextPath)
	if err != nil || string(before) != string(after) {
		t.Fatal("report changed session context")
	}
	if _, err := os.Stat(private); !os.IsNotExist(err) {
		t.Fatalf("private report context retained: %v", err)
	}
}
