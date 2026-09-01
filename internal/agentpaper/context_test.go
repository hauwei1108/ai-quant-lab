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
		"workspace/decisions/2026-08-24-aws-codex-agent-paper-schedule.md",
		"workspace/automation/definitions/agent-paper-premarket.yaml",
		"workspace/automation/definitions/agent-paper-intraday.yaml",
		"workspace/automation/definitions/tmf-agent-paper-day-plan-2.0.0.yaml",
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
		SchemaVersion: 3, ContextID: "tmf-agent-paper-canary", Version: "1.3.0", TaskID: "tmf-agent-paper-canary-operational-release",
		Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000,
		EligibleStrategyID: "tmf-foreign-options-agreement-only", EligibleStrategyVersion: "0.1.0", MaximumSwitchesPerDay: 0,
		NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(7 * 24 * time.Hour), OperationalReleaseID: "agent-paper-release-1", ExactImageDigest: image,
		DecisionSHA256: hashes[0], PremarketDefinitionSHA256: hashes[1], IntradayDefinitionSHA256: hashes[2], DayPlanSHA256: hashes[3],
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
}

func TestLoadTrialRuntimeContextBindsQueueContractAndSixThousandCap(t *testing.T) {
	root := t.TempDir()
	paths := []string{"workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md", paperTrialQueueContractPath, "workspace/research/configs/qualified-trial-paper.yaml", "workspace/qualification/qualified-trial.yaml"}
	hashes := make([]string, len(paths))
	for index, relative := range paths {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		content := []byte(relative + "\n")
		if index == 3 {
			content = []byte("decision: eligible_for_experimental_paper\nstrategy_id: qualified-strategy\nstrategy_version: 0.1.0\n")
		}
		if err := os.WriteFile(path, content, 0o644); err != nil {
			t.Fatal(err)
		}
		hashes[index] = fileDigest(t, path)
	}
	now := taipeiTime(t, "2026-08-31T08:30:00+08:00")
	image := "example.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + testSHA
	value := TrialRuntimeContext{SchemaVersion: 1, ContextID: "qualified-single-day-paper-trial", Version: "1.0.0", TaskID: "qualified-trial-task", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 6000, EligibleStrategyID: "qualified-strategy", EligibleStrategyVersion: "0.1.0", EligibleStrategyStage: "experimental_paper", MarketEvidenceRoots: []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, PaperSignalConfigReference: EvidenceReference{Path: paths[2], SHA256: hashes[2]}, QualificationReference: EvidenceReference{Path: paths[3], SHA256: hashes[3]}, Simulation: true, LiveEffect: "none", AutomationInitialState: "PAUSED", TrialDate: now.Format(time.DateOnly), NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(time.Hour), OperationalReleaseID: "trial-release-1", ExactImageDigest: image, DecisionSHA256: hashes[0], QueueContractSHA256: hashes[1]}
	raw, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, "trial-context.json")
	if err = os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err = LoadTrialRuntimeContext(path, root, image, now); err != nil {
		t.Fatalf("trial context rejected: %v", err)
	}
	value.MaximumPlannedLossTWD = 6001
	raw, _ = json.Marshal(value)
	if err = os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err = LoadTrialRuntimeContext(path, root, image, now); err == nil {
		t.Fatal("over-cap trial must fail closed")
	}
	value.MaximumPlannedLossTWD = 6000
	value.Status = "rehearsal"
	value.TrialDate = now.AddDate(0, 0, 1).Format(time.DateOnly)
	value.NotBefore = now.AddDate(0, 0, 1)
	value.ExpiresAt = now.AddDate(0, 0, 1).Add(7 * time.Hour)
	raw, _ = json.Marshal(value)
	if err = os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err = LoadTrialRuntimeContext(path, root, image, now); err == nil {
		t.Fatal("future rehearsal Context must not load as an active Trial")
	}
	control, _, err := LoadControlRehearsalContext(path, root, image, now)
	if err != nil || !control.IsTrial() || !control.IsRehearsal() {
		t.Fatalf("future rehearsal Context rejected control=%+v err=%v", control, err)
	}
	if err = control.ValidateDecision(root, testSHA, Decision{}, now); err == nil {
		t.Fatal("rehearsal Context must never validate a decision")
	}
}

func TestLoadTrialRuntimeContextAcceptsBoundedProvisionalAdmission(t *testing.T) {
	root := t.TempDir()
	paths := []string{"workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md", provisionalPaperRosterContractPath, "workspace/research/configs/provisional-paper.yaml", "workspace/validation/provisional-paper/candidate.json"}
	hashes := make([]string, len(paths))
	for index, relative := range paths {
		path := filepath.Join(root, filepath.FromSlash(relative))
		if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
			t.Fatal(err)
		}
		content := []byte(relative + "\n")
		if index == 3 {
			content = []byte(`{"assessment":{"qualification_decision":"eligible_for_provisional_paper_observation","qualification_authority":false,"strategy_id":"provisional-strategy","version":"0.1.0","status":"pending"},"risk_approved":false,"broker_authorized":false,"live_effect":"none"}`)
		}
		if err := os.WriteFile(path, content, 0o644); err != nil {
			t.Fatal(err)
		}
		hashes[index] = fileDigest(t, path)
	}
	now := taipeiTime(t, "2026-09-01T15:00:00+08:00")
	image := "example.dkr.ecr.ap-east-2.amazonaws.com/runtime@sha256:" + testSHA
	value := TrialRuntimeContext{SchemaVersion: 1, ContextID: "qualified-single-day-paper-trial", Version: "1.0.0", TaskID: "provisional-trial-task", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, EligibleStrategyID: "provisional-strategy", EligibleStrategyVersion: "0.1.0", EligibleStrategyStage: "provisional_paper", MarketEvidenceRoots: []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, PaperSignalConfigReference: EvidenceReference{Path: paths[2], SHA256: hashes[2]}, QualificationReference: EvidenceReference{Path: paths[3], SHA256: hashes[3]}, Simulation: true, LiveEffect: "none", AutomationInitialState: "PAUSED", TrialDate: now.Format(time.DateOnly), NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(time.Hour), OperationalReleaseID: "trial-release-1", ExactImageDigest: image, DecisionSHA256: hashes[0], QueueContractSHA256: hashes[1]}
	raw, _ := json.Marshal(value)
	contextPath := filepath.Join(root, "provisional-context.json")
	if err := os.WriteFile(contextPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := LoadTrialRuntimeContext(contextPath, root, image, now); err != nil {
		t.Fatalf("provisional context rejected: %v", err)
	}
	bad := []byte(`{"assessment":{"qualification_decision":"eligible_for_provisional_paper_observation","qualification_authority":true,"strategy_id":"provisional-strategy","version":"0.1.0","status":"pending"},"risk_approved":false,"broker_authorized":false,"live_effect":"none"}`)
	if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(paths[3])), bad, 0o644); err != nil {
		t.Fatal(err)
	}
	value.QualificationReference.SHA256 = fileDigest(t, filepath.Join(root, filepath.FromSlash(paths[3])))
	raw, _ = json.Marshal(value)
	if err := os.WriteFile(contextPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := LoadTrialRuntimeContext(contextPath, root, image, now); err == nil {
		t.Fatal("qualification authority must fail closed")
	}
}
