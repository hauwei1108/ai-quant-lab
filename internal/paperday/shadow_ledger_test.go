package paperday

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

const shadowTestSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

type shadowEvaluator struct {
	results  map[string]runtimeintegration.EvaluationResult
	requests []runtimeintegration.PaperEvaluationRequest
}

func (e *shadowEvaluator) EvaluatePaper(_ context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	e.requests = append(e.requests, request)
	result, ok := e.results[request.Identity.ID]
	if !ok {
		return runtimeintegration.EvaluationResult{}, errors.New("evaluation failed")
	}
	result.Identity, result.AsOf = request.Identity, request.AsOf
	return result, nil
}

type shadowFiller struct {
	fill     map[string]any
	requests []toolclient.StrategyShadowFillRequest
}

func (f *shadowFiller) ShadowFill(_ context.Context, request toolclient.StrategyShadowFillRequest) (toolclient.Result, error) {
	f.requests = append(f.requests, request)
	data := map[string]any{"strategy_id": request.StrategyID, "strategy_version": request.StrategyVersion, "as_of": "2026-10-29", "fill": f.fill, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false}
	return toolclient.Result{ExitCode: 0, Envelope: contract.Envelope{SchemaVersion: "1", Tool: "strategy", Command: "shadow-fill", Status: "ok", Data: data, Evidence: []map[string]any{}, Warnings: []any{}}}, nil
}

func writeShadowArtifact(t *testing.T, root, day, id, raw, effective string, gatePassed bool) (string, string) {
	t.Helper()
	signalID := "sig-" + hex.EncodeToString([]byte(id + "0000000000"))[:20]
	artifact, _ := json.Marshal(map[string]any{"schema_version": "1", "signal_id": signalID, "strategy_id": id, "strategy_version": "0.1.0", "purpose": "paper", "as_of": day, "data_product": "TMF", "raw_signal": raw, "effective_signal": effective, "signal_detail": map[string]any{"as_of": day, "raw_signal": raw, "decision_reason": "rule_" + id}, "regime_gate": map[string]any{"passed": gatePassed, "reason": "gate_" + id}, "portfolio_eligible": true, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "lifecycle_effect": "none"})
	path := filepath.Join(root, "workspace", "signals", day, signalID+".json")
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, artifact, 0o640); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(artifact)
	return signalID, hex.EncodeToString(digest[:])
}

func shadowInputs(t *testing.T, root string) (ShadowLedgerInputs, *shadowEvaluator, *shadowFiller) {
	t.Helper()
	day := "2026-10-29"
	candidates := []agentpaper.DailyCandidate{}
	for _, id := range []string{"bank", "sector", "lending"} {
		candidates = append(candidates, agentpaper.DailyCandidate{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: id, Version: "0.1.0"}, SignalConfig: agentpaper.EvidenceReference{Path: "workspace/configs/" + id + ".yaml"}}, Eligible: id != "lending", Reason: map[bool]string{true: "regime_not_applicable"}[id == "lending"]})
	}
	bankID, bankSHA := writeShadowArtifact(t, root, day, "bank", "long", "long", true)
	sectorID, sectorSHA := writeShadowArtifact(t, root, day, "sector", "short", "flat", false)
	evaluator := &shadowEvaluator{results: map[string]runtimeintegration.EvaluationResult{
		"bank":   {PortfolioEligible: true, Product: "TMF", Session: "day", Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: bankID, ArtifactPath: filepath.Join(root, "workspace", "signals", day, bankID+".json"), ArtifactSHA256: bankSHA, Raw: "long", Effective: "long", ProtectiveStopDistancePoints: 380, Execution: &runtimeintegration.SignalExecutionBinding{ExecutionDate: day, Contract: "202511"}}},
		"sector": {PortfolioEligible: true, Product: "TMF", Session: "day", Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: sectorID, ArtifactPath: "workspace/signals/" + day + "/" + sectorID + ".json", ArtifactSHA256: sectorSHA, Raw: "short", Effective: "flat"}},
	}}
	net, entry, exit := -120.0, 24000.0, 23988.0
	filler := &shadowFiller{fill: map[string]any{"status": "filled", "fill_program": "day_flat_fixed_stop_fill", "label_convention": "source_minute_end_label", "direction": "long", "entry_price": entry, "exit_price": exit, "entry_source_bar_label": "08:48", "exit_source_bar_label": "13:42", "exit_reason": "scheduled_flatten_price_proxy", "gross_pnl_points": -12.0, "cost_points": 12.0, "net_pnl_points": -24.0, "net_pnl_twd": net, "session_evidence_sha256": shadowTestSHA, "near_contract": "TMFK5", "order_effect": "none", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}}
	actual := -400.0
	inputs := ShadowLedgerInputs{Root: root, TradingDate: day, Candidates: candidates, Proposal: agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: day, Phase: agentpaper.PhasePremarket, Action: "select", StrategyID: "bank", StrategyVersion: "0.1.0", NetTarget: 1, Intents: []agentpaper.StrategyIntent{{Strategy: agentpaper.StrategyBinding{ID: "bank", Version: "0.1.0"}, Side: "long", Contracts: 1}, {Strategy: agentpaper.StrategyBinding{ID: "sector", Version: "0.1.0"}, Side: "flat", Reason: "signal_not_triggered"}, {Strategy: agentpaper.StrategyBinding{ID: "lending", Version: "0.1.0"}, Side: "flat", Reason: "regime_not_applicable"}}}, Decision: agentpaper.Decision{TradingDate: day, Action: agentpaper.ActionEnter, Legs: []agentpaper.DecisionLeg{{Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "bank", Version: "0.1.0"}}}}, ActualByStrategy: map[string]float64{"bank@0.1.0": actual}, Regime: opsruntime.DailyRegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: day, SourceProduct: "TX", SpecSHA256: regimeShadowSpecSHA256, Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: shadowTestSHA}, RegimeFound: true, SessionEvidencePath: "workspace/data/market/session-evidence/tmf-" + day + "-rel.json", Evaluate: evaluator, Fill: filler}
	return inputs, evaluator, filler
}

func TestShadowLedgerRecordsEveryCandidateWithoutAuthority(t *testing.T) {
	root := t.TempDir()
	inputs, evaluator, filler := shadowInputs(t, root)
	records := ComputeStrategyShadows(context.Background(), inputs)
	if len(records) != 3 || len(evaluator.requests) != 3 || len(filler.requests) != 1 {
		t.Fatalf("records=%d evaluations=%d fills=%d", len(records), len(evaluator.requests), len(filler.requests))
	}
	byID := map[string]opsruntime.StrategyShadowRecord{}
	for _, record := range records {
		byID[record.StrategyID] = record
		if record.SelectorEffect != "none" || record.PaperEffect != "none" || record.RiskEffect != "none" || record.BrokerEffect != "none" || record.LiveEffect != "none" || record.Session != "day" || record.TradingDate != "2026-10-29" || record.Regime.Status != "observed" || record.Regime.Direction != "Sideway" {
			t.Fatalf("record authority or regime wrong: %+v", record)
		}
	}
	bank := byID["bank"]
	if !bank.Selected || bank.Signal.Status != "observed" || bank.Signal.Effective != "long" || bank.Signal.DecisionReason != "rule_bank" || bank.Signal.ExecutionContract != "202511" || bank.Signal.ProtectiveStopDistancePoints != 380 || bank.Fill.Status != "filled" || bank.Fill.NetPNLTWD == nil || *bank.Fill.NetPNLTWD != -120 || bank.Fill.SessionEvidencePath != inputs.SessionEvidencePath || bank.Fill.NearContract != "TMFK5" {
		t.Fatalf("selected bank shadow: %+v", bank)
	}
	if bank.Intent == nil || bank.Intent.Side != "long" || bank.Intent.Contracts != 1 || byID["sector"].Intent == nil || byID["sector"].Intent.Side != "flat" || byID["sector"].Intent.Reason != "signal_not_triggered" {
		t.Fatalf("intents were not carried into the ledger: %+v %+v", bank.Intent, byID["sector"].Intent)
	}
	if bank.Actual == nil || bank.Actual.Action != "enter" || bank.Actual.Side != string(agentpaper.SideBuy) || *bank.Actual.RealizedNetPNLTWD != -400 || bank.Actual.ShadowMinusActualTWD == nil || *bank.Actual.ShadowMinusActualTWD != 280 {
		t.Fatalf("actual comparison: %+v", bank.Actual)
	}
	sector := byID["sector"]
	if sector.Selected || sector.Actual != nil || sector.Signal.Raw != "short" || sector.Signal.Effective != "flat" || sector.Fill.Status != "no_entry" || sector.Fill.Reason != "regime_gate:gate_sector" || sector.Signal.RegimeGatePassed == nil || *sector.Signal.RegimeGatePassed {
		t.Fatalf("gated sector shadow: %+v", sector)
	}
	lending := byID["lending"]
	if lending.CandidateEligible || lending.CandidateReason != "regime_not_applicable" || lending.Signal.Status != "not_observed" || lending.Signal.Reason != "evaluation_failed" || lending.Fill.Status != "not_observed" {
		t.Fatalf("failed evaluation must stay not_observed: %+v", lending)
	}
	request := evaluator.requests[0]
	if request.Product != "TMF" || request.Session != "day" || request.AsOf != "2026-10-29" || request.ConfigPath != "workspace/configs/bank.yaml" || filepath.Dir(filepath.ToSlash(request.MarketRegimePath)) != "workspace/automation/agent-paper-inbox/2026-10-29/calculations" {
		t.Fatalf("evaluation request: %+v", request)
	}
	raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(request.MarketRegimePath)))
	if err != nil {
		t.Fatal(err)
	}
	var regime map[string]any
	if json.Unmarshal(raw, &regime) != nil || regime["direction"] != "Sideway" || regime["volatility"] != "Normal" || regime["as_of"] != "2026-10-29" || regime["final_decider"] != shadowRegimeDecider || regime["confidence"] != 0.8 {
		t.Fatalf("shadow regime artifact: %s", raw)
	}
	fill := filler.requests[0]
	if fill.StrategyID != "bank" || fill.SignalArtifactPath != bank.Signal.ArtifactPath || filepath.Dir(fill.SignalArtifactPath) != "workspace/signals/2026-10-29" || fill.SessionEvidencePath != inputs.SessionEvidencePath {
		t.Fatalf("fill request: %+v", fill)
	}
	again := ComputeStrategyShadows(context.Background(), inputs)
	first, _ := json.Marshal(records)
	second, _ := json.Marshal(again)
	if string(first) != string(second) {
		t.Fatal("recomputation changed the shadow records")
	}
}

func TestShadowLedgerReportsMissingRegimeEvidenceAndFillAsNotObserved(t *testing.T) {
	root := t.TempDir()
	inputs, evaluator, filler := shadowInputs(t, root)
	inputs.RegimeFound = false
	for _, record := range ComputeStrategyShadows(context.Background(), inputs) {
		if record.Regime.Status != "not_observed" || record.Regime.Reason != "regime_shadow_not_recorded" || record.Signal.Status != "not_observed" || record.Signal.Reason != "regime_unavailable" || record.Fill.Status != "not_observed" {
			t.Fatalf("missing regime invented a signal: %+v", record)
		}
	}
	if len(evaluator.requests) != 0 {
		t.Fatal("evaluation ran without a regime")
	}
	inputs, evaluator, filler = shadowInputs(t, root)
	inputs.SessionEvidencePath = ""
	records := ComputeStrategyShadows(context.Background(), inputs)
	if records[0].Signal.Status != "observed" || records[0].Fill.Status != "not_observed" || records[0].Fill.Reason != "session_evidence_unavailable" || records[0].Fill.Direction != "long" || len(filler.requests) != 0 {
		t.Fatalf("missing evidence: %+v fills=%d", records[0], len(filler.requests))
	}
	inputs, _, filler = shadowInputs(t, root)
	filler.fill["paper_effect"] = "entered"
	if records = ComputeStrategyShadows(context.Background(), inputs); records[0].Fill.Status != "not_observed" || records[0].Fill.Reason != "fill_tool_authority_invalid" {
		t.Fatalf("fill with authority was accepted: %+v", records[0].Fill)
	}
	inputs, _, filler = shadowInputs(t, root)
	filler.fill = map[string]any{"status": "blocked", "reason": "opening_gap_guard", "direction": "long", "order_effect": "none", "paper_effect": "none", "risk_effect": "none", "broker_effect": "none", "live_effect": "none"}
	if records = ComputeStrategyShadows(context.Background(), inputs); records[0].Fill.Status != "blocked" || records[0].Fill.Reason != "opening_gap_guard" || records[0].Actual.ShadowMinusActualTWD != nil {
		t.Fatalf("blocked fill: %+v", records[0].Fill)
	}
	// A day observed under an earlier specification is not evidence of 3.0.0.
	inputs, evaluator, _ = shadowInputs(t, root)
	inputs.Regime.SpecSHA256 = shadowTestSHA
	for _, record := range ComputeStrategyShadows(context.Background(), inputs) {
		if record.Regime.Status != "not_observed" || record.Regime.Reason != "regime_spec_superseded" || record.Signal.Status != "not_observed" {
			t.Fatalf("superseded regime spec was labelled as current: %+v", record)
		}
	}
	if len(evaluator.requests) != 0 {
		t.Fatal("evaluation ran under a superseded regime specification")
	}
	inputs, evaluator, _ = shadowInputs(t, root)
	tampered := evaluator.results["bank"]
	tampered.Signal.ArtifactSHA256 = shadowTestSHA
	evaluator.results["bank"] = tampered
	if records = ComputeStrategyShadows(context.Background(), inputs); records[0].Signal.Status != "not_observed" || records[0].Signal.Reason != "artifact_unavailable" {
		t.Fatalf("artifact hash mismatch was accepted: %+v", records[0].Signal)
	}
}

func TestShadowLedgerStopsAtTheBudgetWithoutWaitingOnTools(t *testing.T) {
	root := t.TempDir()
	inputs, evaluator, filler := shadowInputs(t, root)
	spent, cancel := context.WithCancel(context.Background())
	cancel()
	records := ComputeStrategyShadows(spent, inputs)
	if len(records) != 3 {
		t.Fatalf("records: %d", len(records))
	}
	for _, record := range records {
		if record.Signal.Status != "not_observed" || record.Signal.Reason != shadowBudgetExhausted || record.Fill.Status != "not_observed" || record.Regime.Status != "observed" {
			t.Fatalf("spent budget did not stop the candidate: %+v", record)
		}
	}
	if len(evaluator.requests) != 0 || len(filler.requests) != 0 {
		t.Fatal("tools were called after the budget was spent")
	}
}
