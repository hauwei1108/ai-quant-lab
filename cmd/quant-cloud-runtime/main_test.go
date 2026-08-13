package main

import (
	"bytes"
	"crypto/sha256"
	"database/sql"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
)

func TestCheckPrintsFailClosedHealthEnvelope(t *testing.T) {
	var stdout, stderr bytes.Buffer
	code := run([]string{
		"check",
		"--environment", "development",
		"--db", filepath.Join(t.TempDir(), "runtime.sqlite3"),
		"--initialize-if-missing",
	}, &stdout, &stderr)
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
	for _, arguments := range [][]string{
		{},
		{"unknown", "--environment", "development", "--db", "runtime.sqlite3"},
		{"check", "--environment", "operational"},
	} {
		var stdout, stderr bytes.Buffer
		if code := run(arguments, &stdout, &stderr); code != 2 {
			t.Fatalf("arguments=%v code=%d stderr=%q", arguments, code, stderr.String())
		}
	}
}

func TestRehearseDiagnosticPaperUsesMockDataAndFinishesFlat(t *testing.T) {
	var stdout, stderr bytes.Buffer
	code := run([]string{
		"rehearse-diagnostic-paper",
		"--environment", "operational",
		"--cycle-id", "diagnostic-20260813",
	}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var result struct {
		Status        string   `json:"status"`
		CycleID       string   `json:"cycle_id"`
		MockData      bool     `json:"mock_data"`
		BrokerEffect  string   `json:"broker_effect"`
		Actions       []string `json:"actions"`
		FinalPosition int      `json:"final_position"`
		Reconciled    bool     `json:"reconciled"`
		LiveEffect    string   `json:"live_effect"`
	}
	if err := json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result.Status != "passed" || result.CycleID != "diagnostic-20260813" || !result.MockData || result.BrokerEffect != "none" || result.FinalPosition != 0 || !result.Reconciled || result.LiveEffect != "none" {
		t.Fatalf("unexpected rehearsal: %+v", result)
	}
	wantActions := []string{"Buy Open", "Sell Close"}
	if len(result.Actions) != len(wantActions) || result.Actions[0] != wantActions[0] || result.Actions[1] != wantActions[1] {
		t.Fatalf("actions=%v", result.Actions)
	}
}

func TestScheduleDiagnosticPaperRehearsesThenQueuesFixedBuy(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	var initOut, initErr bytes.Buffer
	if code := run([]string{"check", "--environment", "operational", "--db", dbPath, "--initialize-if-missing"}, &initOut, &initErr); code != 0 {
		t.Fatalf("initialize code=%d stderr=%q", code, initErr.String())
	}
	repositoryRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("AIQL_REPOSITORY_ROOT", repositoryRoot)
	t.Setenv("AIQL_IMAGE_DIGEST", "example.invalid/aiql@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
	previousNow := runtimeNow
	runtimeNow = func() time.Time {
		return time.Date(2026, 8, 13, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	}
	t.Cleanup(func() { runtimeNow = previousNow })
	contextPath := filepath.Join(t.TempDir(), "diagnostic-paper-context.json")
	evidenceDir, err := os.MkdirTemp(filepath.Join(repositoryRoot, "workspace", "automation"), ".diagnostic-paper-test-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(evidenceDir) })
	decisionRaw, err := os.ReadFile(filepath.Join(repositoryRoot, "workspace", "decisions", "2026-08-13-unattended-one-time-aws-diagnostic-paper-cycle.md"))
	if err != nil {
		t.Fatal(err)
	}
	definitionRaw, err := os.ReadFile(filepath.Join(repositoryRoot, "workspace", "automation", "definitions", "one-time-aws-diagnostic-paper.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	startPath := filepath.Join(evidenceDir, "start.json")
	startRaw, _ := json.Marshal(map[string]any{
		"automation_run_ledger_schema_version": 1, "phase": "start", "cycle": "2026-08-13",
		"schedule_id": "one-time-aws-diagnostic-paper", "automation_id": "one-time-aws-diagnostic-paper",
		"within_start_deadline": true, "new_risk_permitted": false,
	})
	if err = os.WriteFile(startPath, startRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	startSHA := fmt.Sprintf("%x", sha256.Sum256(startRaw))
	controlPath := filepath.Join(evidenceDir, "control-plane.json")
	controlRaw, _ := json.Marshal(map[string]any{
		"automation_control_plane_confirmation_schema_version": 1, "created_at": "2026-08-13T08:44:00+08:00",
		"automation_id": "one-time-aws-diagnostic-paper", "expected_status": "ACTIVE",
		"official_update_result": "succeeded", "paper_transition_verified": true,
		"scheduler_execution_verified": false, "live_acceptable": false,
	})
	if err = os.WriteFile(controlPath, controlRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	controlSHA := fmt.Sprintf("%x", sha256.Sum256(controlRaw))
	gatePath := filepath.Join(evidenceDir, "gate.json")
	gateRaw, _ := json.Marshal(map[string]any{
		"automation_run_ledger_schema_version": 1, "phase": "gate", "cycle": "2026-08-13",
		"schedule_id": "one-time-aws-diagnostic-paper", "automation_id": "one-time-aws-diagnostic-paper",
		"new_risk_requested": true, "new_risk_permitted": true, "control_plane_status": "verified_active",
		"start_record": map[string]any{"sha256": startSHA}, "control_plane_record": map[string]any{"sha256": controlSHA},
		"checks": []map[string]any{{"rule": "start_within_deadline", "passed": true}, {"rule": "control_plane_verified_active_for_new_risk", "passed": true}},
	})
	if err = os.WriteFile(gatePath, gateRaw, 0o600); err != nil {
		t.Fatal(err)
	}
	gateSHA := fmt.Sprintf("%x", sha256.Sum256(gateRaw))
	relativeEvidence := func(path string) string {
		relative, relativeErr := filepath.Rel(repositoryRoot, path)
		if relativeErr != nil {
			t.Fatal(relativeErr)
		}
		return filepath.ToSlash(relative)
	}
	contextJSON, err := json.Marshal(map[string]any{
		"context_schema_version": 1, "context_id": "one-time-aws-diagnostic-paper", "version": "1.0.0",
		"task_id": "diagnostic-paper-activation", "mode": "paper", "status": "active", "product": "TMF",
		"contract": "TMFR1", "execution_session": "day", "maximum_total_contracts": 1,
		"not_before": "2026-08-13T08:30:00+08:00", "expires_at": "2026-08-13T09:00:00+08:00",
		"decision_sha256":        fmt.Sprintf("%x", sha256.Sum256(decisionRaw)),
		"definition_sha256":      fmt.Sprintf("%x", sha256.Sum256(definitionRaw)),
		"operational_release_id": "diagnostic-paper-release",
		"exact_image_digest":     "example.invalid/aiql@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
		"start_ledger_sha256":    startSHA, "start_ledger_path": relativeEvidence(startPath),
		"automation_gate_sha256": gateSHA, "automation_gate_path": relativeEvidence(gatePath),
		"control_plane_confirmation_sha256": controlSHA, "control_plane_confirmation_path": relativeEvidence(controlPath),
	})
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(contextPath, contextJSON, 0o600); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'operational_ready',?,?,?,?,?)`, "diagnostic-paper-release", "1.0.0", "workspace/releases/diagnostic.yaml", strings.Repeat("a", 64), strings.Repeat("b", 64), "2026-08-13T08:30:00+08:00", "2026-08-13T08:30:00+08:00"); err != nil {
		db.Close()
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}

	var stdout, stderr bytes.Buffer
	code := run([]string{
		"schedule-diagnostic-paper",
		"--environment", "operational",
		"--db", dbPath,
		"--cycle-id", "diagnostic-20260813",
		"--task-context", contextPath,
	}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var result struct {
		Status             string `json:"status"`
		CycleID            string `json:"cycle_id"`
		Rehearsal          string `json:"rehearsal"`
		Side               string `json:"side"`
		Quantity           int    `json:"quantity"`
		StrategySignalUsed bool   `json:"strategy_signal_used"`
		Simulation         bool   `json:"simulation"`
		LiveEffect         string `json:"live_effect"`
	}
	if err = json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if result.Status != "submitted" || result.CycleID != "diagnostic-20260813" || result.Rehearsal != "passed" || result.Side != "Buy" || result.Quantity != 1 || result.StrategySignalUsed || !result.Simulation || result.LiveEffect != "none" {
		t.Fatalf("unexpected scheduled result: %+v", result)
	}

	var statusOut, statusErr bytes.Buffer
	if code = run([]string{"diagnostic-paper-status", "--environment", "operational", "--db", dbPath, "--cycle-id", "diagnostic-20260813"}, &statusOut, &statusErr); code != 0 {
		t.Fatalf("status code=%d stderr=%q", code, statusErr.String())
	}
	var status map[string]any
	if err = json.Unmarshal(statusOut.Bytes(), &status); err != nil || status["status"] != "submitted" {
		t.Fatalf("status=%s err=%v", statusOut.String(), err)
	}
	if _, err = os.Stat(filepath.Join(filepath.Dir(dbPath), "diagnostic-request.json")); !os.IsNotExist(err) {
		t.Fatalf("scheduled command left a request file: %v", err)
	}
}

func TestScheduleDiagnosticPaperRejectsMissingActiveTaskContext(t *testing.T) {
	previousNow := runtimeNow
	runtimeNow = func() time.Time {
		return time.Date(2026, 8, 13, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	}
	t.Cleanup(func() { runtimeNow = previousNow })
	var stdout, stderr bytes.Buffer
	code := run([]string{
		"schedule-diagnostic-paper", "--environment", "operational",
		"--db", filepath.Join(t.TempDir(), "runtime.sqlite3"),
		"--cycle-id", "diagnostic-20260813",
	}, &stdout, &stderr)
	if code == 0 || !strings.Contains(stderr.String(), "Task Context") {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
}
