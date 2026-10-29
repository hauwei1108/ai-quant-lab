package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

type shadowCLIEvaluator struct {
	artifact string
	sha      string
}

func (e shadowCLIEvaluator) EvaluatePaper(_ context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	return runtimeintegration.EvaluationResult{PortfolioEligible: true, Identity: request.Identity, Product: "TMF", Session: "day", AsOf: request.AsOf, Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-01234567890123456789", ArtifactPath: e.artifact, ArtifactSHA256: e.sha, Raw: "long", Effective: "long", ProtectiveStopDistancePoints: 380}}, nil
}

type shadowCLIFiller struct {
	requests []toolclient.StrategyShadowFillRequest
}

func (f *shadowCLIFiller) ShadowFill(_ context.Context, request toolclient.StrategyShadowFillRequest) (toolclient.Result, error) {
	f.requests = append(f.requests, request)
	fill := map[string]any{"status": "filled", "fill_program": "day_flat_fixed_stop_fill", "direction": "long", "entry_price": 24000.0, "exit_price": 23988.0, "net_pnl_points": -24.0, "net_pnl_twd": -240.0, "order_effect": "none", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}
	data := map[string]any{"strategy_id": request.StrategyID, "strategy_version": request.StrategyVersion, "as_of": "2026-10-13", "fill": fill, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false}
	return toolclient.Result{Envelope: contract.Envelope{SchemaVersion: "1", Tool: "strategy", Command: "shadow-fill", Status: "ok", Data: data, Evidence: []map[string]any{}, Warnings: []any{}}}, nil
}

func TestDailyReviewShadowLedgerRecordsRosterCandidatesAndReadsBack(t *testing.T) {
	p := newPaperControlTestFixture(t)
	ctx := context.Background()
	day := p.f.config.TradingDate
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: p.f.config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	candidates := []agentpaper.DailyCandidate{
		{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "bank", Version: "0.1.0"}, SignalConfig: agentpaper.EvidenceReference{Path: "workspace/configs/bank.yaml"}}, Eligible: true},
		{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "sector", Version: "0.1.2"}, SignalConfig: agentpaper.EvidenceReference{Path: "workspace/configs/sector.yaml"}}, Eligible: false, Reason: "regime_not_applicable"},
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: day, Phase: agentpaper.PhasePremarket, CycleID: "agent-paper-" + strings.ReplaceAll(day, "-", ""), IssuedAt: p.f.at, ExpiresAt: p.f.at.Add(10 * time.Minute), Action: agentpaper.ActionCash, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: p.binding.ReleaseID}}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: day, Phase: agentpaper.PhasePremarket, OperationalReleaseID: p.binding.ReleaseID, Candidates: candidates}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "cash fixture"}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := json.Marshal(input)
	proposalRaw, _ := json.Marshal(proposal)
	if _, err = store.AcceptDailyDecision(ctx, p.binding.ReleaseID, decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: proposalRaw}, p.f.at); err != nil {
		t.Fatal(err)
	}
	observation := opsruntime.DailyRegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: day, SourceProduct: "TX", SourceAsOf: "2026-10-09", SpecID: "tmf-daily-tx-source-two-dimensional", SpecVersion: "3.0.0", SpecSHA256: "9a5ae5cde8196a96228cc333ea5e4003de253c5680ca178faab3a73220ecc301", Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: strings.Repeat("d", 64), SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	observationRaw, _ := json.Marshal(observation)
	if _, err = store.RecordDailyRegimeShadow(ctx, day, proposalRaw, observationRaw, p.f.at); err != nil {
		t.Fatal(err)
	}
	artifactPath := filepath.Join(p.f.root, "workspace", "signals", day, "sig-01234567890123456789.json")
	artifact, _ := json.Marshal(map[string]any{"schema_version": "1", "signal_id": "sig-01234567890123456789", "strategy_id": "bank", "purpose": "paper", "as_of": day, "raw_signal": "long", "effective_signal": "long", "signal_detail": map[string]any{"as_of": day, "raw_signal": "long", "decision_reason": "government_net_buy"}, "regime_gate": map[string]any{"passed": true, "reason": "market_regime_applicable"}})
	if err = os.MkdirAll(filepath.Dir(artifactPath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(artifactPath, artifact, 0o640); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(artifact)
	evidencePath := filepath.Join(p.f.root, "workspace", "data", "market", "session-evidence", "tmf-"+day+"-"+p.binding.ReleaseID+".json")
	if err = os.MkdirAll(filepath.Dir(evidencePath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(evidencePath, []byte("{}\n"), 0o640); err != nil {
		t.Fatal(err)
	}
	filler := &shadowCLIFiller{}
	priorTools := shadowLedgerTools
	shadowLedgerTools = func(string) (paperday.ShadowLedgerInputs, error) {
		return paperday.ShadowLedgerInputs{Evaluate: shadowCLIEvaluator{artifact: artifactPath, sha: hex.EncodeToString(digest[:])}, Fill: filler}, nil
	}
	t.Cleanup(func() { shadowLedgerTools = priorTools })

	summary, _ := recordStrategyShadowLedger(ctx, store, p.f.root, day, opsruntime.DailyResearchReview{}, p.f.at.Add(24*time.Hour))
	if summary["status"] != "recorded" || summary["records"] != 2 || summary["filled"] != 2 || summary["session_evidence"] != true || summary["regime_shadow"] != true || summary["paper_effect"] != "none" {
		t.Fatalf("shadow summary: %+v", summary)
	}
	if len(filler.requests) != 2 || filler.requests[0].SessionEvidencePath != "workspace/data/market/session-evidence/tmf-"+day+"-"+p.binding.ReleaseID+".json" || filepath.Dir(filler.requests[0].SignalArtifactPath) != "workspace/signals/"+day {
		t.Fatalf("fill requests: %+v", filler.requests)
	}
	records, err := store.StrategyShadows(ctx, day)
	if err != nil || len(records) != 2 || records[0].StrategyID != "bank" || records[0].Revision != 1 || records[0].Fill.Status != "filled" || records[0].Signal.DecisionReason != "government_net_buy" || records[0].Selected || records[1].CandidateEligible || records[1].CandidateReason != "regime_not_applicable" || records[0].ReleaseID != p.binding.ReleaseID {
		t.Fatalf("stored shadows: %+v err=%v", records, err)
	}
	replay, _ := recordStrategyShadowLedger(ctx, store, p.f.root, day, opsruntime.DailyResearchReview{}, p.f.at.Add(25*time.Hour))
	strategies := replay["strategies"].([]map[string]any)
	if replay["status"] != "recorded" || strategies[0]["replayed"] != true || strategies[0]["revision"] != 1 {
		t.Fatalf("recomputation was not a replay: %+v", replay)
	}
	skipped, _ := recordStrategyShadowLedger(ctx, store, p.f.root, "2026-10-12", opsruntime.DailyResearchReview{}, p.f.at)
	if skipped["status"] != "skipped" || skipped["reason"] != "premarket_decision_unavailable" {
		t.Fatalf("missing decision invented shadows: %+v", skipped)
	}
	store.Close()

	var out, stderr bytes.Buffer
	if code := run([]string{"paper-portfolio", "shadow-ledger", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--trading-date", day}, &out, &stderr); code != 0 {
		t.Fatalf("shadow-ledger read failed: code=%d stderr=%s", code, stderr.String())
	}
	var read map[string]any
	if json.Unmarshal(out.Bytes(), &read) != nil || read["status"] != "ok" || read["transaction_authority"] != false || len(read["records"].([]any)) != 2 || len(read["summary_through_date"].([]any)) != 2 {
		t.Fatalf("shadow-ledger output: %s", out.String())
	}
	out.Reset()
	stderr.Reset()
	if code := run([]string{"paper-portfolio", "shadow-ledger", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath}, &out, &stderr); code != 2 {
		t.Fatalf("shadow-ledger without a trading date was accepted: %s", out.String())
	}
}

func TestShadowSessionEvidencePathPrefersTheReleaseFileAndIgnoresEmptyOnes(t *testing.T) {
	root := t.TempDir()
	directory := filepath.Join(root, "workspace", "data", "market", "session-evidence")
	if err := os.MkdirAll(directory, 0o750); err != nil {
		t.Fatal(err)
	}
	if shadowSessionEvidencePath(root, "2026-10-29", "rel") != "" {
		t.Fatal("missing evidence produced a path")
	}
	if err := os.WriteFile(filepath.Join(directory, "tmf-2026-10-29-other.json"), []byte("{}"), 0o640); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(directory, "tmf-2026-10-29-rel.json"), nil, 0o640); err != nil {
		t.Fatal(err)
	}
	if got := shadowSessionEvidencePath(root, "2026-10-29", "rel"); got != "workspace/data/market/session-evidence/tmf-2026-10-29-other.json" {
		t.Fatalf("empty release file was not skipped: %q", got)
	}
	if err := os.WriteFile(filepath.Join(directory, "tmf-2026-10-29-rel.json"), []byte("{}"), 0o640); err != nil {
		t.Fatal(err)
	}
	if got := shadowSessionEvidencePath(root, "2026-10-29", "rel"); got != "workspace/data/market/session-evidence/tmf-2026-10-29-rel.json" {
		t.Fatalf("release file was not preferred: %q", got)
	}
}
