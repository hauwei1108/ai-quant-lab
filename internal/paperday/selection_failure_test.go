package paperday

import (
	"context"
	"errors"
	"fmt"
	"os"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

type stubPaperEvaluation struct {
	result runtimeintegration.EvaluationResult
	err    error
}

func (s stubPaperEvaluation) EvaluatePaper(context.Context, runtimeintegration.PaperEvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	return s.result, s.err
}

var testSelectionCauses = []SelectionCause{{Err: agentpaper.ErrInvalidDecision, Cause: "invalid_decision"}, {Err: os.ErrNotExist, Cause: "not_found"}}

func TestSelectionFailureDetailsCarryOnlyStageTokens(t *testing.T) {
	err := WrapSelectionFailure("load_input", fmt.Errorf("open /srv/aiql/secret path: %w", os.ErrNotExist))
	details := SelectionFailureDetails(err, testSelectionCauses)
	if details["rejection_stage"] != "load_input" || details["rejection_cause"] != "not_found" || len(details) != 2 {
		t.Fatalf("details: %v", details)
	}
	// The innermost stage wins over an outer wrapper.
	inner := selectionFailure("leg_execution_binding_missing", "tmf-three-down-days-long", agentpaper.ErrInvalidDecision)
	details = SelectionFailureDetails(WrapSelectionFailure("build_selection", inner), testSelectionCauses)
	if details["rejection_stage"] != "leg_execution_binding_missing" || details["rejection_strategy_id"] != "tmf-three-down-days-long" || details["rejection_cause"] != "invalid_decision" {
		t.Fatalf("leg details: %v", details)
	}
	if !errors.Is(inner, agentpaper.ErrInvalidDecision) {
		t.Fatal("wrapping lost the sentinel")
	}
	// Free text never becomes a stage, and untagged errors add nothing.
	if SelectionFailureDetails(WrapSelectionFailure("Bad Stage /tmp", errors.New("x")), testSelectionCauses) != nil || SelectionFailureDetails(errors.New("plain"), testSelectionCauses) != nil {
		t.Fatal("untrusted stage reached the details")
	}
}

func TestRecalculateLegNamesTheRejectingCheck(t *testing.T) {
	strategy := agentpaper.StrategyBinding{ID: "tmf-three-down-days-long", Version: "0.1.0"}
	snapshot := agentpaper.InputSnapshot{TradingDate: "2026-11-09", Candidates: []agentpaper.DailyCandidate{{DailyStrategy: agentpaper.DailyStrategy{Strategy: strategy}, Eligible: true}}}
	signal := runtimeintegration.EvaluatedSignal{ID: "sig", ArtifactSHA256: "abc", Raw: "long", Effective: "long", ProtectiveStopDistancePoints: 380}
	result := runtimeintegration.EvaluationResult{PortfolioEligible: true, Identity: runtimeintegration.StrategyIdentity{ID: strategy.ID, Version: strategy.Version}, AsOf: snapshot.TradingDate, Signal: signal, Authority: runtimeintegration.PaperReadOnlyAuthority()}
	intent := agentpaper.StrategyIntent{Strategy: strategy, Side: "long", SignalID: "sig", ArtifactSHA256: "abc"}
	proposal := agentpaper.DailyProposal{Intents: []agentpaper.StrategyIntent{intent}}
	cases := []struct {
		name   string
		mutate func(*runtimeintegration.EvaluationResult, *agentpaper.StrategyIntent)
		stage  string
	}{
		{"binding", func(*runtimeintegration.EvaluationResult, *agentpaper.StrategyIntent) {}, "leg_execution_binding_missing"},
		{"side", func(_ *runtimeintegration.EvaluationResult, i *agentpaper.StrategyIntent) { i.Side = "short" }, "leg_intent_side_mismatch"},
		{"artifact", func(_ *runtimeintegration.EvaluationResult, i *agentpaper.StrategyIntent) { i.ArtifactSHA256 = "other" }, "leg_intent_artifact_mismatch"},
		{"identity", func(r *runtimeintegration.EvaluationResult, _ *agentpaper.StrategyIntent) { r.AsOf = "2026-11-06" }, "leg_result_identity_invalid"},
		{"candidate", func(_ *runtimeintegration.EvaluationResult, i *agentpaper.StrategyIntent) {
			i.Strategy.Version = "9.9.9"
		}, "leg_candidate_unavailable"},
	}
	for _, tc := range cases {
		r, i := result, intent
		tc.mutate(&r, &i)
		p := proposal
		p.Intents = []agentpaper.StrategyIntent{i}
		s := DailySelection{Evaluate: stubPaperEvaluation{result: r}}
		_, ok, err := s.recalculateLeg(context.Background(), snapshot, p, i, "regime.json")
		details := SelectionFailureDetails(err, testSelectionCauses)
		if ok || details["rejection_stage"] != tc.stage || details["rejection_cause"] != "invalid_decision" {
			t.Fatalf("%s: ok=%v details=%v err=%v", tc.name, ok, details, err)
		}
	}
	// An unavailable recalculation with recorded intents stays flat, not rejected.
	s := DailySelection{Evaluate: stubPaperEvaluation{err: errors.New("tool failed")}}
	if _, ok, err := s.recalculateLeg(context.Background(), snapshot, proposal, intent, "regime.json"); ok || err != nil {
		t.Fatalf("unavailable leg: ok=%v err=%v", ok, err)
	}
}

func TestBuildNamesTheSelectorCheck(t *testing.T) {
	var s *DailySelection
	_, err := s.Build(context.Background(), agentpaper.ExecutionContext{}, "", agentpaper.InputSnapshot{}, "", agentpaper.DailyProposal{})
	if SelectionFailureDetails(err, testSelectionCauses)["rejection_stage"] != "selector_invalid" {
		t.Fatalf("nil selector: %v", err)
	}
}
