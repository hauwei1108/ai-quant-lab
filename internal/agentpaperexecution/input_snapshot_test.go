package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

func TestCaptureAgentPaperInputPreservesSessionBrokerContext(t *testing.T) {
	repositoryRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	workspaceRoot := filepath.Join(t.TempDir(), "workspace")
	nowValue := time.Date(2026, 8, 26, 8, 20, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	const imageSHA = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
	imageDigest := "test.invalid/aiql@sha256:" + imageSHA
	contextValue := agentpaper.RuntimeContext{
		SchemaVersion: 3, ContextID: "tmf-agent-paper-canary", Version: "1.3.0", TaskID: "tmf-agent-paper-canary-operational-release",
		Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000,
		EligibleStrategyID: "tmf-foreign-options-agreement-only", EligibleStrategyVersion: "0.1.0", MaximumSwitchesPerDay: 0,
		NotBefore: nowValue.Add(-time.Hour), ExpiresAt: nowValue.Add(24 * time.Hour), OperationalReleaseID: "agent-paper-input-context-test", ExactImageDigest: imageDigest,
		DecisionSHA256:            digestTestFile(t, filepath.Join(repositoryRoot, "workspace", "decisions", "2026-08-24-aws-codex-agent-paper-schedule.md")),
		PremarketDefinitionSHA256: digestTestFile(t, filepath.Join(repositoryRoot, "workspace", "automation", "definitions", "agent-paper-premarket.yaml")),
		IntradayDefinitionSHA256:  digestTestFile(t, filepath.Join(repositoryRoot, "workspace", "automation", "definitions", "agent-paper-intraday.yaml")),
		DayPlanSHA256:             digestTestFile(t, filepath.Join(repositoryRoot, "workspace", "automation", "definitions", "tmf-agent-paper-day-plan-2.0.0.yaml")),
	}
	contextRaw, err := json.Marshal(contextValue)
	if err != nil {
		t.Fatal(err)
	}
	contextPath := filepath.Join(t.TempDir(), "agent-paper-runtime-context.json")
	if err = os.WriteFile(contextPath, contextRaw, 0o600); err != nil {
		t.Fatal(err)
	}

	newBroker := func(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
		output := filepath.Join(workspaceRoot, "risk", "snapshots", config.CycleID+"-simulation-"+nowValue.Format("20060102T150405.000000000")+".json")
		if err = os.MkdirAll(filepath.Dir(output), 0o750); err != nil {
			return nil, err
		}
		snapshot := simulationSnapshot{
			SourceTool: "broker", Verified: true, Simulation: true, AsOf: nowValue.Format(time.RFC3339Nano), SchemaVersion: 1,
			SnapshotID: "input-context-test", Environment: "simulation", AvailableMargin: paperriskCapitalTWD, Equity: paperriskCapitalTWD,
			IdentifiersRedacted: true, ActiveStopConditions: []string{}, Positions: []simulationPosition{},
		}
		raw, marshalErr := json.Marshal(snapshot)
		if marshalErr != nil {
			return nil, marshalErr
		}
		if err = os.WriteFile(output, append(raw, '\n'), 0o600); err != nil {
			return nil, err
		}
		envelope, marshalErr := json.Marshal(map[string]any{
			"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok",
			"data": map[string]any{"production_accessed": false, "artifact": output},
		})
		if marshalErr != nil {
			return nil, marshalErr
		}
		config.HostTool = &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}}
		return NewShioajiBroker(config)
	}

	_, _, err = captureAgentPaperInput(context.Background(), AgentInputConfig{
		RepositoryRoot: repositoryRoot, WorkspaceRoot: workspaceRoot, TaskContextPath: contextPath,
		RunningImageDigest: imageDigest, Phase: agentpaper.PhasePremarket,
		MarketBundleSHA256: hex.EncodeToString(make([]byte, sha256.Size)), Output: filepath.Join(workspaceRoot, "automation", "premarket.input.json"), PreserveBrokerContext: true,
		Now: func() time.Time { return nowValue },
	}, newBroker)
	if err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{
		filepath.Join(workspaceRoot, "automation", "agent-paper-broker-context.json"),
		filepath.Join(workspaceRoot, "automation", "agent-paper-market-context.json"),
	} {
		if _, err = os.Stat(path); err != nil {
			t.Fatalf("input capture removed active session context %s: %v", path, err)
		}
	}
}
