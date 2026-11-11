package main

import (
	"context"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"gopkg.in/yaml.v3"
)

func TestDailyRosterIncludesFrozenCandidateBeforeItsFirstPaperTrade(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	roster, _, err := previewDailyRoster(context.Background(), root, dbPath, "2026-09-16")
	if err != nil {
		t.Fatal(err)
	}
	var profile agentpaper.DailyStrategy
	for _, candidate := range roster.Strategies {
		if candidate.Strategy.ID == "tmf-sector-relative-sideway-reversal-provisional" && candidate.Strategy.Version == "0.1.2" {
			profile = candidate
		}
	}
	if profile.Strategy.ID == "" {
		t.Fatalf("first observation roster does not contain the intended candidate: %+v", roster.Strategies)
	}
	if profile.PaperObservation != (agentpaper.PaperObservation{}) {
		t.Fatal("candidate admission fabricated an observed Paper cycle")
	}
	if err := store.VerifyDailyStrategyEligibility(context.Background(), root, profile, "2026-09-16"); err != nil {
		t.Fatalf("receiving path rejected a valid first observation candidate: %v", err)
	}
	if err := store.VerifyDailyStrategyObservation(context.Background(), profile, "2026-09-16"); err == nil {
		t.Fatal("first admission was misrepresented as completed Paper evidence")
	}
}

func TestDailyRosterExcludesTheMultiDayLaneStrategyByItsDeclaredLane(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	roster, rejected, err := previewDailyRoster(context.Background(), root, dbPath, "2026-11-30")
	if err != nil {
		t.Fatal(err)
	}
	for _, candidate := range roster.Strategies {
		if candidate.Strategy.ID == "tmf-turn-of-month-long" {
			t.Fatal("the multi-day lane strategy entered the day roster")
		}
	}
	found := false
	for _, item := range rejected {
		if item["strategy"] == "tmf-turn-of-month-long@0.1.0" {
			found = item["reason"] == "multi_day_lane_not_daily"
		}
	}
	if !found {
		t.Fatalf("multi-day lane strategy was not excluded by its lane: %v", rejected)
	}
}

func TestFirstProvisionalEnterPassesTheActualSelectionReceiver(t *testing.T) {
	ctx := context.Background()
	source, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	root := t.TempDir()
	write := func(name string, raw []byte) string {
		path := filepath.Join(root, filepath.FromSlash(name))
		if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, raw, 0o640); err != nil {
			t.Fatal(err)
		}
		return path
	}
	id, version := "tmf-sector-relative-sideway-reversal-provisional", "0.1.1"
	for _, name := range []string{
		"strategies/library/" + id + "/" + version + ".yaml", "strategies/state/" + id + "/" + version + ".json",
		"workspace/validation/provisional-paper/" + id + "-" + version + ".json",
		"workspace/research/cycles/research-20260909-sector-paper-exit/baseline-0.1.1.yaml",
		"workspace/research/cycles/research-20260909-sector-paper-exit/hypothesis-0.1.1.yaml",
		"workspace/research/cycles/research-20260909-sector-paper-exit/paper-contract-0.1.1.yaml",
		"workspace/research/cycles/research-20260909-sector-paper-exit/aws-development-evidence.yaml",
		"workspace/decisions/2026-09-10-independent-component-releases.md", paperday.DailyPlanPath,
	} {
		raw, err := os.ReadFile(filepath.Join(source, filepath.FromSlash(name)))
		if err != nil {
			t.Fatal(err)
		}
		write(name, raw)
	}
	ref := func(name string) agentpaper.EvidenceReference {
		sha, err := runtimeFileSHA256(filepath.Join(root, filepath.FromSlash(name)))
		if err != nil {
			t.Fatal(err)
		}
		return agentpaper.EvidenceReference{Path: name, SHA256: sha}
	}
	writeJSON := func(name string, value any) string {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		return write(name, raw)
	}
	binding := agentpaper.StrategyBinding{ID: id, Version: version, Stage: "provisional_paper", DefinitionSHA256: ref("strategies/library/" + id + "/" + version + ".yaml").SHA256, StateSHA256: ref("strategies/state/" + id + "/" + version + ".json").SHA256}
	profile, err := agentpaper.ResolveDailyStrategy(root, binding, agentpaper.PaperObservation{})
	if err != nil {
		t.Fatal(err)
	}
	writeJSON("workspace/automation/runtime-control/rosters/test.json", agentpaper.DailyRoster{SchemaVersion: 1, Strategies: []agentpaper.DailyStrategy{profile}})
	now := time.Date(2026, 9, 16, 8, 20, 0, 0, paperday.Taipei())
	day, sha := now.Format(time.DateOnly), strings.Repeat("a", 64)
	image := "sha256:" + sha
	t.Setenv("AIQL_IMAGE_DIGEST", image)
	contextPath := writeJSON("context.json", agentpaper.DailyRuntimeContext{SchemaVersion: 1, ContextID: "paper-daily-selection", TaskID: "test-candidate", Mode: "paper", Status: "active", Product: "TMF", ExecutionSession: "day", MaximumTotalContracts: 1, MaximumPlannedLossTWD: 4000, NotBefore: now.Add(-time.Hour), ExpiresAt: now.AddDate(0, 1, 0), OperationalReleaseID: "test-release", ExactImageDigest: image, DecisionSHA256: ref("workspace/decisions/2026-09-10-independent-component-releases.md").SHA256, RosterReference: ref("workspace/automation/runtime-control/rosters/test.json"), PlanReference: ref(paperday.DailyPlanPath), Simulation: true, LiveEffect: "none"})
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, IssuedAt: now.Add(-time.Minute), ExpiresAt: now.Add(10 * time.Minute), OperationalReleaseID: "test-release", ExactImageDigest: image, TaskContextSHA256: ref("context.json").SHA256, Candidates: []agentpaper.DailyCandidate{{DailyStrategy: profile, Eligible: true}}, Selection: agentpaper.DailySelectionSource{Mode: "ai"}, MarketBundleSHA256: sha, Position: agentpaper.PaperPosition{Verified: true, AsOf: now, IdentifiersRedacted: true}, NewRiskPermitted: true, Simulation: true, LiveEffect: "none"}
	for _, path := range profile.MarketRoots {
		writeJSON(path+"/fixture.json", map[string]any{"fixture": true})
		market, err := agentpaper.FingerprintMarketRoot(root, path)
		if err != nil {
			t.Fatal(err)
		}
		input.MarketRoots = append(input.MarketRoots, market)
	}
	inputPath := writeJSON("input.json", input)
	var market agentpaper.MarketEvidenceRoot
	for _, candidate := range input.MarketRoots {
		if candidate.Path == agentpaper.ActiveDailyRegimeMarketRoot {
			market = candidate
		}
	}
	if market.Path == "" {
		t.Fatal("active v2 TX market root is missing")
	}
	proposalPath := writeJSON("proposal.json", agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: id, StrategyVersion: version, Rationale: "isolated first observation", InputSHA256: ref("input.json").SHA256, Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: day, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: market.Path, SHA256: market.SHA256}}}})
	data := map[string]any{"signal_id": "sig-fixture", "strategy_id": id, "strategy_version": version, "strategy_stage": "provisional_paper", "purpose": "paper", "as_of": day, "data_product": "TMF", "raw_signal": "long", "effective_signal": "long", "opening_gap_guard": map[string]any{"execution_date": day, "contract": "202610", "prior_close": 30000, "maximum_directional_gap_return": 0.1}, "signal_runtime_window": map[string]any{"as_of": day, "market_data_cutoff": day, "historical_config_unchanged": true, "prospective_extension_requested": true, "operational_session_evidence_used": false, "prospective_extension_used": true}, "portfolio_eligible": true, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "dry_run": false, "protective_stop_distance_points": 380, "artifact": "workspace/signals/fixture.json", "sha256": sha}
	writeJSON("tools/strategy/bin/fixture.json", map[string]any{"schema_version": "1", "tool": "strategy", "command": "evaluate", "run_id": "fixture", "timestamp": now.Format(time.RFC3339), "status": "ok", "data": data, "evidence": []map[string]any{{"type": "fixture", "path": "fixture", "sha256": sha}}, "warnings": []string{}, "error": nil})
	write("tools/strategy/bin/strategy.py", []byte("from pathlib import Path\nprint(Path(__file__).with_name('fixture.json').read_text())\n"))
	write("tools/market/bin/market.py", []byte("raise RuntimeError('market must not run in receiver test')\n"))
	dbPath := filepath.Join(root, "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, "test-release", "1.0.0", "canary", "fixture", sha, sha, now.Format(time.RFC3339), now.Format(time.RFC3339))
	if err != nil {
		t.Fatal(err)
	}
	observer := func(match bool) activeRegimeObserver {
		return func(context.Context, string, string, *papercontract.MarketRegime) paperday.RegimeShadowObservation {
			return paperday.RegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: day, SourceProduct: "TX", SourceAsOf: "2026-09-15", SpecID: agentpaper.ActiveDailyRegimeID, SpecVersion: "3.0.0", SpecSHA256: "9a5ae5cde8196a96228cc333ea5e4003de253c5680ca178faab3a73220ecc301", Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: sha, ActiveRegimeObserved: true, ActiveDirection: "Sideway", ActiveVolatility: "Normal", DirectionMatch: &match, VolatilityMatch: &match, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
		}
	}
	if _, _, err = acceptDailySelection(ctx, root, dbPath, contextPath, inputPath, proposalPath, func() time.Time { return now }, observer(false)); err == nil {
		t.Fatal("proposal differing from the deterministic v3 Regime was accepted")
	}
	if _, found, readErr := store.AcceptedDailyDecision(ctx, day, agentpaper.PhasePremarket); readErr != nil || found {
		t.Fatalf("rejected v2 proposal reached SQLite: %v", readErr)
	}
	// An all-flat day keeps its Regime for the Host's E1/T1/B1/D1 entry
	// rules; the receiver re-derives it exactly like a selection's.
	flatRegime := &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: day, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: market.Path, SHA256: market.SHA256}}}
	flatPath := writeJSON("flat-proposal.json", agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "every strategy is flat", InputSHA256: ref("input.json").SHA256, Intents: []agentpaper.StrategyIntent{{Strategy: profile.Strategy, Side: "flat", Reason: "signal_not_triggered"}}, Regime: flatRegime})
	flatDB := filepath.Join(root, "flat-runtime.sqlite3")
	if flatStore, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: flatDB}); err != nil {
		t.Fatal(err)
	} else {
		flatStore.Close()
	}
	if flatSQL, err := sql.Open("sqlite", flatDB); err != nil {
		t.Fatal(err)
	} else {
		if _, err = flatSQL.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, "test-release", "1.0.0", "canary", "fixture", sha, sha, now.Format(time.RFC3339), now.Format(time.RFC3339)); err != nil {
			t.Fatal(err)
		}
		flatSQL.Close()
	}
	if _, _, err = acceptDailySelection(ctx, root, flatDB, contextPath, inputPath, flatPath, func() time.Time { return now }, observer(false)); err == nil {
		t.Fatal("cash carrying a regime that differs from the deterministic v3 Regime was accepted")
	}
	flatReceipt, _, err := acceptDailySelection(ctx, root, flatDB, contextPath, inputPath, flatPath, func() time.Time { return now }, observer(true))
	if err != nil || flatReceipt.Action != agentpaper.ActionCash {
		t.Fatalf("all-flat cash with the re-derived regime was not accepted: %+v %v", flatReceipt, err)
	}
	flatStore, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: flatDB})
	if err != nil {
		t.Fatal(err)
	}
	stored, found, err := flatStore.AcceptedDailyDecision(ctx, day, agentpaper.PhasePremarket)
	flatStore.Close()
	var storedProposal agentpaper.DailyProposal
	if err != nil || !found || json.Unmarshal(stored.ProposalBytes, &storedProposal) != nil || storedProposal.Regime == nil || storedProposal.Regime.Direction != "Sideway" {
		t.Fatalf("the accepted cash decision must keep its regime for the Host entry rules: found=%v err=%v %+v", found, err, storedProposal)
	}
	receipt, replayed, err := acceptDailySelection(ctx, root, dbPath, contextPath, inputPath, proposalPath, func() time.Time { return now }, observer(true))
	if err != nil || replayed || receipt.Action != agentpaper.ActionEnter {
		t.Fatalf("actual first enter was not accepted: receipt=%+v replay=%v err=%v", receipt, replayed, err)
	}
	if _, found, err := store.AcceptedDailyDecision(ctx, day, agentpaper.PhasePremarket); err != nil || !found {
		t.Fatalf("accepted candidate did not reach SQLite: %v", err)
	}
	if store.VerifyDailyStrategyObservation(ctx, profile, day) == nil {
		t.Fatal("accepting a decision fabricated a completed trade")
	}
	// Keep all referenced bytes and checksums consistent while pointing at a
	// different research hypothesis. Same product/version/Success is insufficient.
	readMap := func(name string) map[string]any {
		raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(name)))
		if err != nil {
			t.Fatal(err)
		}
		var value map[string]any
		if err := yaml.Unmarshal(raw, &value); err != nil {
			t.Fatal(err)
		}
		return value
	}
	wrongPath := "workspace/research/wrong-hypothesis.json"
	writeJSON(wrongPath, map[string]any{"hypothesis_id": "another-strategy", "version": version})
	evidencePath := "workspace/research/cycles/research-20260909-sector-paper-exit/aws-development-evidence.yaml"
	evidence := readMap(evidencePath)
	subject := evidence["frozen_subject"].(map[string]any)
	subject["hypothesis"], subject["hypothesis_sha256"] = wrongPath, ref(wrongPath).SHA256
	writeJSON(evidencePath, evidence)
	admissionPath := "workspace/validation/provisional-paper/" + id + "-" + version + ".json"
	admission := readMap(admissionPath)
	admission["assessment"].(map[string]any)["aws_development_evidence_reference"] = ref(evidencePath)
	writeJSON(admissionPath, admission)
	statePath := "strategies/state/" + id + "/" + version + ".json"
	state := readMap(statePath)
	state["provisional_paper_admission"] = ref(admissionPath)
	writeJSON(statePath, state)
	profile.Strategy.StateSHA256 = ref(statePath).SHA256
	if agentpaper.ValidateProvisionalDailyAdmission(root, profile) == nil {
		t.Fatal("another hypothesis fingerprint was accepted as this strategy's research")
	}
	definitionPath := "strategies/library/" + id + "/" + version + ".yaml"
	definition := readMap(definitionPath)
	definition["candidate"].(map[string]any)["research_lineage"].(map[string]any)["hypothesis_fingerprint"] = ref(wrongPath).SHA256
	writeJSON(definitionPath, definition)
	profile.Strategy.DefinitionSHA256 = ref(definitionPath).SHA256
	if agentpaper.ValidateProvisionalDailyAdmission(root, profile) == nil {
		t.Fatal("different hypothesis identity was accepted despite matching checksums")
	}
}
