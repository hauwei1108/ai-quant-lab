package main

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestPaperDayTimelineReturnsOneOrderedDay(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	recorder.Record(operationlog.Event{Mode: "paper", TradingDate: "2026-08-26", CycleID: "agent-paper-20260826", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: time.Now()})
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	var stdout, stderr bytes.Buffer
	code := run([]string{"paper-day", "timeline", "--operation-log-db", path, "--trading-date", "2026-08-26", "--mode", "paper"}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var result struct {
		EventCount int                  `json:"event_count"`
		Events     []operationlog.Event `json:"events"`
	}
	if err = json.Unmarshal(stdout.Bytes(), &result); err != nil || result.EventCount != 1 || result.Events[0].Stage != "agent.decision" {
		t.Fatalf("result=%+v err=%v", result, err)
	}
}

func TestPaperDayNotificationUsesCanonicalSQLiteEvidence(t *testing.T) {
	originalNow := runtimeNow
	runtimeNow = func() time.Time { return time.Date(2026, 8, 25, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)) }
	t.Cleanup(func() { runtimeNow = originalNow })
	database := filepath.Join(t.TempDir(), "runtime.sqlite3")
	arguments := []string{"paper-day", "notification", "--environment", "paper", "--db", database, "--notification-component", "premarket", "--notification-status", "codex"}

	var stdout, stderr bytes.Buffer
	if code := run(append(arguments, "--notification-operation", "check"), &stdout, &stderr); code != 0 {
		t.Fatalf("check code=%d stderr=%q", code, stderr.String())
	}
	var observed map[string]any
	if err := json.Unmarshal(stdout.Bytes(), &observed); err != nil || observed["delivered"] != false {
		t.Fatalf("check output=%q err=%v", stdout.String(), err)
	}

	stdout.Reset()
	stderr.Reset()
	if code := run(append(arguments, "--notification-operation", "mark"), &stdout, &stderr); code != 0 {
		t.Fatalf("mark code=%d stderr=%q", code, stderr.String())
	}
	if err := json.Unmarshal(stdout.Bytes(), &observed); err != nil || observed["delivered"] != true {
		t.Fatalf("mark output=%q err=%v", stdout.String(), err)
	}
}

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

func TestValidateAgentPaperInputRejectsMissingSnapshot(t *testing.T) {
	var stdout, stderr bytes.Buffer
	missing := filepath.Join(t.TempDir(), "missing.json")
	code := run([]string{"paper-day", "validate-input", "--repository-root", t.TempDir(), "--input-snapshot", missing}, &stdout, &stderr)
	if code != 1 || stderr.String() != "Agent Paper input snapshot is invalid\n" {
		t.Fatalf("code=%d stdout=%q stderr=%q", code, stdout.String(), stderr.String())
	}
}

func TestPaperDayTrialTimerSpecsComeFromTheTrialPlan(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	var stdout, stderr bytes.Buffer
	code := run([]string{"paper-day", "plan", "--repository-root", root, "--phase", "trial-timer-specs"}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var result struct {
		Timers  []paperday.TimerSpec `json:"timers"`
		PlanSHA string               `json:"plan_sha256"`
	}
	if err = json.Unmarshal(stdout.Bytes(), &result); err != nil {
		t.Fatal(err)
	}
	if len(result.PlanSHA) != 64 || len(result.Timers) != 4 {
		t.Fatalf("result=%+v", result)
	}
	want := []string{
		"aiql-qualified-paper-trial-decision-premarket",
		"aiql-qualified-paper-trial-session",
		"aiql-qualified-paper-trial-decision-intraday",
		"aiql-qualified-paper-trial-eod",
	}
	for index, timer := range result.Timers {
		if timer.Unit != want[index] {
			t.Fatalf("timer[%d]=%+v", index, timer)
		}
	}
}
