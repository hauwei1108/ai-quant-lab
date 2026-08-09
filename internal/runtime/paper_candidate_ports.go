package runtime

import (
	"context"
	"errors"
	"sync"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

var (
	ErrCandidatePortsInvalid  = errors.New("paper candidate ports 無效")
	ErrCandidateTargetInvalid = errors.New("paper candidate target 必須等於 runtime desired target")
)

// PaperCandidatePortsRequest 是唯一建立 Candidate write ports 的窄介面。
// runtime 保持 sealed port 的能力邊界；呼叫端無法自行實作或替換 Portfolio、Risk、Execution、Reconciliation。
type PaperCandidatePortsRequest struct {
	Market   MarketSnapshotPort
	Signals  SignalCalculationPort
	Decision paperrisk.Decision
	Ledger   *paperbroker.LocalLedger
	At       time.Time
}

// CandidatePortCalls 是僅供有界測試與 Caller 稽核的呼叫計數。
type CandidatePortCalls struct {
	Portfolio      int
	Risk           int
	Execution      int
	Reconciliation int
}

// PaperCandidateRuntime 是由 runtime 建構的不可替換 Candidate port capability。
// 外部 package 無法實作其未匯出方法，因此不能把任意 Ports 冒充為 Candidate Runtime。
type PaperCandidateRuntime interface {
	Calls() CandidatePortCalls
	paperCandidateRuntime()
	runtimePorts() Ports
}

// NewPaperCandidatePorts 回傳 runtime package 擁有的 Candidate ports。
// Candidate Risk Gate 在 Operational QA 前禁止非零 target，所以經正常 Caller 路徑不會呼叫 Execution。
func NewPaperCandidatePorts(request PaperCandidatePortsRequest) (PaperCandidateRuntime, error) {
	if request.Market == nil || request.Signals == nil || request.Ledger == nil || request.At.IsZero() {
		return nil, ErrCandidatePortsInvalid
	}
	calls := &candidateCallCounter{}
	ports := Ports{
		Market:         request.Market,
		Signals:        request.Signals,
		Portfolio:      candidatePortfolioPort{calls: calls},
		Risk:           candidateRiskPort{decision: request.Decision, calls: calls},
		Execution:      candidateExecutionPort{ledger: request.Ledger, at: request.At, calls: calls},
		Reconciliation: candidateReconciliationPort{ledger: request.Ledger, at: request.At, calls: calls},
	}
	return candidateRuntime{ports: ports, calls: calls}, nil
}

// RunPaperCandidate 只接受由 NewPaperCandidatePorts 建立的 capability，並固定寫入 Candidate 身分至 result 與 evidence。
func RunPaperCandidate(ctx context.Context, input RunInput, candidate PaperCandidateRuntime) (RunResult, error) {
	if candidate == nil {
		return RunResult{}, ErrCandidatePortsInvalid
	}
	input.Ports = candidate.runtimePorts()
	return run(ctx, input, runtimeIdentity{mode: runtimeModePaperCandidate, operationalEffect: OperationalEffectNone})
}

type candidateRuntime struct {
	ports Ports
	calls *candidateCallCounter
}

func (candidateRuntime) paperCandidateRuntime() {}
func (r candidateRuntime) runtimePorts() Ports  { return r.ports }
func (r candidateRuntime) Calls() CandidatePortCalls {
	return r.calls.Calls()
}

type candidateCallCounter struct {
	mu    sync.Mutex
	calls CandidatePortCalls
}

func (c *candidateCallCounter) Calls() CandidatePortCalls {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.calls
}
func (c *candidateCallCounter) recordPortfolio() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Portfolio++
}
func (c *candidateCallCounter) recordRisk() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Risk++
}
func (c *candidateCallCounter) recordExecution() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Execution++
}
func (c *candidateCallCounter) recordReconciliation() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Reconciliation++
}

type candidatePortfolioPort struct{ calls *candidateCallCounter }

func (candidatePortfolioPort) offlineRuntimePort() {}
func (p candidatePortfolioPort) Target(ctx context.Context, request TargetRequest) (int, error) {
	p.calls.recordPortfolio()
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if request.MaxContracts <= 0 || absolute(request.DesiredTarget) > request.MaxContracts || request.DesiredTarget != targetFor(request.AggregateWeight, request.MaxContracts) {
		return 0, ErrCandidateTargetInvalid
	}
	return request.DesiredTarget, nil
}

type candidateRiskPort struct {
	decision paperrisk.Decision
	calls    *candidateCallCounter
}

func (candidateRiskPort) offlineRuntimePort() {}
func (p candidateRiskPort) Decide(ctx context.Context, request RiskRequest) (RiskDecision, error) {
	p.calls.recordRisk()
	if err := ctx.Err(); err != nil {
		return RiskDecision{}, err
	}
	if !p.decision.Allowed() {
		return candidateRiskDecision(p.decision.ReasonCode(), p.decision), nil
	}
	// 已批准的 immutable Decision 也不能越過 Operational QA 前的 Candidate Gate。
	if request.Target != 0 {
		return candidateRiskDecision("operational_qa_required", p.decision), nil
	}
	return candidateRiskDecision("operational_qa_required", p.decision), nil
}

func candidateRiskDecision(reason string, decision paperrisk.Decision) RiskDecision {
	identity := decision.Evidence()
	result := RiskDecision{Allowed: false, ReasonCode: reason}
	if identity.Present() {
		result.Evidence = []SourceEvidence{{Type: identity.Kind(), Path: identity.Path(), SHA256: identity.SHA256()}}
	}
	return result
}

type candidateExecutionPort struct {
	ledger *paperbroker.LocalLedger
	at     time.Time
	calls  *candidateCallCounter
}

func (candidateExecutionPort) offlineRuntimePort() {}
func (p candidateExecutionPort) Submit(ctx context.Context, request ExecutionRequest) (ExecutionReceipt, error) {
	p.calls.recordExecution()
	if err := ctx.Err(); err != nil {
		return ExecutionReceipt{}, err
	}
	receipt, err := p.ledger.Submit(ctx, paperbroker.SubmitRequest{CommandID: "candidate-submit-" + request.CycleID, CycleID: request.CycleID, Target: request.Target, At: p.at})
	if err != nil {
		return ExecutionReceipt{}, err
	}
	settled, err := p.ledger.Settle(ctx, paperbroker.SettleRequest{OrderID: receipt.OrderID(), At: p.at})
	if err != nil {
		return ExecutionReceipt{}, err
	}
	return ExecutionReceipt{OrderID: settled.OrderID(), Target: settled.Target(), FilledContracts: settled.Target(), ReasonCode: "local_paper_settled"}, nil
}

type candidateReconciliationPort struct {
	ledger *paperbroker.LocalLedger
	at     time.Time
	calls  *candidateCallCounter
}

func (candidateReconciliationPort) offlineRuntimePort() {}
func (p candidateReconciliationPort) Reconcile(ctx context.Context, request ReconciliationRequest) (ReconciliationResult, error) {
	p.calls.recordReconciliation()
	if err := ctx.Err(); err != nil {
		return ReconciliationResult{}, err
	}
	reconciled, err := p.ledger.Reconcile(ctx, paperbroker.ReconcileRequest{CycleID: request.CycleID, ExpectedPosition: request.ExpectedPosition, At: p.at})
	if err != nil {
		return ReconciliationResult{}, err
	}
	return ReconciliationResult{ActualPosition: reconciled.ActualPosition(), Reconciled: true, ReasonCode: "local_paper_reconciled"}, nil
}
