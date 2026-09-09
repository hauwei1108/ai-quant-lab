package agentpaperexecution

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

func TestPaperPositionObservationUsesDailyCycleAndPreservesActiveSessionContext(t *testing.T) {
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	nowValue := time.Date(2026, 8, 25, 8, 50, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	var observedCycleID string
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
		config.HostTool = &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}}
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
	for _, path := range []string{
		filepath.Join(workspace, "automation", "agent-paper-broker-context.json"),
		filepath.Join(workspace, "automation", "agent-paper-market-context.json"),
	} {
		if _, err = os.Stat(path); err != nil {
			t.Fatalf("status observation removed active session context %s: %v", path, err)
		}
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
