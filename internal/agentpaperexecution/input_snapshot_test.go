package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestCaptureAgentPaperInputPreservesSessionBrokerContext(t *testing.T) {
	sourceRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	repositoryRoot := t.TempDir()
	for _, relative := range []string{
		"workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md",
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
	// Daily sync retains immutable history. A valid input must still capture
	// once this supported dataset contains more than 128 historical files.
	for index := 0; index < 130; index++ {
		path := filepath.Join(repositoryRoot, "workspace", "data", "market", "finmind", "TaiwanFuturesDaily", "TMF", fmt.Sprintf("history-%03d.jsonl", index))
		if err := os.WriteFile(path, []byte("{}\n"), 0o600); err != nil {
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

	var inputHost *fakeHostTool
	newBroker := func(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
		output := filepath.Join(workspaceRoot, "risk", "snapshots", config.CycleID+"-simulation-"+nowValue.Format("20060102T150405.000000000")+".json")
		if err = os.MkdirAll(filepath.Dir(output), 0o750); err != nil {
			return nil, err
		}
		snapshot := simulationSnapshot{
			SourceTool: "broker", Verified: true, Simulation: true, AsOf: nowValue.Format(time.RFC3339Nano), SchemaVersion: 1,
			SnapshotID: "input-context-test", Environment: "simulation", AvailableMargin: paperriskCapitalTWD, Equity: paperriskCapitalTWD, EquityAmount: paperriskCapitalTWD,
			IdentifiersRedacted: true, ActiveStopConditions: []string{}, OrdersVerified: true, Positions: []simulationPosition{},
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
		inputHost = &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}}
		config.HostTool = inputHost
		return NewShioajiBroker(config)
	}

	trace := &recordingOperationLog{}
	inputPath := filepath.Join(workspaceRoot, "automation", "premarket.input.json")
	snapshot, inputSHA, err := captureAgentPaperInput(context.Background(), AgentInputConfig{
		RepositoryRoot: repositoryRoot, WorkspaceRoot: workspaceRoot, TaskContextPath: contextPath,
		RunningImageDigest: imageDigest, Phase: agentpaper.PhasePremarket,
		MarketBundleSHA256: hex.EncodeToString(make([]byte, sha256.Size)), Output: inputPath, PreserveBrokerContext: true,
		Now: func() time.Time { return nowValue }, OperationLog: trace,
	}, newBroker)
	if err != nil {
		t.Fatal(err)
	}
	if snapshot.SchemaVersion != 2 || len(snapshot.MarketRoots) != 2 || snapshot.MarketRoots[0].FileCount != 131 {
		t.Fatalf("unexpected compact evidence: %+v", snapshot.MarketRoots)
	}
	if len(inputHost.calls) != 1 || !slices.Contains(inputHost.calls[0].arguments, "--check-orders") {
		t.Fatalf("new-risk input did not require order evidence: %#v", inputHost.calls)
	}
	if last := trace.events[len(trace.events)-1]; last.Details["market_file_count"] != 132 || last.Status != "succeeded" {
		t.Fatalf("capture trace=%+v", last)
	}
	decisionPath := filepath.Join(repositoryRoot, ".codex-output", "paper-decision.json")
	proposal, err := paperday.RunDecisionWorker(context.Background(), paperday.WorkerConfig{RepositoryRoot: repositoryRoot, TaskContextPath: contextPath, RunningImageDigest: imageDigest, InputPath: inputPath, OutputPath: decisionPath, Phase: agentpaper.PhasePremarket, Mode: paperday.ProposalModeFallback, Now: func() time.Time { return nowValue }})
	if err != nil || proposal.Action != agentpaper.ActionCash {
		t.Fatalf("capture-to-worker failed: %+v %v", proposal, err)
	}
	executionContext, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, repositoryRoot, imageDigest, nowValue)
	if err != nil {
		t.Fatal(err)
	}
	profile, err := paperday.LoadExecutionProfile(repositoryRoot, executionContext)
	if err != nil {
		t.Fatal(err)
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), executionContext, contextSHA, repositoryRoot, imageDigest, func() time.Time { return nowValue.Add(15 * time.Minute) })
	if err != nil {
		t.Fatal(err)
	}
	receipt, err := handoff.Accept(inputPath, decisionPath, contextPath, "")
	if err != nil || receipt.InputSHA256 != inputSHA {
		t.Fatalf("scheduled session handoff rejected captured input: %+v %v", receipt, err)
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
