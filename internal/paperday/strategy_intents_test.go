package paperday

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

type intentEvaluator struct {
	results  map[string]runtimeintegration.EvaluationResult
	failures map[string]bool
	requests []runtimeintegration.PaperEvaluationRequest
}

func (e *intentEvaluator) EvaluatePaper(_ context.Context, request runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	e.requests = append(e.requests, request)
	if e.failures[request.Identity.ID] {
		return runtimeintegration.EvaluationResult{}, errors.New("tool failed")
	}
	result := e.results[request.Identity.ID]
	result.Identity, result.AsOf = request.Identity, request.AsOf
	return result, nil
}

const intentTestSHA = "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"

func intentSnapshot(ids ...string) agentpaper.InputSnapshot {
	snapshot := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: "2026-10-30", Phase: agentpaper.PhasePremarket, MarketRoots: []agentpaper.MarketEvidenceRoot{{Path: agentpaper.ActiveDailyRegimeMarketRoot, SHA256: intentTestSHA}}, Selection: agentpaper.DailySelectionSource{Mode: "ai"}, NewRiskPermitted: true}
	for _, id := range ids {
		snapshot.Candidates = append(snapshot.Candidates, agentpaper.DailyCandidate{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: id, Version: "1.0.0"}, SignalConfig: agentpaper.EvidenceReference{Path: "workspace/configs/" + id + ".yaml"}, MaximumPlannedLossTWD: 4000, RoundTripCostsTWD: 200}, Eligible: true})
	}
	return snapshot
}

func observedRegime() RegimeShadowObservation {
	return RegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: "2026-10-30", SourceProduct: "TX", SpecID: agentpaper.ActiveDailyRegimeID, SpecVersion: RegimeSpecVersion, SpecSHA256: regimeShadowSpecSHA256, Direction: "Sideway", Volatility: "Normal", EvidenceSHA256: intentTestSHA, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
}

func signalResult(side string, stop float64) runtimeintegration.EvaluationResult {
	return runtimeintegration.EvaluationResult{PortfolioEligible: true, Product: "TMF", Session: "day", Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-" + side, ArtifactSHA256: intentTestSHA, Raw: side, Effective: side, ProtectiveStopDistancePoints: stop, Execution: &runtimeintegration.SignalExecutionBinding{ExecutionDate: "2026-10-30", Contract: "202511"}}}
}

func TestEveryStrategyJudgesTheDayAndTheNetSideSelectsTheRepresentative(t *testing.T) {
	root := t.TempDir()
	snapshot := intentSnapshot("alpha", "beta", "gamma", "delta", "epsilon")
	snapshot.Candidates[3].Eligible, snapshot.Candidates[3].Reason = false, "paper_observation_missing"
	evaluator := &intentEvaluator{results: map[string]runtimeintegration.EvaluationResult{
		"alpha":   signalResult("short", 500),
		"beta":    signalResult("long", 300),
		"gamma":   signalResult("long", 420),
		"epsilon": {PortfolioEligible: true, Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-flat", ArtifactSHA256: intentTestSHA, Raw: "long", Effective: "flat"}},
	}}
	intents, err := ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: observedRegime(), Evaluate: evaluator})
	if err != nil {
		t.Fatal(err)
	}
	if len(intents) != 5 || len(evaluator.requests) != 4 {
		t.Fatalf("intents=%d evaluations=%d", len(intents), len(evaluator.requests))
	}
	for _, request := range evaluator.requests {
		if !strings.HasPrefix(request.MarketRegimePath, "workspace/automation/agent-paper-inbox/2026-10-30/calculations/regime-") || request.Product != "TMF" || request.Session != "day" {
			t.Fatalf("regime artifact binding: %+v", request)
		}
	}
	if _, err := os.Stat(filepath.Join(root, filepath.FromSlash(evaluator.requests[0].MarketRegimePath))); err != nil {
		t.Fatal("regime artifact was not written for the strategies")
	}
	want := map[string]agentpaper.StrategyIntent{
		"alpha":   {Side: "short", Contracts: 1, ProtectiveStopDistancePoints: 380},
		"beta":    {Side: "long", Contracts: 1, ProtectiveStopDistancePoints: 300},
		"gamma":   {Side: "long", Contracts: 1, ProtectiveStopDistancePoints: 380},
		"delta":   {Side: "flat", Reason: "paper_observation_missing"},
		"epsilon": {Side: "flat", Reason: "signal_not_triggered"},
	}
	for _, intent := range intents {
		expected := want[intent.Strategy.ID]
		if intent.Side != expected.Side || intent.Contracts != expected.Contracts || intent.Reason != expected.Reason || intent.ProtectiveStopDistancePoints != expected.ProtectiveStopDistancePoints {
			t.Fatalf("%s intent: %+v", intent.Strategy.ID, intent)
		}
	}
	regime, _ := RegimeArtifact(snapshot, observedRegime())
	proposal := IntentProposal(snapshot, intentTestSHA, regime, intents)
	if proposal.Action != "select" || proposal.StrategyID != "beta" || proposal.NetTarget != 1 || proposal.Regime == nil || proposal.Regime.FinalDecider != RuntimeRegimeDecider || len(proposal.Intents) != 5 {
		t.Fatalf("representative proposal: %+v", proposal)
	}
	if err := proposal.Validate(snapshot, intentTestSHA); err != nil {
		t.Fatalf("runtime proposal rejected by the shared validator: %v", err)
	}
	// Offsetting strategies still each hold their own lot: the account nets to
	// zero, the first non-flat strategy represents the day, and every intent
	// stays on record.
	evaluator.results["gamma"] = runtimeintegration.EvaluationResult{PortfolioEligible: false, Authority: runtimeintegration.PaperReadOnlyAuthority(), Signal: runtimeintegration.EvaluatedSignal{ID: "sig-gated", ArtifactSHA256: intentTestSHA, Raw: "long", Effective: "long"}}
	intents, _ = ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: observedRegime(), Evaluate: evaluator})
	proposal = IntentProposal(snapshot, intentTestSHA, regime, intents)
	if proposal.Action != "select" || proposal.StrategyID != "alpha" || proposal.NetTarget != 0 || proposal.Regime == nil || len(proposal.Intents) != 5 || proposal.Intents[2].Reason != "portfolio_ineligible" {
		t.Fatalf("offset proposal: %+v", proposal)
	}
	if err := proposal.Validate(snapshot, intentTestSHA); err != nil {
		t.Fatalf("offset proposal rejected: %v", err)
	}
	// A net short selects the first short strategy in roster order.
	evaluator.results["beta"] = signalResult("short", 300)
	intents, _ = ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: observedRegime(), Evaluate: evaluator})
	proposal = IntentProposal(snapshot, intentTestSHA, regime, intents)
	if proposal.Action != "select" || proposal.StrategyID != "alpha" || proposal.NetTarget != -2 || proposal.Validate(snapshot, intentTestSHA) != nil {
		t.Fatalf("net short proposal: %+v", proposal)
	}
}

func TestIntentTamperingIsRejectedByTheSharedValidator(t *testing.T) {
	snapshot := intentSnapshot("alpha", "beta")
	snapshot.Candidates[1].Eligible, snapshot.Candidates[1].Reason = false, "paper_observation_missing"
	regime, _ := RegimeArtifact(snapshot, observedRegime())
	base := func() agentpaper.DailyProposal {
		return IntentProposal(snapshot, intentTestSHA, regime, []agentpaper.StrategyIntent{{Strategy: snapshot.Candidates[0].Strategy, Side: "long", Contracts: 1, SignalID: "sig", ArtifactSHA256: intentTestSHA, ProtectiveStopDistancePoints: 300}, {Strategy: snapshot.Candidates[1].Strategy, Side: "flat", Reason: "paper_observation_missing"}})
	}
	if err := base().Validate(snapshot, intentTestSHA); err != nil {
		t.Fatal(err)
	}
	flat := IntentProposal(snapshot, intentTestSHA, regime, []agentpaper.StrategyIntent{{Strategy: snapshot.Candidates[0].Strategy, Side: "flat", Reason: "signal_not_triggered"}, {Strategy: snapshot.Candidates[1].Strategy, Side: "flat", Reason: "paper_observation_missing"}})
	if flat.Action != "cash" || flat.StrategyID != "" || flat.Regime == nil || flat.Regime != regime {
		t.Fatalf("an all-flat day must stay cash and keep the regime for the Host's entry rules: %+v", flat)
	}
	if err := flat.Validate(snapshot, intentTestSHA); err != nil {
		t.Fatal(err)
	}
	for name, mutate := range map[string]func(*agentpaper.DailyProposal){
		"ineligible strategy carries a contract": func(p *agentpaper.DailyProposal) { p.Intents[1].Side, p.Intents[1].Contracts = "short", 1 },
		"net target lies":                        func(p *agentpaper.DailyProposal) { p.NetTarget = 2 },
		"two contracts for one strategy":         func(p *agentpaper.DailyProposal) { p.Intents[0].Contracts = 2 },
		"representative is not on the net side":  func(p *agentpaper.DailyProposal) { p.StrategyID = "beta" },
		"unknown strategy":                       func(p *agentpaper.DailyProposal) { p.Intents[1].Strategy.ID = "omega" },
		"cash despite net exposure": func(p *agentpaper.DailyProposal) {
			p.Action, p.StrategyID, p.StrategyVersion, p.Regime = "cash", "", "", nil
		},
		"missing stop":   func(p *agentpaper.DailyProposal) { p.Intents[0].ProtectiveStopDistancePoints = 0 },
		"dropped intent": func(p *agentpaper.DailyProposal) { p.Intents = p.Intents[:1] },
		"reordered intents": func(p *agentpaper.DailyProposal) {
			p.Intents[0], p.Intents[1] = p.Intents[1], p.Intents[0]
		},
		"duplicated intent": func(p *agentpaper.DailyProposal) { p.Intents = append(p.Intents, p.Intents[1]) },
	} {
		proposal := base()
		mutate(&proposal)
		if err := proposal.Validate(snapshot, intentTestSHA); err == nil {
			t.Fatalf("%s was accepted", name)
		}
	}
}

func TestUnobservedRegimeOrFailedToolFailsTheDayClosed(t *testing.T) {
	root := t.TempDir()
	snapshot := intentSnapshot("alpha", "beta")
	if _, err := ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: RegimeShadowObservation{Status: "not_observed", Reason: "shadow_summary_unavailable"}, Evaluate: &intentEvaluator{}}); err == nil {
		t.Fatal("strategies were evaluated without an observed regime")
	}
	// One failed evaluation keeps only that strategy flat: every strategy
	// trades and stops its own lot, so the others keep their intents.
	evaluator := &intentEvaluator{results: map[string]runtimeintegration.EvaluationResult{"beta": signalResult("long", 300)}, failures: map[string]bool{"alpha": true}}
	intents, err := ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: observedRegime(), Evaluate: evaluator})
	if err != nil || len(intents) != 2 || intents[0].Side != "flat" || intents[0].Reason != "evaluation_unavailable" || intents[0].Contracts != 0 || intents[1].Side != "long" {
		t.Fatalf("tool failure handling: %+v %v", intents, err)
	}
	evaluator.failures = nil
	// A cash day evaluates no strategy and keeps every one flat.
	snapshot.Selection = agentpaper.DailySelectionSource{Mode: "manual", StrategyID: "cash"}
	evaluator.requests = nil
	intents, _ = ComputeStrategyIntents(context.Background(), StrategyIntentInputs{Root: root, Snapshot: snapshot, Regime: observedRegime(), Evaluate: evaluator})
	if len(evaluator.requests) != 0 || len(intents) != 2 || intents[0].Reason != "manual_cash" || intents[1].Reason != "manual_cash" || intents[0].Side != "flat" || intents[1].Side != "flat" {
		t.Fatalf("cash day scope: %+v", intents)
	}
}
