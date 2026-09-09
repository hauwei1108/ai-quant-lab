package main

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"path/filepath"
	"strings"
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

func TestPaperDayTimelinePagesWithoutLosingLateExit(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 80; i++ {
		stage := "broker.position_poll"
		if i == 79 {
			stage = "broker.exit_reconcile"
		}
		recorder.Record(operationlog.Event{Mode: "paper", TradingDate: "2026-09-09", CycleID: "agent-paper-20260909", Component: "execution", Stage: stage, Status: "succeeded", OccurredAt: time.Now(), Details: map[string]any{"rationale": strings.Repeat("資料", 200)}})
	}
	if err := recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	offset := 0
	last := ""
	for {
		var stdout, stderr bytes.Buffer
		code := run([]string{"paper-day", "timeline", "--operation-log-db", path, "--trading-date", "2026-09-09", "--mode", "paper", "--page-offset", fmt.Sprint(offset)}, &stdout, &stderr)
		if code != 0 || stdout.Len() > 16000 {
			t.Fatalf("code=%d bytes=%d stderr=%s", code, stdout.Len(), &stderr)
		}
		var page struct {
			EventCount int                  `json:"event_count"`
			Events     []operationlog.Event `json:"events"`
			NextOffset *int                 `json:"next_offset"`
		}
		if err := json.Unmarshal(stdout.Bytes(), &page); err != nil || page.EventCount != 80 || len(page.Events) == 0 {
			t.Fatalf("page=%+v err=%v", page, err)
		}
		for _, event := range page.Events {
			if seen[event.EventID] {
				t.Fatal("duplicate event")
			}
			seen[event.EventID] = true
			last = event.Stage
		}
		if page.NextOffset == nil {
			break
		}
		if *page.NextOffset <= offset {
			t.Fatal("cursor did not advance")
		}
		offset = *page.NextOffset
	}
	if len(seen) != 80 || last != "broker.exit_reconcile" {
		t.Fatalf("events=%d last=%s", len(seen), last)
	}
}

func TestTimelineOversizedEventDoesNotHideFollowingExit(t *testing.T) {
	events := []operationlog.Event{
		{EventID: "long-decision", Stage: "agent.decision", Details: map[string]any{"rationale": strings.Repeat("A", 24000)}},
		{EventID: "exit", Stage: "broker.exit_reconcile", Details: map[string]any{"filled": true}},
	}
	page, next, err := timelinePage(events, 0)
	if err != nil || next != nil || len(page) != 2 || page[1].EventID != "exit" {
		t.Fatalf("page=%v next=%v err=%v", page, next, err)
	}
	if page[0].Details["omitted_due_to_size"] != true || len(page[0].Details["canonical_event_sha256"].(string)) != 64 {
		t.Fatalf("missing omission evidence: %v", page[0])
	}
	if events[0].Details["rationale"] == nil {
		t.Fatal("original event was changed")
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
