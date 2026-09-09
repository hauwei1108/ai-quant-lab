package operationlog

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestClosedWriterKeepsWALFilesForReadOnlyDashboard(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	writer, err := OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	writer.Record(Event{Mode: "paper", TradingDate: "2026-09-08", CycleID: "paper", Component: "runtime", Stage: "input.capture.market_evidence", Status: "failed", ErrorCode: "input_market_evidence_failed", OccurredAt: time.Date(2026, 9, 8, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))})
	if err = writer.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	// A WAL-mode database on a read-only Docker bind mount cannot create its
	// own WAL/SHM files. They must remain readable after the last writer exits.
	for _, suffix := range []string{"-wal", "-shm"} {
		if _, err = os.Stat(path + suffix); err != nil {
			t.Fatalf("read-only consumer prerequisite disappeared: %s: %v", suffix, err)
		}
	}
	events, err := Timeline(context.Background(), path, "paper", "2026-09-08")
	if err != nil || len(events) != 1 {
		t.Fatalf("events=%v err=%v", events, err)
	}
}

func TestPaperAndLiveTimelineIsOrderedAndRedacted(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	recorder, err := OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	at := time.Date(2026, 8, 26, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	for _, mode := range []string{"paper", "live"} {
		recorder.Record(Event{Mode: mode, TradingDate: "2026-08-26", CycleID: mode + "-20260826", Component: "decision", Stage: "agent.decision", Status: "started", OccurredAt: at, Details: map[string]any{"prompt_sha256": strings.Repeat("a", 64), "secret_value": "must-not-appear"}})
		recorder.Record(Event{Mode: mode, TradingDate: "2026-08-26", CycleID: mode + "-20260826", Component: "decision", Stage: "agent.decision", Status: "failed", ErrorCode: "decision_timeout", OccurredAt: at.Add(time.Second)})
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	for _, mode := range []string{"paper", "live"} {
		events, queryErr := Timeline(context.Background(), path, mode, "2026-08-26")
		if queryErr != nil || len(events) != 2 || events[0].Status != "started" || events[1].ErrorCode != "decision_timeout" {
			t.Fatalf("mode=%s events=%+v err=%v", mode, events, queryErr)
		}
		if events[0].Details["secret_value"] != "[REDACTED]" {
			t.Fatalf("sensitive detail was retained: %+v", events[0].Details)
		}
	}
}

func TestJSONRecorderEmitsOnlyNormalizedRedactedEvents(t *testing.T) {
	var output bytes.Buffer
	recorder := NewJSONRecorder(&output)
	recorder.Record(Event{EventID: "event-123", Mode: "paper", TradingDate: "2026-08-26", CycleID: "paper-20260826", Component: "broker", Stage: "broker.snapshot", Status: "failed", ErrorCode: "broker_timeout", OccurredAt: time.Date(2026, 9, 9, 8, 0, 0, 123000000, time.UTC), Details: map[string]any{"account_number": "123", "result": "timeout"}})
	if !strings.HasPrefix(output.String(), "AIQL_OPERATION_LOG {") {
		t.Fatalf("unexpected structured log: %s", output.String())
	}
	var event Event
	if err := json.Unmarshal([]byte(strings.TrimPrefix(output.String(), "AIQL_OPERATION_LOG ")), &event); err != nil {
		t.Fatal(err)
	}
	// The same digits may legitimately occur in timestamps or random IDs.
	if event.Details["account_number"] != "[REDACTED]" || event.Details["result"] != "timeout" || event.EventID != "event-123" {
		t.Fatalf("incorrect field redaction: %+v", event)
	}
}

func TestInvalidLoggingInputIsSilentlyIgnored(t *testing.T) {
	var output bytes.Buffer
	recorder := NewJSONRecorder(&output)
	recorder.Record(Event{Mode: "live", TradingDate: "bad", CycleID: "live", Component: "risk", Stage: "risk.evaluate", Status: "failed", OccurredAt: time.Now()})
	if output.Len() != 0 {
		t.Fatalf("invalid passive log changed output: %s", output.String())
	}
}
