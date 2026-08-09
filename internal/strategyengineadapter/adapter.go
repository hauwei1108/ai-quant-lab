// Package strategyengineadapter makes the deterministic Go strategy Engine
// satisfy Runtime's existing EvaluationSource seam. Python stays outside this
// adapter and can therefore remain an independent oracle.
package strategyengineadapter

import (
	"context"
	"errors"
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyrepository"
)

var ErrConfiguration = errors.New("strategyengineadapter: configuration invalid")

type requestBuilder interface {
	Build(context.Context, strategyrepository.BuildInput) (strategyrepository.BuildResult, error)
}

type Adapter struct {
	builder requestBuilder
	engine  strategyengine.Engine
}

var _ runtimeintegration.EvaluationSource = (*Adapter)(nil)

func New(builder requestBuilder, engine strategyengine.Engine) (*Adapter, error) {
	if builder == nil || engine == nil {
		return nil, ErrConfiguration
	}
	return &Adapter{builder: builder, engine: engine}, nil
}

func (a *Adapter) Evaluate(ctx context.Context, request runtimeintegration.EvaluationRequest) (runtimeintegration.EvaluationResult, error) {
	built, err := a.builder.Build(ctx, strategyrepository.BuildInput{StrategyID: request.Identity.ID, StrategyVersion: request.Identity.Version, DefinitionPath: request.Identity.DefinitionPath, ConfigPath: request.ConfigPath, Product: request.Product, Session: request.Session, AsOf: request.AsOf})
	if err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("Go strategy request: %w", err)
	}
	if !researchEvaluableStage(built.LifecycleStage) {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: strategy lifecycle stage %q is not research-evaluable", ErrConfiguration, built.LifecycleStage)
	}
	result, err := a.engine.Evaluate(ctx, built.Request)
	if err != nil {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("Go strategy evaluate: %w", err)
	}
	if result.AsOf != request.AsOf {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: evaluation as-of mismatch", ErrConfiguration)
	}
	effective := result.Signal.RawSignal
	if effective != "long" && effective != "short" && effective != "flat" {
		return runtimeintegration.EvaluationResult{}, fmt.Errorf("%w: signal", ErrConfiguration)
	}
	evidence := make([]runtimeintegration.EvidenceReference, 0, len(built.Evidence))
	for _, item := range built.Evidence {
		evidence = append(evidence, runtimeintegration.EvidenceReference{Type: item.Type, Path: item.Path, SHA256: item.SHA256})
	}
	return runtimeintegration.EvaluationResult{Identity: request.Identity, Product: request.Product, Session: request.Session, AsOf: request.AsOf, Window: runtimeintegration.EvaluationWindow{ConfigStartDate: built.ConfigStartDate, ConfigEndDate: built.ConfigEndDate, MarketDataCutoff: request.AsOf, HistoricalConfigUnchanged: true}, Signal: runtimeintegration.EvaluatedSignal{Raw: result.Signal.RawSignal, Effective: effective}, Authority: runtimeintegration.ResearchDryRunAuthority(), Evidence: evidence}, nil
}

// researchEvaluableStage mirrors Strategy command_evaluate's research dry-run
// allowlist. It intentionally says nothing about portfolio, risk, or execution.
func researchEvaluableStage(stage string) bool {
	switch stage {
	case "experimental_paper", "validated_candidate", "paper", "live_eligible", "live":
		return true
	}
	return false
}
