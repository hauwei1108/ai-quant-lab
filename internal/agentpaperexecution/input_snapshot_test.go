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
	sourceRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	repositoryRoot := t.TempDir()
	for _, relative := range []string{
		"workspace/decisions/2026-09-03-agent-paper-pre-close-flatten-buffer.md",
		"workspace/automation/definitions/agent-paper-premarket.yaml",
		"workspace/automation/definitions/agent-paper-intraday.yaml",
		"workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml",
		"strategies/library/tmf-foreign-options-agreement-only/0.1.0.yaml",
		"strategies/state/tmf-foreign-options-agreement-only/0.1.0.json",
		"rules/calendars/taifex-2026.json",
	} {
		copyInputSnapshotFixture(t, sourceRoot, repositoryRoot, relative)
	}
	for _, relative := range []string{
		"workspace/data/market/finmind/TaiwanFuturesDaily/TMF/fixture.json",
		"workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL/fixture.json",
	} {
		path := filepath.Join(repositoryRoot, filepath.FromSlash(relative))
		if err = os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(path, []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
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
		DecisionSHA256:            digestTestFile(t, filepath.Join(repositoryRoot, "workspace", "decisions", "2026-09-03-agent-paper-pre-close-flatten-buffer.md")),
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
		relative, relErr := filepath.Rel(workspaceRoot, output)
		if relErr != nil {
			return nil, relErr
		}
		envelope, marshalErr := json.Marshal(map[string]any{
			"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok",
			"data": map[string]any{"production_accessed": false, "artifact": filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)},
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

func copyInputSnapshotFixture(t *testing.T, sourceRoot, targetRoot, relative string) {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(sourceRoot, filepath.FromSlash(relative)))
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(targetRoot, filepath.FromSlash(relative))
	if err = os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, raw, 0o600); err != nil {
		t.Fatal(err)
	}
}
