package runtimeintegration_test

import (
	"context"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
)

func TestEvaluationSourceContractFixesResearchDryRunBoundary(t *testing.T) {
	t.Parallel()
	request := runtimeintegration.EvaluationRequest{
		Identity: runtimeintegration.StrategyIdentity{ID: "alpha", Version: "1", DefinitionPath: "strategies/library/alpha/1.yaml"},
		Product:  "TMF", Session: "day", AsOf: "2026-08-09", ConfigPath: "workspace/configs/alpha.yaml",
	}
	authority := runtimeintegration.ResearchDryRunAuthority()
	if authority.Purpose != "research" || !authority.DryRun || authority.PortfolioDecision || authority.RiskApproved || authority.ExecutionAuthorized {
		t.Fatalf("authority = %#v", authority)
	}
	want := runtimeintegration.EvaluationResult{
		Identity: request.Identity, Product: request.Product, Session: request.Session, AsOf: request.AsOf,
		Window: runtimeintegration.EvaluationWindow{ConfigStartDate: "2026-01-01", ConfigEndDate: "2026-08-09", MarketDataCutoff: "2026-08-09", HistoricalConfigUnchanged: true},
		Signal: runtimeintegration.EvaluatedSignal{Raw: "long", Effective: "flat"}, Authority: authority,
		Evidence: []runtimeintegration.EvidenceReference{{Type: "strategy_evaluate", Path: "workspace/research/evaluate.json", SHA256: "abc"}},
	}
	var source runtimeintegration.EvaluationSource = stubEvaluationSource{result: want}
	got, err := source.Evaluate(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if got.Identity != request.Identity || got.Signal.Raw != "long" || got.Signal.Effective != "flat" || len(got.Evidence) != 1 {
		t.Fatalf("result = %#v", got)
	}
}

type stubEvaluationSource struct {
	result runtimeintegration.EvaluationResult
}

func (stub stubEvaluationSource) Evaluate(context.Context, runtimeintegration.EvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	return stub.result, nil
}
