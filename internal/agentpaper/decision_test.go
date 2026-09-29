package agentpaper

import (
	"math"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestValidateDecisionAcceptsCashWithoutStrategy(t *testing.T) {
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	decision := Decision{
		SchemaVersion: 2,
		CycleID:       "agent-paper-20260814",
		TradingDate:   "2026-08-14",
		Phase:         PhasePremarket,
		IssuedAt:      now.Add(-time.Minute),
		ExpiresAt:     now.Add(15 * time.Minute),
		AutomationID:  PremarketAutomationID,
		Action:        ActionCash,
		Rationale:     "No qualified strategy has a valid signal; remain cash.",
		Limits:        Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000},
		Simulation:    true,
		LiveEffect:    "none",
	}

	if err := ValidateDecision("", decision, now); err != nil {
		t.Fatalf("cash decision should validate: %v", err)
	}
}

func TestTrialCashAndFlattenRetainContextBindingWithoutStrategy(t *testing.T) {
	for _, action := range []Action{ActionCash, ActionFlatten} {
		now := taipeiTime(t, "2026-09-09T08:15:00+08:00")
		phase, automation := PhasePremarket, PremarketAutomationID
		if action == ActionFlatten {
			now = taipeiTime(t, "2026-09-09T11:00:00+08:00")
			phase, automation = PhaseIntraday, IntradayAutomationID
		}
		context := TrialRuntimeContext{TrialDate: "2026-09-09", EligibleStrategyID: "candidate", EligibleStrategyVersion: "0.1.0", MaximumPlannedLossTWD: 3960, OperationalReleaseID: "trial-release"}
		decision := Decision{SchemaVersion: 2, CycleID: "agent-paper-20260909", TradingDate: context.TrialDate, Phase: phase, IssuedAt: now, ExpiresAt: now.Add(15 * time.Minute), AutomationID: automation, Action: action, Rationale: "No valid signal or exposure.", Limits: Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 3960}, Simulation: true, LiveEffect: "none", Binding: InputBinding{OperationalReleaseID: "trial-release", TaskContextSHA256: testSHA, InputSnapshotSHA256: testSHA}}
		if action == ActionFlatten {
			decision.Binding.PremarketDecisionSHA256 = testSHA
		}
		if err := ValidateTrialDecision("", context, testSHA, decision, now); err != nil {
			t.Fatalf("%s rejected: %v", action, err)
		}
		decision.Binding.OperationalReleaseID = "other-release"
		if err := ValidateTrialDecision("", context, testSHA, decision, now); err == nil {
			t.Fatal("wrong context binding accepted")
		}
	}
}

func TestValidateDecisionRejectsNonFiniteFrozenRiskValues(t *testing.T) {
	root := t.TempDir()
	writeStrategy(t, root, "qualified", "1.0.0", "experimental_paper")
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	for name, mutate := range map[string]func(*Decision){
		"prior close NaN": func(value *Decision) { value.Signal.OpeningGapGuard.PriorClose = math.NaN() },
		"gap infinity":    func(value *Decision) { value.Signal.OpeningGapGuard.MaximumDirectionalGapReturn = math.Inf(1) },
		"stop NaN":        func(value *Decision) { value.Signal.ProtectiveStopDistancePoints = math.NaN() },
		"raw stop NaN":    func(value *Decision) { value.Signal.StrategyStopDistancePoints = math.NaN() },
	} {
		t.Run(name, func(t *testing.T) {
			decision := validStrategyDecision(t, root, now, PhasePremarket, ActionEnter, "qualified", "1.0.0")
			mutate(&decision)
			if err := ValidateDecision(root, decision, now); err == nil {
				t.Fatal("non-finite risk value must fail closed")
			}
		})
	}
}

func TestValidateDecisionRejectsUnqualifiedStrategy(t *testing.T) {
	root := t.TempDir()
	writeStrategy(t, root, "candidate", "1.0.0", "backtested")
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	decision := validStrategyDecision(t, root, now, PhasePremarket, ActionEnter, "candidate", "1.0.0")

	if err := ValidateDecision(root, decision, now); err == nil {
		t.Fatal("backtested strategy must not enter Paper")
	}
}

func TestValidateDecisionAcceptsQualifiedStrategyAndBindsHashes(t *testing.T) {
	root := t.TempDir()
	writeStrategy(t, root, "qualified", "1.0.0", "experimental_paper")
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	decision := validStrategyDecision(t, root, now, PhasePremarket, ActionEnter, "qualified", "1.0.0")

	if err := ValidateDecision(root, decision, now); err != nil {
		t.Fatalf("qualified strategy should validate: %v", err)
	}
	decision.Strategy.StateSHA256 = testSHA
	if err := ValidateDecision(root, decision, now); err == nil {
		t.Fatal("strategy state hash drift must fail closed")
	}
}

func TestValidateDecisionEnforcesPhaseActionsAndLimits(t *testing.T) {
	root := t.TempDir()
	writeStrategy(t, root, "qualified", "1.0.0", "experimental_paper")
	now := taipeiTime(t, "2026-08-14T11:00:00+08:00")
	decision := validStrategyDecision(t, root, now, PhaseIntraday, ActionHold, "qualified", "1.0.0")
	decision.Limits.MaximumContracts = 2
	if err := ValidateDecision(root, decision, now); err == nil {
		t.Fatal("more than one contract must fail closed")
	}
	decision.Limits.MaximumContracts = 1
	decision.Limits.MaximumPlannedLossTWD = 4001
	if err := ValidateDecision(root, decision, now); err == nil {
		t.Fatal("planned loss above TWD 4,000 must fail closed")
	}
	decision.Limits.MaximumPlannedLossTWD = 4000
	decision.Action = ActionEnter
	if err := ValidateDecision(root, decision, now); err == nil {
		t.Fatal("intraday phase must not accept a second ordinary enter")
	}
}

func TestValidateTrialDecisionBindsContextStrategyAndSixThousandLimit(t *testing.T) {
	root := t.TempDir()
	writeStrategy(t, root, "qualified", "1.0.0", "experimental_paper")
	now := taipeiTime(t, "2026-08-14T08:15:00+08:00")
	decision := validStrategyDecision(t, root, now, PhasePremarket, ActionEnter, "qualified", "1.0.0")
	decision.Limits.MaximumPlannedLossTWD = 6000
	decision.Signal.StrategyStopDistancePoints = 500
	decision.Signal.ProtectiveStopDistancePoints = 500
	decision.Binding = InputBinding{OperationalReleaseID: "trial-release-1", TaskContextSHA256: testSHA, InputSnapshotSHA256: testSHA}
	contextValue := TrialRuntimeContext{MaximumPlannedLossTWD: 6000, EligibleStrategyID: "qualified", EligibleStrategyVersion: "1.0.0", EligibleStrategyStage: "experimental_paper", TrialDate: "2026-08-14", OperationalReleaseID: "trial-release-1"}
	if err := ValidateTrialDecision(root, contextValue, testSHA, decision, now); err != nil {
		t.Fatalf("trial decision should validate: %v", err)
	}
	decision.Strategy.ID = "other"
	if err := ValidateTrialDecision(root, contextValue, testSHA, decision, now); err == nil {
		t.Fatal("different strategy must fail closed")
	}
}

func validStrategyDecision(t *testing.T, root string, now time.Time, phase Phase, action Action, id, version string) Decision {
	t.Helper()
	definition := filepath.Join(root, "strategies", "library", id, version+".yaml")
	state := filepath.Join(root, "strategies", "state", id, version+".json")
	automation := PremarketAutomationID
	if phase == PhaseIntraday {
		automation = IntradayAutomationID
	}
	return Decision{
		SchemaVersion: 2, CycleID: "agent-paper-20260814", TradingDate: "2026-08-14", Phase: phase,
		IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(10 * time.Minute), AutomationID: automation,
		Action: action, Side: SideBuy, Rationale: "Qualified strategy remains valid for this phase.",
		Limits:     Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000},
		Strategy:   StrategyBinding{ID: id, Version: version, Stage: "experimental_paper", DefinitionSHA256: fileDigest(t, definition), StateSHA256: fileDigest(t, state)},
		Signal:     SignalBinding{SignalID: "sig-test", ArtifactSHA256: testSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 100, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 100, ProtectiveStopDistancePoints: 100},
		Simulation: true, LiveEffect: "none",
	}
}

func TestExecutionIdentityDoesNotInventAnOpeningGapFilter(t *testing.T) {
	decision := Decision{TradingDate: "2026-08-14", Side: SideBuy, Limits: Limits{MaximumPlannedLossTWD: 4000}, Signal: SignalBinding{SignalID: "sig-test", ArtifactSHA256: testSHA, RawSignal: "long", EffectiveSignal: "long", Execution: &SignalExecutionBinding{ExecutionDate: "2026-08-14", Contract: "202608"}, StrategyStopDistancePoints: 380, ProtectiveStopDistancePoints: 380}}
	if err := validateSignalBinding(decision, 392, true); err != nil {
		t.Fatal(err)
	}
	if err := validateSignalBinding(decision, 392); err == nil {
		t.Fatal("existing strategies lost their required gap filter")
	}
	decision.Signal.OpeningGapGuard = OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202609", PriorClose: 45000, MaximumDirectionalGapReturn: 0.1}
	if err := validateSignalBinding(decision, 392); err == nil {
		t.Fatal("filter and execution contract identities differed")
	}
	decision.Signal.OpeningGapGuard.Contract = "202608"
	if err := validateSignalBinding(decision, 392); err != nil {
		t.Fatal(err)
	}
	if err := validateSignalBinding(decision, 392, true); err == nil {
		t.Fatal("an undeclared extra gap filter changed the strategy")
	}
}

func fileDigest(t *testing.T, path string) string {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return digest(raw)
}

func writeStrategy(t *testing.T, root, id, version, stage string) {
	t.Helper()
	definition := filepath.Join(root, "strategies", "library", id, version+".yaml")
	state := filepath.Join(root, "strategies", "state", id, version+".json")
	if err := os.MkdirAll(filepath.Dir(definition), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(state), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(definition, []byte("strategy_id: "+id+"\nversion: "+version+"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(state, []byte(`{"strategy_id":"`+id+`","version":"`+version+`","stage":"`+stage+`"}`), 0o644); err != nil {
		t.Fatal(err)
	}
}

func taipeiTime(t *testing.T, value string) time.Time {
	t.Helper()
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		t.Fatal(err)
	}
	return parsed.In(time.FixedZone("Asia/Taipei", 8*60*60))
}

const testSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
