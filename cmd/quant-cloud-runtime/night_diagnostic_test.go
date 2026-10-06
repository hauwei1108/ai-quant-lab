package main

import (
	"bytes"
	"context"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func nightDiagnosticFixture() map[string]any {
	return map[string]any{
		"wrapper_log_schema_version": 1,
		"event_type":                 "agent_paper_stage_result",
		"batch_id":                   "agent-paper-stage-0123456789abcdef0123456789abcdef",
		"component":                  "portfolio-tick",
		"stage":                      "night_session_evidence",
		"status":                     "failed",
		"trading_date":               "2026-10-01",
		"occurred_at":                "2026-09-30T07:00:38Z",
		"error_code":                 "day_session_timestamp_mapping_invalid",
		"details": map[string]any{
			"response_kind": "structured_error", "tool_exit_code": 4,
			"candidate_coverage": map[string]any{
				"unix_epoch": map[string]any{"bar_count": 299, "missing_count": 1,
					"unexpected_count": 0, "duplicate": false, "before_window": false,
					"after_window": true, "missing_index": 0},
			},
		},
	}
}

func diagnosticDatabase(t *testing.T) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	writer, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	if err = writer.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	return path
}

func runDiagnostic(t *testing.T, path string, payload map[string]any, environment string) (int, string) {
	t.Helper()
	raw, err := json.Marshal(payload)
	if err != nil {
		t.Fatal(err)
	}
	var output, errors bytes.Buffer
	code := runWithInput([]string{"paper-portfolio", "record-night-diagnostic",
		"--environment", environment, "--operation-log-db", path}, bytes.NewReader(raw), &output, &errors)
	return code, output.String() + errors.String()
}

func TestNightDiagnosticIsPermanentIdempotentAndReadOnly(t *testing.T) {
	path := diagnosticDatabase(t)
	fixture := nightDiagnosticFixture()
	for attempt := 0; attempt < 2; attempt++ {
		code, output := runDiagnostic(t, path, fixture, "paper")
		if code != 0 || !strings.Contains(output, `"status":"diagnostic_recorded"`) {
			t.Fatalf("attempt=%d code=%d output=%s", attempt, code, output)
		}
	}
	events, err := operationlog.Timeline(context.Background(), path, "paper", "2026-10-01")
	if err != nil || len(events) != 1 {
		t.Fatalf("events=%+v err=%v", events, err)
	}
	event := events[0]
	if event.ErrorCode != "day_session_timestamp_mapping_invalid" || event.Stage != "paper-portfolio.night-session-evidence" || event.Details["response_kind"] != "structured_error" || event.Details["tool_exit_code"] != float64(4) {
		t.Fatalf("diagnostic was narrowed or lost: %+v", event)
	}
	if got := event.OccurredAt.Format(time.RFC3339); got != "2026-09-30T07:00:38Z" {
		t.Fatalf("night exchange-date mapping changed: %s", got)
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, query := range []string{"UPDATE operation_log_events SET error_code='changed'", "DELETE FROM operation_log_events"} {
		if _, err = db.Exec(query); err == nil {
			t.Fatalf("append-only guard accepted %q", query)
		}
	}
}

func TestNightDiagnosticKeepsOnlyFixedExceptionClassifications(t *testing.T) {
	path := diagnosticDatabase(t)
	fixture := nightDiagnosticFixture()
	details := fixture["details"].(map[string]any)
	details["failure_stage"] = "kbars_request"
	details["exception_type"] = "TimeoutError"
	if code, output := runDiagnostic(t, path, fixture, "paper"); code != 0 {
		t.Fatalf("safe exception details rejected: %s", output)
	}
	events, err := operationlog.Timeline(context.Background(), path, "paper", "2026-10-01")
	if err != nil || len(events) != 1 || events[0].Details["failure_stage"] != "kbars_request" || events[0].Details["exception_type"] != "TimeoutError" {
		t.Fatalf("diagnostic lost: events=%+v err=%v", events, err)
	}
	for _, key := range []string{"failure_stage", "exception_type"} {
		original := details[key]
		details[key] = "PRIVATE_SECRET"
		if code, output := runDiagnostic(t, path, fixture, "paper"); code == 0 || strings.Contains(output, "PRIVATE_SECRET") {
			t.Fatalf("untrusted classification accepted or echoed: %s", output)
		}
		details[key] = original
	}
}

func TestNightDiagnosticRejectsRawAndConflictingEvidence(t *testing.T) {
	path := diagnosticDatabase(t)
	fixture := nightDiagnosticFixture()
	if code, output := runDiagnostic(t, path, fixture, "paper"); code != 0 {
		t.Fatalf("valid diagnostic rejected: %s", output)
	}
	for name, mutate := range map[string]func(map[string]any){
		"raw_message":       func(value map[string]any) { value["message"] = "PRIVATE_SECRET" },
		"unknown_error":     func(value map[string]any) { value["error_code"] = "PRIVATE_SECRET" },
		"invalid_detail":    func(value map[string]any) { value["details"].(map[string]any)["private"] = "PRIVATE_SECRET" },
		"conflicting_retry": func(value map[string]any) { value["error_code"] = "market_data_service_error" },
		"rehearsal_mode":    func(value map[string]any) { value["mode"] = "replay" },
	} {
		t.Run(name, func(t *testing.T) {
			copy := nightDiagnosticFixture()
			mutate(copy)
			code, output := runDiagnostic(t, path, copy, "paper")
			if code == 0 || strings.Contains(output, "PRIVATE_SECRET") {
				t.Fatalf("unsafe diagnostic accepted or echoed: code=%d output=%s", code, output)
			}
		})
	}
	if code, _ := runDiagnostic(t, path, fixture, "live"); code == 0 {
		t.Fatal("Live diagnostic write was accepted")
	}
	events, err := operationlog.Timeline(context.Background(), path, "paper", "2026-10-01")
	if err != nil || len(events) != 1 {
		t.Fatalf("unsafe retries changed evidence: events=%+v err=%v", events, err)
	}
}

func TestNightDiagnosticCannotCreateAReplacementOperationLog(t *testing.T) {
	path := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	if err := os.WriteFile(path, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if code, output := runDiagnostic(t, path, nightDiagnosticFixture(), "paper"); code == 0 || strings.Contains(output, "PRIVATE_SECRET") {
		t.Fatalf("replacement database was accepted: code=%d output=%s", code, output)
	}
}
