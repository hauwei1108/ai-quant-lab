package paperday

import (
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func writeSuspensionPolicy(t *testing.T, root, body string) string {
	t.Helper()
	path := filepath.Join(root, "rules", "strategy-suspension-tmf-day-1.0.0.yaml")
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(body), 0o640); err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256([]byte(body))
	return hex.EncodeToString(sum[:])
}

func writeSuspensionPointer(t *testing.T, root, sha string) {
	t.Helper()
	pointer := "selection_schema_version: 1\npolicy_id: tmf-day-strategy-suspension\nversion: 1.0.0\npath: rules/strategy-suspension-tmf-day-1.0.0.yaml\nsha256: " + sha + "\nstatus: active\n"
	if err := os.WriteFile(filepath.Join(root, filepath.FromSlash(SuspensionPolicyPointer)), []byte(pointer), 0o640); err != nil {
		t.Fatal(err)
	}
}

const suspensionPolicyBody = `strategy_suspension_policy_schema_version: 1
policy_id: tmf-day-strategy-suspension
version: 1.0.0
status: frozen
product: TMF
session: day
rules:
  max_drawdown:
    baseline_multiplier: 2.0
  losing_streak:
    extra_losses: 3
suspension_effect: roster_ineligible
baselines:
  - strategy_id: bank
    version: 0.1.0
    run_id: bt-0123456789abcdef0123
    artifact_sha256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef
    round_trips: 32
    max_drawdown_twd: 700
    longest_losing_streak: 2
selector_effect: none
paper_effect: none
risk_effect: none
broker_effect: none
live_effect: none
`

func TestSuspensionPolicyIsBoundBySHAAndEvaluatesTheFrozenRules(t *testing.T) {
	root := t.TempDir()
	sha := writeSuspensionPolicy(t, root, suspensionPolicyBody)
	writeSuspensionPointer(t, root, sha)
	policy, err := LoadSuspensionPolicy(root)
	if err != nil || policy.SHA256 != sha || policy.Path != "rules/strategy-suspension-tmf-day-1.0.0.yaml" || len(policy.Baselines) != 1 {
		t.Fatalf("policy: %+v err=%v", policy, err)
	}
	baseline, ok := policy.Baseline("bank", "0.1.0")
	if !ok || baseline.MaxDrawdownTWD != 700 || baseline.LongestLosingStreak != 2 {
		t.Fatalf("baseline: %+v %v", baseline, ok)
	}
	if _, ok = policy.Baseline("sector", "0.1.2"); ok {
		t.Fatal("missing baseline was invented")
	}
	if verdict := policy.Evaluate(baseline, opsruntime.StrategyLedger{Days: 3, MaxDrawdownTWD: 1399, ConsecutiveLosses: 4}); verdict.Triggered {
		t.Fatalf("below both thresholds fired: %+v", verdict)
	}
	if verdict := policy.Evaluate(baseline, opsruntime.StrategyLedger{Days: 3, MaxDrawdownTWD: 1400, ConsecutiveLosses: 0}); !verdict.Triggered || verdict.Rule != "max_drawdown" || verdict.Threshold != 1400 || verdict.ObservedValue != 1400 || verdict.BaselineValue != 700 {
		t.Fatalf("drawdown rule: %+v", verdict)
	}
	if verdict := policy.Evaluate(baseline, opsruntime.StrategyLedger{Days: 5, MaxDrawdownTWD: 100, ConsecutiveLosses: 5}); !verdict.Triggered || verdict.Rule != "losing_streak" || verdict.Threshold != 5 || verdict.BaselineValue != 2 {
		t.Fatalf("streak rule: %+v", verdict)
	}
	if verdict := policy.Evaluate(baseline, opsruntime.StrategyLedger{Days: 0, MaxDrawdownTWD: 99999, ConsecutiveLosses: 99}); verdict.Triggered {
		t.Fatal("empty ledger fired")
	}
	zero := SuspensionBaseline{LongestLosingStreak: 0}
	if verdict := policy.Evaluate(zero, opsruntime.StrategyLedger{Days: 9, MaxDrawdownTWD: 5000, ConsecutiveLosses: 3}); !verdict.Triggered || verdict.Rule != "losing_streak" {
		t.Fatalf("zero drawdown baseline must leave only the streak rule: %+v", verdict)
	}
	// A stale pointer SHA, a non-frozen status or a widened effect all fail closed.
	writeSuspensionPointer(t, root, strings.Repeat("a", 64))
	if _, err = LoadSuspensionPolicy(root); err == nil {
		t.Fatal("pointer with a different SHA was accepted")
	}
	for name, body := range map[string]string{
		"draft":        strings.Replace(suspensionPolicyBody, "status: frozen", "status: draft", 1),
		"paper effect": strings.Replace(suspensionPolicyBody, "paper_effect: none", "paper_effect: pause", 1),
		"multiplier":   strings.Replace(suspensionPolicyBody, "baseline_multiplier: 2.0", "baseline_multiplier: 0.5", 1),
		"duplicate":    strings.Replace(suspensionPolicyBody, "baselines:\n", "baselines:\n  - {strategy_id: bank, version: 0.1.0, run_id: bt-0123456789abcdef0123, artifact_sha256: 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef, round_trips: 1, max_drawdown_twd: 1, longest_losing_streak: 1}\n", 1),
		"bad run id":   strings.Replace(suspensionPolicyBody, "bt-0123456789abcdef0123", "run-1", 1),
	} {
		sha = writeSuspensionPolicy(t, root, body)
		writeSuspensionPointer(t, root, sha)
		if _, err = LoadSuspensionPolicy(root); err == nil {
			t.Fatalf("%s policy was accepted", name)
		}
	}
}

func TestRepositorySuspensionPolicyLoads(t *testing.T) {
	root, _ := filepath.Abs(filepath.Join("..", ".."))
	policy, err := LoadSuspensionPolicy(root)
	if err != nil || policy.Rules.MaxDrawdown.Multiplier != 2 || policy.Rules.LosingStreak.Extra != 3 {
		t.Fatalf("repository policy: %+v err=%v", policy, err)
	}
}
