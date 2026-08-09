package runtime

import (
	"context"
	"errors"
	"sync"

	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
)

type ReplayStep string

const (
	ReplayMarket    ReplayStep = "market"
	ReplaySignals   ReplayStep = "signals"
	ReplayPortfolio ReplayStep = "portfolio"
	ReplayRisk      ReplayStep = "risk"
	ReplaySubmit    ReplayStep = "submit"
	ReplayReconcile ReplayStep = "reconcile"
)

type ReplayConfig struct {
	Market         MarketFrame
	Signals        []StrategySignal
	Risk           RiskDecision
	Receipt        ExecutionReceipt
	Reconciliation ReconciliationResult
	TargetOverride *int
	Failures       map[ReplayStep]error
}
type ReplayCallCounts struct{ Market, Signals, Portfolio, Risk, Submit, Reconcile int }

// ReplayAdapter 是 Phase 1a 唯一可取得的 sealed offline port adapter。
type ReplayAdapter struct {
	config ReplayConfig
	mu     sync.Mutex
	calls  ReplayCallCounts
	order  []ReplayStep
}

func NewReplayAdapter(config ReplayConfig) *ReplayAdapter {
	config.Signals = append([]StrategySignal(nil), config.Signals...)
	copied := make(map[ReplayStep]error, len(config.Failures))
	for step, err := range config.Failures {
		copied[step] = err
	}
	config.Failures = copied
	return &ReplayAdapter{config: config}
}
func (r *ReplayAdapter) offlineRuntimePort() {}
func (r *ReplayAdapter) Ports() Ports {
	return Ports{Market: r, Signals: r, Portfolio: r, Risk: r, Execution: r, Reconciliation: r}
}
func (r *ReplayAdapter) Snapshot(ctx context.Context, _ policylease.Lease) (MarketFrame, error) {
	r.record(ReplayMarket)
	if err := r.stepError(ctx, ReplayMarket); err != nil {
		return MarketFrame{}, err
	}
	return r.config.Market, nil
}
func (r *ReplayAdapter) Calculate(ctx context.Context, _ MarketFrame, _ []policylease.StrategyAllocation) ([]StrategySignal, error) {
	r.record(ReplaySignals)
	if err := r.stepError(ctx, ReplaySignals); err != nil {
		return nil, err
	}
	return append([]StrategySignal(nil), r.config.Signals...), nil
}
func (r *ReplayAdapter) Target(ctx context.Context, request TargetRequest) (int, error) {
	r.record(ReplayPortfolio)
	if err := r.stepError(ctx, ReplayPortfolio); err != nil {
		return 0, err
	}
	if r.config.TargetOverride != nil {
		return *r.config.TargetOverride, nil
	}
	return request.DesiredTarget, nil
}
func (r *ReplayAdapter) Decide(ctx context.Context, _ RiskRequest) (RiskDecision, error) {
	r.record(ReplayRisk)
	if err := r.stepError(ctx, ReplayRisk); err != nil {
		return RiskDecision{}, err
	}
	return r.config.Risk, nil
}
func (r *ReplayAdapter) Submit(ctx context.Context, _ ExecutionRequest) (ExecutionReceipt, error) {
	r.record(ReplaySubmit)
	if err := r.stepError(ctx, ReplaySubmit); err != nil {
		return ExecutionReceipt{}, err
	}
	return r.config.Receipt, nil
}
func (r *ReplayAdapter) Reconcile(ctx context.Context, request ReconciliationRequest) (ReconciliationResult, error) {
	r.record(ReplayReconcile)
	if err := r.stepError(ctx, ReplayReconcile); err != nil {
		return ReconciliationResult{}, err
	}
	if request.Receipt != nil && request.Receipt.OrderID == "" {
		return ReconciliationResult{}, errors.New("offline receipt 缺少 order id")
	}
	return r.config.Reconciliation, nil
}
func (r *ReplayAdapter) CallCounts() ReplayCallCounts {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.calls
}

// CallOrder 回傳防禦性複本，不揭露 adapter 的內部 slice。
func (r *ReplayAdapter) CallOrder() []ReplayStep {
	r.mu.Lock()
	defer r.mu.Unlock()
	return append([]ReplayStep(nil), r.order...)
}
func (r *ReplayAdapter) record(step ReplayStep) {
	r.mu.Lock()
	defer r.mu.Unlock()
	r.order = append(r.order, step)
	switch step {
	case ReplayMarket:
		r.calls.Market++
	case ReplaySignals:
		r.calls.Signals++
	case ReplayPortfolio:
		r.calls.Portfolio++
	case ReplayRisk:
		r.calls.Risk++
	case ReplaySubmit:
		r.calls.Submit++
	case ReplayReconcile:
		r.calls.Reconcile++
	}
}
func (r *ReplayAdapter) stepError(ctx context.Context, step ReplayStep) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if err := r.config.Failures[step]; err != nil {
		return err
	}
	return nil
}
