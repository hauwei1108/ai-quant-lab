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

func offsessionCanonicalFixture(t *testing.T, day string, mutate func(*agentpaper.DailyProposal)) (string, []byte) {
	t.Helper()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)"); err != nil {
		t.Fatal(err)
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: "A", StrategyVersion: "1.0.0", Rationale: "canonical fixture", InputSHA256: strings.Repeat("a", 64)}
	if mutate != nil {
		mutate(&proposal)
	}
	proposalRaw, _ := json.Marshal(proposal)
	acceptedRaw, _ := json.Marshal(opsruntime.AcceptedDailyDecision{InputBytes: []byte("{}"), DecisionBytes: []byte("{}"), ProposalBytes: proposalRaw})
	if _, err = db.Exec("INSERT INTO runtime_events VALUES(1,?,?,?)", "paper.daily_decision.accepted", "paper-decision-"+day+"-premarket", string(acceptedRaw)); err != nil {
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return path, before
}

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

func TestOffsessionDailyRehearsalRequiresIsolationBeforeReadingAnyData(t *testing.T) {
	root := t.TempDir()
	dbPath := filepath.Join(root, "missing.sqlite3")
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "")
	if _, err := rehearseOffsessionDailySelection(context.Background(), root, dbPath, "missing", "2026-09-24"); err == nil || !strings.Contains(err.Error(), "isolated candidate") {
		t.Fatalf("missing isolation: %v", err)
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	t.Setenv("SHIOAJI_SECRET_KEY", "non-secret-test-fixture")
	if _, err := rehearseOffsessionDailySelection(context.Background(), root, dbPath, "missing", "2026-09-24"); err == nil || !strings.Contains(err.Error(), "credentials") {
		t.Fatalf("credential boundary: %v", err)
	}
	if _, err := os.Stat(dbPath); !os.IsNotExist(err) {
		t.Fatal("off-session rehearsal created a database before isolation checks")
	}
}

func TestOffsessionCanonicalSelectionIsStrictAndReadOnly(t *testing.T) {
	path, before := offsessionCanonicalFixture(t, "2026-09-23", nil)
	accepted, replayDate, age, compatible, err := loadLatestOffsessionCanonicalSelection(context.Background(), path, "2026-09-24")
	if err != nil || len(accepted.ProposalBytes) == 0 || replayDate != "2026-09-23" || age != 1 || compatible {
		t.Fatalf("canonical replay evidence: accepted=%d date=%s age=%d compatible=%v err=%v", len(accepted.ProposalBytes), replayDate, age, compatible, err)
	}
	after, err := os.ReadFile(path)
	if err != nil || string(before) != string(after) {
		t.Fatalf("read-only canonical database changed: %v", err)
	}
	for name, mutate := range map[string]func(*agentpaper.DailyProposal){
		"direct_cash":   func(proposal *agentpaper.DailyProposal) { proposal.Action = "cash" },
		"fallback":      func(proposal *agentpaper.DailyProposal) { proposal.FallbackReason = "input_unavailable" },
		"date_mismatch": func(proposal *agentpaper.DailyProposal) { proposal.TradingDate = "2026-09-22" },
	} {
		t.Run(name, func(t *testing.T) {
			invalid, original := offsessionCanonicalFixture(t, "2026-09-23", mutate)
			if _, _, _, _, replayErr := loadLatestOffsessionCanonicalSelection(context.Background(), invalid, "2026-09-24"); replayErr == nil {
				t.Fatal("invalid canonical replay evidence was accepted")
			}
			observed, readErr := os.ReadFile(invalid)
			if readErr != nil || string(original) != string(observed) {
				t.Fatalf("rejected replay changed canonical database: %v", readErr)
			}
		})
	}
	empty := filepath.Join(t.TempDir(), "empty.sqlite3")
	db, err := sql.Open("sqlite", empty)
	if err != nil {
		t.Fatal(err)
	}
	_, _ = db.Exec("CREATE TABLE runtime_events(event_sequence INTEGER PRIMARY KEY,event_type TEXT,schedule_id TEXT,payload_json TEXT)")
	_ = db.Close()
	if _, _, _, _, err = loadLatestOffsessionCanonicalSelection(context.Background(), empty, "2026-09-24"); err == nil {
		t.Fatal("missing accepted proposal was allowed")
	}
	stale, staleBefore := offsessionCanonicalFixture(t, "2026-09-15", nil)
	if _, _, _, _, err = loadLatestOffsessionCanonicalSelection(context.Background(), stale, "2026-09-24"); err == nil {
		t.Fatal("proposal older than seven days was allowed")
	}
	staleAfter, readErr := os.ReadFile(stale)
	if readErr != nil || string(staleBefore) != string(staleAfter) {
		t.Fatalf("stale replay changed canonical database: %v", readErr)
	}
	for _, key := range []string{"OPENAI_API_KEY", "FINMIND_TOKEN", "SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"} {
		t.Setenv(key, "")
	}
	t.Setenv("AIQL_DAILY_REHEARSAL_ISOLATED", "1")
	result, replayErr := rehearseOffsessionDailySelection(context.Background(), t.TempDir(), path, "missing", "2026-09-24")
	if replayErr != nil || result["status"] != "not_observed" || result["reason"] != "historical_control_incompatible" || result["trading_date"] != "2026-09-23" || result["replay_age_days"] != 1 {
		t.Fatalf("incompatible historical control receipt=%+v err=%v", result, replayErr)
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
