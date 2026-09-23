package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseDailySelection(context.Background(), root, dbPath, "missing", "missing"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("FINMIND_TOKEN", "non-secret-test-fixture")
	if _, err := rehearseDailySelection(context.Background(), root, dbPath, "missing", "missing"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("rehearsal created a database before isolation checks")
	}
}

func TestActiveDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseActiveDailySelection(context.Background(), root, dbPath, "missing", "missing", "missing"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("SHIOAJI_API_KEY", "non-secret-test-fixture")
	if _, err := rehearseActiveDailySelection(context.Background(), root, dbPath, "missing", "missing", "missing"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("active selector rehearsal created a database before isolation checks")
	}
}

func TestDailyRehearsalRejectsAnotherInputWithoutChangingCanonicalRows(t *testing.T) {
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		t.Setenv(key, "")
	}
	root := t.TempDir()
	dbPath := filepath.Join(root, "source.sqlite3")
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)"); err != nil {
		t.Fatal(err)
	}
	input, _ := json.Marshal(agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: "2026-09-11", Phase: agentpaper.PhasePremarket, Position: agentpaper.PaperPosition{Verified: true}})
	accepted, _ := json.Marshal(opsruntime.AcceptedDailyDecision{InputBytes: input, DecisionBytes: []byte("{}")})
	if _, err = db.Exec("INSERT INTO runtime_events VALUES(1,?,?,?)", "paper.daily_decision.accepted", "paper-decision-2026-09-11-premarket", string(accepted)); err != nil {
		t.Fatal(err)
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: "2026-09-11", Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: "A", StrategyVersion: "1.0.0", Rationale: "isolated wrong input", InputSHA256: strings.Repeat("a", 64)}
	raw, _ := json.Marshal(proposal)
	proposalPath := filepath.Join(root, "proposal.json")
	if err = os.WriteFile(proposalPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err = rehearseDailySelection(context.Background(), root, dbPath, "missing-context", proposalPath); err == nil || !strings.Contains(err.Error(), "does not match original input") {
		t.Fatalf("input binding: %v", err)
	}
	var count int
	var after string
	if err = db.QueryRow("SELECT count(*),payload_json FROM runtime_events").Scan(&count, &after); err != nil || count != 1 || after != string(accepted) {
		t.Fatalf("canonical input changed: %v", err)
	}
}
