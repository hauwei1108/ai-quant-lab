package strategyengineadapter

import (
	"context"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
)

func TestAdapterSatisfiesEvaluationSourceWithResearchDryRunResult(t *testing.T) {
	value := 0.01
	builder := fakeBuilder{result: strategyrepository.BuildResult{
		Request: strategyengine.Request{EngineID: strategyengine.PriorDayCarryIntradayEngineID, AsOf: "2026-07-30", Inputs: strategyengine.StrategyInputs{
			TermStructure: strategyengine.TermStructureEvidence{Observations: []strategyengine.Observation{{Date: "2026-07-29", Complete: true, MonthlySlope: &value, VolumeRatio: &value, RegimeDirection: "Sideway", RegimeVolatility: "Normal"}, {Date: "2026-07-30", Complete: true, MonthlySlope: &value, VolumeRatio: &value, RegimeDirection: "Sideway", RegimeVolatility: "Normal"}}},
			Regime:        strategyengine.RegimeEvidence{Eligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}}},
			Details:       strategyengine.StrategyDetails{PriorDayCarry: &strategyengine.PriorDayCarryParameters{ReferenceObservations: 2, MinimumReferenceObservations: 2, LowerEntryPercentile: 0.1, UpperEntryPercentile: 0.9, MinimumNextToNearVolumeRatio: 0.001, MaximumNextToNearVolumeRatio: 1, MinimumTradingDaysToLastTradingDay: 1}},
		}}, ConfigStartDate: "2024-07-29", ConfigEndDate: "2026-07-30", LifecycleStage: "experimental_paper", Evidence: []strategyrepository.Evidence{{Type: "strategy_state", Path: "strategies/state/tmf-prior-day-carry-intraday/0.1.0.json", SHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}},
	}}
	adapter, err := New(builder, strategyengine.New())
	if err != nil {
		t.Fatal(err)
	}
	var source runtimeintegration.EvaluationSource = adapter
	got, err := source.Evaluate(context.Background(), runtimeintegration.EvaluationRequest{Identity: runtimeintegration.StrategyIdentity{ID: "tmf-prior-day-carry-intraday", Version: "0.1.0", DefinitionPath: "strategies/library/tmf-prior-day-carry-intraday/0.1.0.yaml"}, Product: "TMF", Session: "day", AsOf: "2026-07-30", ConfigPath: "workspace/research/config.yaml"})
	if err != nil {
		t.Fatal(err)
	}
	if got.Authority != runtimeintegration.ResearchDryRunAuthority() || got.Signal.Raw != "flat" || got.Signal.Effective != "flat" || got.Window.MarketDataCutoff != "2026-07-30" || len(got.Evidence) != 1 || got.Evidence[0].Type != "strategy_state" {
		t.Fatalf("unexpected evaluation result: %#v", got)
	}
}

func TestAdapterRejectsIneligibleLifecycleStagesBeforeEngineEvaluation(t *testing.T) {
	for _, stage := range []string{"idea", "backtested"} {
		t.Run(stage, func(t *testing.T) {
			adapter, err := New(fakeBuilder{result: eligibleBuildResult(stage)}, strategyengine.New())
			if err != nil {
				t.Fatal(err)
			}
			if _, err := adapter.Evaluate(context.Background(), evaluationRequest()); err == nil {
				t.Fatalf("stage %s was allowed", stage)
			}
		})
	}
}

func TestAdapterAcceptsPythonResearchEvaluateLifecycleStages(t *testing.T) {
	for _, stage := range []string{"experimental_paper", "validated_candidate", "paper", "live_eligible", "live"} {
		t.Run(stage, func(t *testing.T) {
			adapter, err := New(fakeBuilder{result: eligibleBuildResult(stage)}, strategyengine.New())
			if err != nil {
				t.Fatal(err)
			}
			if _, err := adapter.Evaluate(context.Background(), evaluationRequest()); err != nil {
				t.Fatalf("stage %s rejected: %v", stage, err)
			}
		})
	}
}

func eligibleBuildResult(stage string) strategyrepository.BuildResult {
	value := 0.01
	return strategyrepository.BuildResult{Request: strategyengine.Request{EngineID: strategyengine.PriorDayCarryIntradayEngineID, AsOf: "2026-07-30", Inputs: strategyengine.StrategyInputs{TermStructure: strategyengine.TermStructureEvidence{Observations: []strategyengine.Observation{{Date: "2026-07-30", Complete: true, MonthlySlope: &value, VolumeRatio: &value, RegimeDirection: "Sideway", RegimeVolatility: "Normal"}}}, Regime: strategyengine.RegimeEvidence{Eligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}}}, Details: strategyengine.StrategyDetails{PriorDayCarry: &strategyengine.PriorDayCarryParameters{ReferenceObservations: 2, MinimumReferenceObservations: 2, LowerEntryPercentile: 0.1, UpperEntryPercentile: 0.9, MinimumNextToNearVolumeRatio: 0.001, MaximumNextToNearVolumeRatio: 1, MinimumTradingDaysToLastTradingDay: 1}}}}, ConfigStartDate: "2024-07-29", ConfigEndDate: "2026-07-30", LifecycleStage: stage, Evidence: []strategyrepository.Evidence{{Type: "strategy_state", Path: "strategies/state/example/0.1.0.json", SHA256: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}}}
}

func evaluationRequest() runtimeintegration.EvaluationRequest {
	return runtimeintegration.EvaluationRequest{Identity: runtimeintegration.StrategyIdentity{ID: "tmf-prior-day-carry-intraday", Version: "0.1.0", DefinitionPath: "strategies/library/tmf-prior-day-carry-intraday/0.1.0.yaml"}, Product: "TMF", Session: "day", AsOf: "2026-07-30", ConfigPath: "workspace/research/config.yaml"}
}

type fakeBuilder struct {
	result strategyrepository.BuildResult
	err    error
}

func (f fakeBuilder) Build(context.Context, strategyrepository.BuildInput) (strategyrepository.BuildResult, error) {
	return f.result, f.err
}
