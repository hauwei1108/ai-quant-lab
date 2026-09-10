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

func TestAcceptedDailyTransportRepairsPartialPublicationFromSQLite(t *testing.T) {
	root := t.TempDir()
	now := time.Date(2026, 9, 10, 8, 25, 0, 0, paperday.Taipei())
	image := "example/runtime@sha256:" + string(bytes.Repeat([]byte("a"), 64))
	write := func(path string, value any) agentpaper.EvidenceReference {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		target := filepath.Join(root, filepath.FromSlash(path))
		_ = os.MkdirAll(filepath.Dir(target), 0o750)
		if err = os.WriteFile(target, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256(raw)
		return agentpaper.EvidenceReference{Path: path, SHA256: hex.EncodeToString(sum[:])}
	}
	decisionRef := write("workspace/decisions/2026-09-10-independent-component-releases.md", map[string]any{"approved": "fixture"})
	planRef := write(paperday.DailyPlanPath, map[string]any{"plan": "fixture"})
	configRef := write("workspace/research/cycles/fixture/config.json", map[string]any{"frozen": true})
	contractRef := write("workspace/research/cycles/fixture/execution.json", map[string]any{"paper_execution_contract_schema_version": 1, "strategy_id": "A", "version": "1.0.0", "status": "frozen", "product": "TMF", "session": "day", "signal_config_reference": configRef, "market_evidence_roots": []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, "risk": map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": 4000, "round_trip_costs_twd": 80, "simulation": true, "live_effect": "none"}})
	definition := write("strategies/library/A/1.0.0.yaml", map[string]any{"strategy_id": "A", "version": "1.0.0"})
	state := write("strategies/state/A/1.0.0.json", map[string]any{"strategy_id": "A", "version": "1.0.0", "stage": "experimental_paper", "paper_execution_reference": contractRef})
	strategy := agentpaper.StrategyBinding{ID: "A", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: definition.SHA256, StateSHA256: state.SHA256}
	profile, err := agentpaper.ResolveDailyStrategy(root, strategy, agentpaper.PaperObservation{ReleaseID: "proof", CycleID: "agent-paper-20260909", TradingDate: "2026-09-09"})
	if err != nil {
		t.Fatal(err)
	}
	rosterRef := write("workspace/automation/runtime-control/rosters/fixture.json", agentpaper.DailyRoster{SchemaVersion: 1, Strategies: []agentpaper.DailyStrategy{profile}})
	contextRef := write("runtime/context.json", agentpaper.DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "daily", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: now.Add(-time.Hour), ExpiresAt: now.Add(24 * time.Hour), OperationalReleaseID: "daily-release", ExactImageDigest: image, DecisionSHA256: decisionRef.SHA256, RosterReference: rosterRef, PlanReference: planRef, Simulation: true, LiveEffect: "none"})
	execution, contextSHA, err := agentpaper.LoadExecutionContext(filepath.Join(root, filepath.FromSlash(contextRef.Path)), root, image, now)
	if err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(root, "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, "daily-release", "1.0.0", "canary", "workspace/release.json", contextSHA, contextSHA, now.Format(time.RFC3339), now.Format(time.RFC3339))
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, CycleID: "agent-paper-20260910", TradingDate: "2026-09-10", Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionCash, IssuedAt: now, ExpiresAt: now.Add(15 * time.Minute), Rationale: "canonical cash", Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: "daily-release", TaskContextSHA256: contextSHA}}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: decision.Phase, OperationalReleaseID: "daily-release"}
	decisionRaw, _ := json.MarshalIndent(decision, "", "  ")
	decisionRaw = append(decisionRaw, '\n')
	inputRaw, _ := json.Marshal(input)
	inputRaw = append(inputRaw, '\n')
	if _, err = store.AcceptDailyDecision(context.Background(), "daily-release", decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw}, now); err != nil {
		t.Fatal(err)
	}
	directory := filepath.Join(root, "workspace", "automation", "agent-paper-inbox", decision.TradingDate)
	_ = os.MkdirAll(directory, 0o750)
	decisionPath := filepath.Join(directory, "premarket.json")
	inputPath := filepath.Join(directory, "premarket.input.json")
	if err = os.WriteFile(decisionPath, []byte(`{"partial":`), 0o440); err != nil {
		t.Fatal(err)
	}
	if restored, err := restoreDailyDecision(context.Background(), root, dbPath, decision.TradingDate, decision.Phase, execution, contextSHA); err != nil || !restored {
		t.Fatalf("partial publication recovery: %v", err)
	}
	for path, want := range map[string][]byte{decisionPath: decisionRaw, inputPath: inputRaw} {
		actual, _ := os.ReadFile(path)
		if !bytes.Equal(actual, want) {
			t.Fatalf("canonical bytes not restored: %s", path)
		}
	}
	if restored, err := restoreDailyDecision(context.Background(), root, dbPath, decision.TradingDate, decision.Phase, execution, contextSHA); err != nil || !restored {
		t.Fatalf("restoration retry: %v", err)
	}
	if pending, _ := filepath.Glob(filepath.Join(directory, ".daily-transport-*")); len(pending) != 0 {
		t.Fatal("transport staging was not cleaned")
	}
}
