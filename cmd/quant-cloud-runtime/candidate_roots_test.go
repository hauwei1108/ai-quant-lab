package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestIntradayMarketRootsUseAcceptedExpiredInputWithoutNewAuthority(t *testing.T) {
	root, dbPath, contextPath, inputPath, _ := activeCashRehearsalFixture(t, "")
	input, _, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil {
		t.Fatal(err)
	}
	failedRoot := input.MarketRoots[0].Path
	input.FailedMarketRoots = []string{failedRoot}
	input.MarketRoots = nil
	input.Candidates[0].Eligible = false
	input.Candidates[0].Reason = "market_data_unavailable"
	input.NewRiskPermitted = false
	input.CashOnlyReason = "market_data_unavailable"
	raw, _ := json.Marshal(input)
	_ = os.WriteFile(inputPath, raw, 0600)
	sha := sha256.Sum256(raw)
	decision := agentpaper.Decision{SchemaVersion: 2, CycleID: "agent-paper-20260930", TradingDate: input.TradingDate, Phase: input.Phase, Action: agentpaper.ActionCash, IssuedAt: input.IssuedAt, ExpiresAt: input.ExpiresAt, AutomationID: agentpaper.PremarketAutomationID, Rationale: "no candidate data", Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: input.OperationalReleaseID, TaskContextSHA256: input.TaskContextSHA256, InputSnapshotSHA256: hex.EncodeToString(sha[:])}}
	decisionRaw, _ := json.Marshal(decision)
	decisionPath := filepath.Join(root, "premarket.json")
	_ = os.WriteFile(decisionPath, decisionRaw, 0600)
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, input.OperationalReleaseID, "1.0.0", "canary", "workspace/releases/fixture.yaml", input.TaskContextSHA256, input.TaskContextSHA256, input.IssuedAt.Format(time.RFC3339), input.IssuedAt.Format(time.RFC3339))
	_ = db.Close()
	if err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	_, err = store.AcceptDailyDecision(context.Background(), input.OperationalReleaseID, decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: raw}, input.IssuedAt)
	_ = store.Close()
	if err != nil {
		t.Fatal(err)
	}
	originalClock := runtimeNow
	t.Cleanup(func() { runtimeNow = originalClock })
	runtimeNow = func() time.Time { return time.Date(2026, 9, 30, 11, 0, 0, 0, paperday.Taipei()) }
	args := []string{"paper-day", "market-roots", "--environment", "paper", "--repository-root", root, "--task-context", contextPath, "--db", dbPath, "--phase", "intraday", "--decision", decisionPath}
	var out, errors bytes.Buffer
	if code := run(args, &out, &errors); code != 0 {
		t.Fatalf("accepted intraday partition rejected: %s", errors.String())
	}
	var result struct {
		Roots     []string `json:"market_roots"`
		Available []string `json:"available_market_roots"`
	}
	if json.Unmarshal(out.Bytes(), &result) != nil || len(result.Roots) != 1 || len(result.Available) != 0 {
		t.Fatalf("stale root exposed: %s", out.String())
	}
	out.Reset()
	errors.Reset()
	if code := run(append(args, "--input-snapshot", inputPath), &out, &errors); code == 0 {
		t.Fatal("expired premarket input treated as a fresh authorization")
	}
	_ = os.WriteFile(decisionPath, append(decisionRaw, '\n'), 0600)
	out.Reset()
	errors.Reset()
	if code := run(args, &out, &errors); code == 0 {
		t.Fatal("different decision bytes accepted for intraday roots")
	}
}
