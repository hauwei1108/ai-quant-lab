package paperday

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func TestCodexLastMessageMustMatchExactDecisionFile(t *testing.T) {
	directory := t.TempDir()
	decisionPath := filepath.Join(directory, "paper-decision.json")
	lastPath := filepath.Join(directory, "codex-result.json")
	decision := []byte(`{"action":"cash","phase":"premarket"}`)
	if err := os.WriteFile(decisionPath, decision, 0o600); err != nil {
		t.Fatal(err)
	}
	result := map[string]any{"status": "decision_ready", "phase": "premarket"}
	raw, _ := json.Marshal(result)
	if err := os.WriteFile(lastPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexLastMessage(lastPath, decisionPath, agentpaper.PhasePremarket); err != nil {
		t.Fatal(err)
	}
	result["untrusted_extra"] = "must be rejected"
	raw, _ = json.Marshal(result)
	if err := os.WriteFile(lastPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexLastMessage(lastPath, decisionPath, agentpaper.PhasePremarket); err == nil {
		t.Fatal("unknown receipt field accepted")
	}
	delete(result, "untrusted_extra")
	raw, _ = json.Marshal(result)
	if err := os.WriteFile(lastPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(decisionPath, []byte(`{"action":"flatten","phase":"intraday"}`), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := validateCodexLastMessage(lastPath, decisionPath, agentpaper.PhasePremarket); err == nil {
		t.Fatal("receipt for a different phase accepted")
	}
}

func TestFallbackDecisionKeepsContextFrozenLossInsteadOfTrialCap(t *testing.T) {
	directory := t.TempDir()
	output := filepath.Join(directory, "fallback.json")
	now := time.Date(2026, 8, 31, 8, 20, 0, 0, Taipei())
	snapshot := agentpaper.InputSnapshot{TradingDate: now.Format(time.DateOnly), Phase: agentpaper.PhasePremarket, ExpiresAt: now.Add(10 * time.Minute)}
	plan := Plan{}
	plan.Limits.MaximumTotalContracts = 1
	plan.Limits.MaximumPlannedLossTWD = 6000
	config := WorkerConfig{Phase: agentpaper.PhasePremarket, OutputPath: output, Now: func() time.Time { return now }}
	inputSHA := "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	if err := writeFallbackProposal(config, plan, 3800, snapshot, inputSHA); err != nil {
		t.Fatal(err)
	}
	decision, err := agentpaper.LoadDecision(output)
	if err != nil || decision.Action != agentpaper.ActionCash || decision.Limits.MaximumPlannedLossTWD != 3800 {
		t.Fatalf("decision=%+v err=%v", decision, err)
	}
	if err = writeFallbackProposal(config, plan, 6001, snapshot, inputSHA); err == nil {
		t.Fatal("over-cap fallback context must fail closed")
	}
}
