package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

type signalEvidenceEvaluator func(runtimeintegration.PaperEvaluationRequest) runtimeintegration.EvaluationResult

func (f signalEvidenceEvaluator) EvaluatePaper(_ context.Context, r runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	return f(r), nil
}

func TestCashSignalEvidenceFromCaptureThroughReceiverAndSQLite(t *testing.T) {
	config, factory, profiles, clock := candidateCaptureFixture(t)
	ctx := context.Background()
	input, inputSHA, err := captureAgentPaperInput(ctx, config, factory)
	if err != nil {
		t.Fatal(err)
	}
	execution, contextSHA, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, *clock)
	if err != nil {
		t.Fatal(err)
	}
	selected := profiles[0].Strategy
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: input.TradingDate, Phase: input.Phase, Action: "select", StrategyID: selected.ID, StrategyVersion: selected.Version, Rationale: "same strategy, no entry signal", InputSHA256: inputSHA, Regime: &papercontract.MarketRegime{SchemaVersion: 1, RegimeID: agentpaper.ActiveDailyRegimeID, AsOf: input.TradingDate, Product: "TMF", Session: "day", Direction: "Bull", Volatility: "Low", Confidence: agentpaper.ActiveDailyRegimeConfidence, FinalDecider: "Market Agent", Evidence: []papercontract.Evidence{{Type: "market_root", Path: input.MarketRoots[0].Path, SHA256: input.MarketRoots[0].SHA256}}}}
	artifactPath := filepath.Join(config.RepositoryRoot, "workspace", "signals", input.TradingDate, "sig-01234567890123456789.json")
	artifact, _ := json.Marshal(map[string]any{"schema_version": "1", "signal_id": "sig-01234567890123456789", "strategy_id": selected.ID, "strategy_version": selected.Version, "purpose": "paper", "as_of": input.TradingDate, "data_product": "TMF", "raw_signal": "flat", "effective_signal": "flat", "signal_detail": map[string]any{"as_of": input.TradingDate, "raw_signal": "flat", "decision_reason": "foreign_signal_not_confirmed"}, "regime_gate": map[string]any{"passed": true, "reason": "matched"}, "portfolio_eligible": true, "portfolio_decision": false, "risk_approved": false, "execution_authorized": false, "lifecycle_effect": "none"})
	_ = os.MkdirAll(filepath.Dir(artifactPath), 0700)
	_ = os.WriteFile(artifactPath, artifact, 0600)
	digest := sha256.Sum256(artifact)
	evaluator := signalEvidenceEvaluator(func(r runtimeintegration.PaperEvaluationRequest) runtimeintegration.EvaluationResult {
		return runtimeintegration.EvaluationResult{Identity: r.Identity, AsOf: r.AsOf, Product: "TMF", Session: "day", PortfolioEligible: true, Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-01234567890123456789", ArtifactPath: artifactPath, ArtifactSHA256: hex.EncodeToString(digest[:]), Raw: "flat", Effective: "flat"}}
	})
	receiver := paperday.DailySelection{Root: config.RepositoryRoot, Evaluate: evaluator, Now: config.Now}
	decision, evidence, err := receiver.BuildWithEvidence(ctx, execution, contextSHA, input, inputSHA, proposal, nil)
	if err != nil || decision.Action != agentpaper.ActionCash || decision.Strategy != (agentpaper.StrategyBinding{}) || decision.Signal != (agentpaper.SignalBinding{}) || evidence == nil || evidence.Status != "observed" {
		t.Fatalf("cash evidence/authority wrong: %+v %+v %v", decision, evidence, err)
	}
	if evidence.Summary(proposal)["decision_reason"] != "foreign_signal_not_confirmed" {
		t.Fatal("exact cause lost")
	}
	decisionRaw, _ := json.Marshal(decision)
	inputRaw, _ := os.ReadFile(config.Output)
	proposalRaw, _ := json.Marshal(proposal)
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: config.DBPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	accepted := opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: proposalRaw, SignalEvaluation: evidence}
	if _, err = store.AcceptDailyDecision(ctx, execution.ReleaseID(), decision, accepted, *clock); err != nil {
		t.Fatal(err)
	}
	_ = os.Remove(artifactPath)
	read, found, err := store.AcceptedDailyDecision(ctx, input.TradingDate, input.Phase)
	if err != nil || !found || read.SignalEvaluation == nil || read.SignalEvaluation.Summary(proposal)["decision_reason"] != "foreign_signal_not_confirmed" {
		t.Fatalf("durable evidence missing: %v", err)
	}
	// A retry may not replace evidence while retaining the same decision bytes.
	accepted.SignalEvaluation = &agentpaper.SignalEvaluationEvidence{Status: "not_observed", Reason: "artifact_unavailable"}
	if _, err = store.AcceptDailyDecision(ctx, execution.ReleaseID(), decision, accepted, *clock); err == nil {
		t.Fatal("accepted evidence overwritten")
	}
	// Observation failure cannot mutate the already safe cash action.
	again, missing, err := receiver.BuildWithEvidence(ctx, execution, contextSHA, input, inputSHA, proposal, nil)
	if err != nil || again.Action != agentpaper.ActionCash || missing.Status != "not_observed" {
		t.Fatalf("missing diagnostics changed action: %+v %+v %v", again, missing, err)
	}
}
