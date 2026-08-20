package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
)

func TestCheckPrintsFailClosedHealthEnvelope(t *testing.T) {
	var stdout, stderr bytes.Buffer
	code := run([]string{"check", "--environment", "development", "--db", filepath.Join(t.TempDir(), "runtime.sqlite3"), "--initialize-if-missing"}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var health cloudruntime.Health
	if err := json.Unmarshal(stdout.Bytes(), &health); err != nil {
		t.Fatal(err)
	}
	if health.Environment != "development" || health.TransactionAuthority || health.LiveEffect != "none" {
		t.Fatalf("unexpected health: %+v", health)
	}
}

func TestRejectsUnknownCommandAndPartialConfiguration(t *testing.T) {
	for _, arguments := range [][]string{{}, {"unknown", "--environment", "development", "--db", "runtime.sqlite3"}, {"check", "--environment", "operational"}} {
		var stdout, stderr bytes.Buffer
		if code := run(arguments, &stdout, &stderr); code != 2 {
			t.Fatalf("arguments=%v code=%d stderr=%q", arguments, code, stderr.String())
		}
	}
}

func TestValidateAgentPaperDecisionAcceptsSimulationCashWithoutAWSLogin(t *testing.T) {
	now := time.Date(2026, 8, 14, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	originalNow := runtimeNow
	runtimeNow = func() time.Time { return now }
	t.Cleanup(func() { runtimeNow = originalNow })
	decision := agentpaper.Decision{SchemaVersion: 2, CycleID: "agent-paper-20260814", TradingDate: "2026-08-14", Phase: agentpaper.PhasePremarket, IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(19 * time.Minute), AutomationID: agentpaper.PremarketAutomationID, Action: agentpaper.ActionCash, Rationale: "No eligible strategy; remain cash.", Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	raw, err := json.Marshal(decision)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "decision.json")
	if err = os.WriteFile(path, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	var stdout, stderr bytes.Buffer
	code := run([]string{"validate-agent-paper-decision", "--repository-root", t.TempDir(), "--decision", path}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var result map[string]any
	if err = json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result["status"] != "valid" || result["simulation"] != true || result["live_effect"] != "none" {
		t.Fatalf("result=%v", result)
	}
}

func TestValidateAgentPaperInputRejectsMissingSnapshot(t *testing.T) {
	var stdout, stderr bytes.Buffer
	missing := filepath.Join(t.TempDir(), "missing.json")
	code := run([]string{"validate-agent-paper-input", "--repository-root", t.TempDir(), "--input-snapshot", missing}, &stdout, &stderr)
	if code != 1 || stderr.String() != "Agent Paper input snapshot is invalid\n" {
		t.Fatalf("code=%d stdout=%q stderr=%q", code, stdout.String(), stderr.String())
	}
}
