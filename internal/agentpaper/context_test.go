package agentpaper

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestLoadRuntimeContextBindsExactImageAndCurrentDefinitions(t *testing.T) {
	root := t.TempDir()
	paths := []string{
		"workspace/decisions/2026-08-21-agent-paper-retry-after-missed-schedule.md",
		"workspace/automation/definitions/agent-paper-premarket.yaml",
		"workspace/automation/definitions/agent-paper-intraday.yaml",
		"workspace/automation/definitions/agent-paper-aws-runtime.yaml",
	}
	hashes := make([]string, len(paths))
	for index, relative := range paths {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(relative+"\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		hashes[index] = fileDigest(t, path)
	}
	now := taipeiTime(t, "2026-08-14T08:30:00+08:00")
	image := "example.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + testSHA
	contextValue := RuntimeContext{
		SchemaVersion: 2, ContextID: "tmf-agent-paper-canary", Version: "1.1.0", TaskID: "tmf-agent-paper-canary-operational-release",
		Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000,
		EligibleStrategyID: "tmf-foreign-options-agreement-only", EligibleStrategyVersion: "0.1.0", MaximumSwitchesPerDay: 0,
		NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(7 * 24 * time.Hour), OperationalReleaseID: "agent-paper-release-1", ExactImageDigest: image,
		DecisionSHA256: hashes[0], PremarketDefinitionSHA256: hashes[1], IntradayDefinitionSHA256: hashes[2], RuntimeDefinitionSHA256: hashes[3],
	}
	raw, err := json.Marshal(contextValue)
	if err != nil {
		t.Fatal(err)
	}
	contextPath := filepath.Join(root, "runtime-context.json")
	if err = os.WriteFile(contextPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}

	loaded, _, err := LoadRuntimeContext(contextPath, root, image, now)
	if err != nil || loaded.OperationalReleaseID != "agent-paper-release-1" {
		t.Fatalf("loaded=%+v err=%v", loaded, err)
	}
	if err = os.WriteFile(filepath.Join(root, filepath.FromSlash(paths[3])), []byte("drift\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, _, err = LoadRuntimeContext(contextPath, root, image, now); err == nil {
		t.Fatal("definition drift must fail closed")
	}
}

func TestRuntimeContextRestrictsCanaryToOneStrategyAndNoSwitch(t *testing.T) {
	contextValue := RuntimeContext{EligibleStrategyID: "tmf-foreign-options-agreement-only", EligibleStrategyVersion: "0.1.0", MaximumSwitchesPerDay: 0, OperationalReleaseID: "agent-paper-release-1"}
	allowed := Decision{Action: ActionEnter, Strategy: StrategyBinding{ID: contextValue.EligibleStrategyID, Version: contextValue.EligibleStrategyVersion}, Binding: InputBinding{OperationalReleaseID: contextValue.OperationalReleaseID, TaskContextSHA256: testSHA, InputSnapshotSHA256: testSHA}}
	if err := ValidateContextDecision(contextValue, testSHA, allowed); err != nil {
		t.Fatalf("approved strategy should be allowed: %v", err)
	}
	other := allowed
	other.Strategy.ID = "another-qualified-strategy"
	if err := ValidateContextDecision(contextValue, testSHA, other); err == nil {
		t.Fatal("another strategy must remain outside this canary")
	}
	switchDecision := allowed
	switchDecision.Action = ActionSwitch
	if err := ValidateContextDecision(contextValue, testSHA, switchDecision); err == nil {
		t.Fatal("this canary must reject intraday switching")
	}
}
