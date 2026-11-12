package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Regime/signal values are synthetic at their external boundaries. Acceptance,
// exact revalidation, SQLite, the daily Portfolio caller, Risk and Broker CLI
// below are production code; the SDK remains the same isolated fixture.
func (f *lifecycleFixture) acceptEntry(t *testing.T, side agentpaperexecution.Side) {
	t.Helper()
	contextPath, inputPath, proposalPath := f.dailyInputFixture(t, agentpaper.ActiveDailyRegimeMarketRoot)
	read := func(path string, target any) {
		raw, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if err = json.Unmarshal(raw, target); err != nil {
			t.Fatal(err)
		}
	}
	ref := func(path string) agentpaperexecution.PortfolioEvidenceRef {
		raw, err := os.ReadFile(filepath.Join(f.root, filepath.FromSlash(path)))
		if err != nil {
			t.Fatal(err)
		}
		h := sha256.Sum256(raw)
		return agentpaperexecution.PortfolioEvidenceRef{Path: path, SHA256: hex.EncodeToString(h[:])}
	}
	var input agentpaper.InputSnapshot
	read(inputPath, &input)
	profile := input.Candidates[0].DailyStrategy
	var program agentpaperexecution.PortfolioProgramContext
	read(f.config.ProgramContextPath, &program)
	strategyPath := filepath.Join(f.root, filepath.FromSlash(program.StrategyContexts[0].Path))
	var strategy agentpaperexecution.PortfolioRuntimeContext
	read(strategyPath, &strategy)
	strategy.StrategyID, strategy.StrategyVersion, strategy.StrategyStage = profile.Strategy.ID, profile.Strategy.Version, profile.Strategy.Stage
	strategy.RoundTripCostsTWD = profile.RoundTripCostsTWD
	strategy.PlannedLossTWD = int64(strategy.StopDistancePoints*10 + strategy.RoundTripCostsTWD)
	strategy.StrategyStateReference = ref("strategies/state/A/1.0.0.json")
	writeCommandJSON(t, strategyPath, strategy)
	program.StrategyContexts[0] = ref(program.StrategyContexts[0].Path)
	writeCommandJSON(t, f.config.ProgramContextPath, program)

	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	proof := profile.PaperObservation
	proofDay, err := time.ParseInLocation(time.DateOnly, proof.TradingDate, portfolioTaipei())
	if err != nil {
		store.Close()
		t.Fatal(err)
	}
	proofAt := proofDay.Add(13*time.Hour + 45*time.Minute)
	// Prior qualification is fixture input in this private database; all new
	// decision/ownership/close events below use the production append APIs.
	seed, err := sql.Open("sqlite", f.config.DBPath)
	if err != nil {
		store.Close()
		t.Fatal(err)
	}
	_, err = seed.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, proof.ReleaseID, "1.0.0", "canary", "fixture", strings.Repeat("a", 64), strings.Repeat("a", 64), proofAt.Format(time.RFC3339Nano), proofAt.Format(time.RFC3339Nano))
	seed.Close()
	if err != nil {
		store.Close()
		t.Fatal(err)
	}
	for _, item := range []opsruntime.AgentPaperStateInput{
		{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "premarket_decision_accepted", Details: map[string]any{"action": "enter", "strategy_id": "A", "strategy_version": "1.0.0"}, At: proofAt},
		{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "agent_entry_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: proofAt},
		{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, State: "agent_exit_reconciled", Details: map[string]any{"state": "filled", "external_verified": true}, At: proofAt},
	} {
		if err = store.RecordAgentPaperState(context.Background(), item); err != nil {
			store.Close()
			t.Fatal(err)
		}
	}
	err = store.RecordAgentPaperDayResult(context.Background(), opsruntime.AgentPaperDayResultInput{ReleaseID: proof.ReleaseID, CycleID: proof.CycleID, At: proofAt, Result: agentpaper.DayResult{TradingDate: proof.TradingDate, FillCount: 2, EndOfDayFlat: true, Reconciled: true}})
	store.Close()
	if err != nil {
		t.Fatal(err)
	}

	var proposal agentpaper.DailyProposal
	read(proposalPath, &proposal)
	if f.realCapture {
		if err = os.Remove(inputPath); err != nil {
			t.Fatal(err)
		}
		input, proposal.InputSHA256 = f.capturePremarket(t, contextPath, inputPath, input.MarketBundleSHA256)
	}
	var market agentpaper.MarketEvidenceRoot
	for _, root := range input.MarketRoots {
		if root.Path == agentpaper.ActiveDailyRegimeMarketRoot {
			market = root
		}
	}
	if market.Path == "" {
		t.Fatal("TX Regime root missing")
	}
	proposal.Action, proposal.StrategyID, proposal.StrategyVersion = "select", "A", "1.0.0"
	proposal.Regime = &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: f.config.TradingDate, Product: "TMF", Session: "day", Direction: "Sideway", Volatility: "Normal", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: market.Path, SHA256: market.SHA256}}}
	writeCommandJSON(t, proposalPath, proposal)
	direction := "long"
	if side == agentpaperexecution.Sell {
		direction = "short"
	}
	sha := strings.Repeat("a", 64)
	day := f.config.TradingDate
	data := map[string]any{"signal_id": "sig-entry-fixture", "strategy_id": "A", "strategy_version": "1.0.0", "strategy_stage": "experimental_paper", "purpose": "paper", "as_of": day, "data_product": "TMF", "raw_signal": direction, "effective_signal": direction, "opening_gap_guard": map[string]any{"execution_date": day, "contract": "202610", "prior_close": 45000, "maximum_directional_gap_return": 0.1}, "signal_runtime_window": map[string]any{"as_of": day, "market_data_cutoff": day, "historical_config_unchanged": true, "prospective_extension_requested": true, "operational_session_evidence_used": false, "prospective_extension_used": true}, "portfolio_eligible": true, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "dry_run": false, "protective_stop_distance_points": 380, "artifact": "workspace/signals/fixture.json", "sha256": sha}
	writeCommandJSON(t, filepath.Join(f.root, "tools/strategy/bin/fixture.json"), map[string]any{"schema_version": "1", "tool": "strategy", "command": "evaluate", "run_id": "fixture", "timestamp": f.at.Format("2006-01-02T15:04:05Z07:00"), "status": "ok", "data": data, "evidence": []map[string]any{{"type": "fixture", "path": "fixture", "sha256": sha}}, "warnings": []string{}, "error": nil})
	if err = os.WriteFile(filepath.Join(f.root, "tools/strategy/bin/strategy.py"), []byte("from pathlib import Path\nprint(Path(__file__).with_name('fixture.json').read_text())\n"), 0600); err != nil {
		t.Fatal(err)
	}
	observer := func(context.Context, string, string, *papercontract.MarketRegime) paperday.RegimeShadowObservation {
		match := true
		return paperday.RegimeShadowObservation{Status: "observed", SpecID: agentpaper.ActiveDailyRegimeID, SpecVersion: "3.0.0", SpecSHA256: "9a5ae5cde8196a96228cc333ea5e4003de253c5680ca178faab3a73220ecc301", ActiveRegimeObserved: true, DirectionMatch: &match, VolatilityMatch: &match, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	}
	receipt, _, err := acceptDailySelection(context.Background(), f.root, f.config.DBPath, contextPath, inputPath, proposalPath, f.config.Now, observer)
	if err != nil || receipt.Action != agentpaper.ActionEnter {
		t.Fatalf("actual enter acceptance: %+v %v", receipt, err)
	}
	// The accept-selection command derives the premarket judgments from the
	// same snapshot the receipt binds: the file digest is the receipt's.
	snapshot, snapshotSHA, err := agentpaper.LoadInputSnapshot(inputPath)
	if err != nil || snapshotSHA != receipt.InputSHA256 {
		t.Fatalf("judgment snapshot binding: %q vs %q (%v)", snapshotSHA, receipt.InputSHA256, err)
	}
	acceptedProposal, _, err := agentpaper.LoadDailyProposal(proposalPath)
	if err != nil {
		t.Fatal(err)
	}
	execution, contextSHA, err := agentpaper.LoadExecutionContext(contextPath, f.root, f.config.RunningImageDigest, f.config.Now())
	if err != nil {
		t.Fatal(err)
	}
	if _, err = restoreDailyDecision(context.Background(), f.root, f.config.DBPath, receipt.TradingDate, receipt.Phase, execution, contextSHA); err != nil {
		t.Fatal(err)
	}
	decision, err := agentpaper.LoadDecision(filepath.Join(f.root, "workspace", "automation", "agent-paper-inbox", f.config.TradingDate, "premarket.json"))
	if err != nil {
		t.Fatal(err)
	}
	judgments := premarketJudgments(snapshot, acceptedProposal, decision)
	if len(judgments) != len(snapshot.Candidates) || len(judgments) == 0 {
		t.Fatalf("judgments=%d candidates=%d", len(judgments), len(snapshot.Candidates))
	}
	for _, judgment := range judgments {
		if judgment.StrategyID == "A" && (judgment.Reason != "decision_leg" || judgment.Entered || judgment.EffectiveSignal != direction) {
			t.Fatalf("accepted leg judgment: %+v", judgment)
		}
		if _, err := judgment.Event(f.at); err != nil {
			t.Fatalf("judgment %s: %v", judgment.StrategyID, err)
		}
	}
	f.steps = append(f.steps, map[string]string{"step": "premarket_enter_accept", "status": "passed"})
	f.config.SelectionContextPath = contextPath
	f.clock(8, 47)
}

func (f *lifecycleFixture) openAccepted(t *testing.T) {
	t.Helper()
	f.step(t, "accepted_daily_entry", func() (map[string]any, error) {
		return openDailyPortfolioWithBroker(context.Background(), f.config, f.factory)
	}, false)
	if f.submissions() != 1 || len(f.ledger(t).State.Book().Day) == 0 {
		t.Fatal("accepted enter did not create exactly one owned position")
	}
	_, _ = openDailyPortfolioWithBroker(context.Background(), f.config, f.factory)
	if f.submissions() != 1 || len(f.ledger(t).State.Book().Day) == 0 {
		t.Fatal("duplicate daily trigger changed ownership or resubmitted")
	}
	f.steps = append(f.steps, map[string]string{"step": "duplicate_daily_entry_no_resubmit", "status": "passed"})
}

func TestAcceptedDailyEntryCompletesRealPortfolioLifecycle(t *testing.T) {
	for _, side := range []agentpaperexecution.Side{agentpaperexecution.Buy, agentpaperexecution.Sell} {
		t.Run(string(side), func(t *testing.T) {
			f := newLifecycleFixture(t, side)
			f.acceptEntry(t, side)
			f.openAccepted(t)
			f.poll(t, false)
			f.finish(t)
			if f.submissions() != 2 {
				t.Fatal("entry/close count differs")
			}
		})
	}
}
