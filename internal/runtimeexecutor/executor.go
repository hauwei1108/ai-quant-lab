// Package runtimeexecutor 將一次 Scheduler 執行轉接至共用的唯讀整合 Runtime Caller。
package runtimeexecutor

import (
	"context"
	"errors"
	"fmt"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

var ErrServiceRequestResolverRequired = errors.New("service trigger requires a runtime request resolver")

type Runner interface {
	Run(context.Context, integratedruntime.Request) (runtime.RunResult, error)
}

type Executor struct {
	runner Runner
	root   string
}

func New(runner Runner, repositoryRoot string) (*Executor, error) {
	if runner == nil || strings.TrimSpace(repositoryRoot) == "" {
		return nil, fmt.Errorf("runtime executor requires runner and repository root")
	}
	return &Executor{runner: runner, root: repositoryRoot}, nil
}

func (e *Executor) Execute(ctx context.Context, execution scheduler.Execution) (scheduler.TerminalResult, error) {
	result, err := e.runner.Run(ctx, integratedruntime.Request{RepositoryRoot: e.root, InputPath: execution.Job.InputPath, EvidencePath: execution.Job.EvidencePath})
	terminal := scheduler.TerminalResult{TransactionState: "transaction_safe", GovernanceState: "development"}
	if result.Evidence.Path != "" && result.Evidence.SHA256 != "" {
		terminal.ArtifactPath, terminal.ArtifactSHA256 = result.Evidence.Path, result.Evidence.SHA256
	}
	if err != nil {
		terminal.Outcome = "failed"
		return terminal, err
	}
	if result.Outcome == "failed" {
		terminal.Outcome = "failed"
		return terminal, fmt.Errorf("integrated runtime reported failed outcome")
	}
	switch result.Outcome {
	case "reconciled":
		terminal.Outcome = "signal"
	case "no_trade":
		terminal.Outcome = "no_trade"
	case "risk_rejected":
		terminal.Outcome = "risk_rejected"
	default:
		terminal.Outcome = "failed"
		return terminal, fmt.Errorf("unexpected integrated runtime outcome: %s", result.Outcome)
	}
	return terminal, nil
}

// ProductionRunner 將真實 Wiring 隱藏在 Runner seam 後方；測試則使用記憶體 Adapter。
type ProductionRunner struct{}

func (ProductionRunner) Run(ctx context.Context, request integratedruntime.Request) (runtime.RunResult, error) {
	return integratedruntime.Run(ctx, request)
}

// ServiceRequestResolver 將已凍結的 Service occurrence 對應到既有 Go Runtime 的
// public Request。它是外部資料／manifest 邊界；沒有 resolver 時不可猜測路徑或改以
// Python、Shell 執行。
type ServiceRequestResolver interface {
	Resolve(serviceplan.Job, serviceplan.Occurrence) (integratedruntime.Request, error)
}

// ProductionServiceTriggerExecutor 是 Windows Service scheduler 唯一可用的 Go
// Runtime trigger。它只呼叫 integratedruntime.Run 所代表的 public API。
type ProductionServiceTriggerExecutor struct {
	runner   Runner
	resolver ServiceRequestResolver
}

func NewProductionServiceTriggerExecutor(runner Runner, resolver ServiceRequestResolver) (*ProductionServiceTriggerExecutor, error) {
	if runner == nil {
		return nil, errors.New("service trigger requires a Go runtime runner")
	}
	if resolver == nil {
		return nil, ErrServiceRequestResolverRequired
	}
	return &ProductionServiceTriggerExecutor{runner: runner, resolver: resolver}, nil
}

func (e *ProductionServiceTriggerExecutor) Execute(ctx context.Context, job serviceplan.Job, occurrence serviceplan.Occurrence) error {
	if e == nil || e.runner == nil || e.resolver == nil {
		return ErrServiceRequestResolverRequired
	}
	request, err := e.resolver.Resolve(job, occurrence)
	if err != nil {
		return fmt.Errorf("resolve service occurrence %s: %w", occurrence.ID, err)
	}
	result, err := e.runner.Run(ctx, request)
	if err != nil {
		return err
	}
	switch result.Outcome {
	case "reconciled", "no_trade", "risk_rejected":
		return nil
	default:
		return fmt.Errorf("service Go runtime reported unexpected outcome: %s", result.Outcome)
	}
}
