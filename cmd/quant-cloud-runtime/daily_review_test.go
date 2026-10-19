package main

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestPortfolioDailyReviewRequiresActiveProgram(t *testing.T) {
	var output, errors bytes.Buffer
	code := run([]string{"paper-day", "daily-review", "--environment", "paper"}, &output, &errors)
	if code != 2 || !strings.Contains(errors.String(), "Paper day action is invalid") {
		t.Fatalf("retired review entry remained callable: code=%d output=%s errors=%s", code, output.String(), errors.String())
	}
	output.Reset()
	errors.Reset()
	code = run([]string{"paper-portfolio", "observe-night-signal", "--environment", "paper", "--repository-root", t.TempDir(), "--db", "missing.sqlite3"}, &output, &errors)
	if code != 2 || !strings.Contains(errors.String(), "Paper portfolio action is invalid") {
		t.Fatalf("retired direction-only night producer remained callable: code=%d output=%s errors=%s", code, output.String(), errors.String())
	}
}

func TestPortfolioDailyReviewSkipsLongInactivePeriodWithoutInventingMissingEvidence(t *testing.T) {
	root := t.TempDir()
	calendarDir := filepath.Join(root, "rules", "calendars")
	if err := os.MkdirAll(calendarDir, 0o755); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(calendarDir, "taifex-2026.json"), raw, 0o644); err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	_ = store.Close()
	priorNow := runtimeNow
	runtimeNow = func() time.Time { return time.Date(2026, 9, 11, 7, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*3600)) }
	t.Cleanup(func() { runtimeNow = priorNow })
	var output, stderr bytes.Buffer
	code := run([]string{"paper-portfolio", "daily-review", "--environment", "paper", "--repository-root", root, "--db", dbPath}, &output, &stderr)
	if code != 0 || !strings.Contains(output.String(), `"status":"skipped_inactive_period"`) || strings.Contains(output.String(), `"notification_due":true`) {
		t.Fatalf("inactive Paper invented recurring missing Evidence: code=%d output=%s error=%s", code, output.String(), stderr.String())
	}
}

func TestPortfolioDailyReviewSkipsHolidayBeforeRequiringProgramOrSQLite(t *testing.T) {
	root := t.TempDir()
	calendarDir := filepath.Join(root, "rules", "calendars")
	if err := os.MkdirAll(calendarDir, 0o755); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(calendarDir, "taifex-2026.json"), raw, 0o644); err != nil {
		t.Fatal(err)
	}
	priorNow := runtimeNow
	runtimeNow = func() time.Time { return time.Date(2026, 9, 25, 7, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*3600)) }
	t.Cleanup(func() { runtimeNow = priorNow })
	var output, stderr bytes.Buffer
	code := run([]string{"paper-portfolio", "daily-review", "--environment", "paper", "--repository-root", root, "--db", "unavailable.sqlite3"}, &output, &stderr)
	if code != 0 || !strings.Contains(output.String(), `"status":"skipped_non_trading_day"`) {
		t.Fatalf("holiday skip required an active Program or SQLite: code=%d output=%s error=%s", code, output.String(), stderr.String())
	}
}
