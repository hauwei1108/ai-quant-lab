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
	value.Status = "active"
	value.NotBefore = taipeiTime(t, "2026-09-01T08:00:00+08:00")
	value.ExpiresAt = taipeiTime(t, "2026-09-01T15:00:00+08:00")
	raw, _ = json.Marshal(value)
	if err := os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	prestageAt := taipeiTime(t, "2026-08-31T21:00:00+08:00")
	control, _, err = LoadControlRehearsalContext(path, root, image, prestageAt)
	if err != nil || !control.IsRehearsal() {
		t.Fatalf("prestage rejected: %v", err)
	}
	if err := control.ValidateDecision(root, testSHA, Decision{}, prestageAt); err == nil {
		t.Fatal("setup context authorized a decision")
	}
	if _, _, err := LoadExecutionContext(path, root, image, prestageAt); err == nil {
		t.Fatal("tomorrow context must not trade tonight")
	}
	if _, _, err := LoadExecutionContext(path, root, image, value.NotBefore); err != nil {
		t.Fatalf("bound day did not become valid: %v", err)
	}
	for _, text := range []string{"2026-08-31T13:59:00+08:00", "2026-09-01T08:15:00+08:00", "2026-09-02T08:00:00+08:00"} {
		if _, _, err := LoadControlRehearsalContext(path, root, image, taipeiTime(t, text)); err == nil {
			t.Fatalf("invalid setup window accepted: %s", text)
		}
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
		// Admission identity alone is insufficient: bind its exact safety and data contract.
		config := filepath.Join(root, filepath.FromSlash(paths[2]))
		if err := os.WriteFile(config, []byte("protective_stop_points: 380\n"), 0o644); err != nil {
			t.Fatal(err)
		}
		value.MaximumPlannedLossTWD = 3960
		value.PaperSignalConfigReference.SHA256 = fileDigest(t, config)
		contractPath := "workspace/research/configs/provisional-contract.yaml"
		contract := `strategy_id: provisional-strategy
version: 0.1.0
status: frozen
product: TMF
session: day
market_evidence_roots: [workspace/data/market/finmind/TaiwanFuturesDaily/TMF]
risk: {maximum_contracts: 1, protective_stop_points: 380, stress_cost_buffer_twd: 160, maximum_planned_loss_twd: 3960, absolute_paper_cap_twd: 4000, simulation: true, live_effect: none}
`
		if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(contractPath)), []byte(contract), 0o644); err != nil {
			t.Fatal(err)
		}
		admission := map[string]any{"assessment": map[string]any{"qualification_decision": "eligible_for_provisional_paper_observation", "qualification_authority": false, "strategy_id": "provisional-strategy", "version": "0.1.0", "status": "pending", "frozen_planned_loss_twd": 3960, "data_contract_reference": EvidenceReference{Path: contractPath, SHA256: fileDigest(t, filepath.Join(root, filepath.FromSlash(contractPath)))}, "paper_signal_config_reference": value.PaperSignalConfigReference}, "risk_approved": false, "broker_authorized": false, "live_effect": "none"}
		admissionRaw, _ := json.Marshal(admission)
		if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(paths[3])), admissionRaw, 0o644); err != nil {
			t.Fatal(err)
		}
		value.QualificationReference.SHA256 = fileDigest(t, filepath.Join(root, filepath.FromSlash(paths[3])))
		raw, _ = json.Marshal(value)
		if err := os.WriteFile(contextPath, raw, 0o600); err != nil {
			t.Fatal(err)
		}
		loaded, _, err := LoadExecutionContext(contextPath, root, image, now)
		if err != nil || loaded.RoundTripCostsTWD() != 160 {
			t.Fatalf("bound provisional context=%+v err=%v", loaded, err)
		}
		for _, mutate := range []func(*TrialRuntimeContext){
			func(v *TrialRuntimeContext) { v.MaximumPlannedLossTWD = 4000 },
			func(v *TrialRuntimeContext) { v.MaximumPlannedLossTWD = 5000 },
			func(v *TrialRuntimeContext) {
				v.MarketEvidenceRoots = append(v.MarketEvidenceRoots, "workspace/data/market/finmind/TaiwanFuturesDaily/TX")
			},
		} {
			invalid := value
			mutate(&invalid)
			changed, _ := json.Marshal(invalid)
			if err := os.WriteFile(contextPath, changed, 0o600); err != nil {
				t.Fatal(err)
			}
			if _, _, err := LoadExecutionContext(contextPath, root, image, now); err == nil {
				t.Fatal("context must match admission and data contract")
			}
		}
	} else {
		t.Fatal("provisional admission without a frozen safety contract must be rejected")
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
