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

func TestDailyReviewCommandSkipsWithoutAcceptedChoice(t *testing.T) {
	root := t.TempDir()
	calendarDir := filepath.Join(root, "rules", "calendars")
	if err := os.MkdirAll(calendarDir, 0o755); err != nil {
		t.Fatal(err)
	}
	calendar, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(filepath.Join(calendarDir, "taifex-2026.json"), calendar, 0o644); err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	_ = store.Close()
	priorNow := runtimeNow
	runtimeNow = func() time.Time { return time.Date(2026, 9, 11, 7, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)) }
	t.Cleanup(func() { runtimeNow = priorNow })
	var output, errors bytes.Buffer
	code := run([]string{"paper-day", "daily-review", "--environment", "paper", "--repository-root", root, "--db", dbPath}, &output, &errors)
	if code != 0 || !strings.Contains(output.String(), `"status":"skipped_no_accepted_choice"`) {
		t.Fatalf("review command did not skip safely: code=%d output=%s errors=%s", code, output.String(), errors.String())
	}
}
