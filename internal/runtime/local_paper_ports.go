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
	ErrLocalPaperPortsInvalid  = errors.New("local paper ports 無效")
	ErrLocalPaperTargetInvalid = errors.New("local paper target 必須等於 runtime desired target")
)

// LocalPaperPortsRequest is the only constructor input for the local Paper
// write capability. The ledger cannot connect to a formal broker.
type LocalPaperPortsRequest struct {
	Market            MarketSnapshotPort
	Signals           SignalCalculationPort
	NoTrade           bool
	Risk              paperrisk.TMFPolicy13Request
	Ledger            LocalPaperTMFLedger
	EntryMarket       paperbroker.TMFMarketSummary
	ProtectiveStopTWD float64
	At                time.Time
}

// LocalPaperTMFLedger is the narrow broker seam used by Runtime. The concrete
// implementation journals each TMF mutation before Runtime can continue.
type LocalPaperTMFLedger interface {
	Submit(context.Context, paperbroker.TMFSubmitRequest) (paperbroker.TMFReceipt, error)
	Settle(context.Context, paperbroker.TMFSettleRequest) (paperbroker.TMFReceipt, error)
	Snapshot(context.Context, paperbroker.TMFSnapshotRequest) (paperbroker.TMFAccountSnapshot, error)
	Position() int
}

type LocalPaperPortCalls struct {
	Portfolio      int `json:"portfolio"`
	Risk           int `json:"risk"`
	Execution      int `json:"execution"`
	Reconciliation int `json:"reconciliation"`
}

// LocalPaperRuntime is sealed by an unexported method. Callers cannot replace
// Risk, Execution, or Reconciliation after construction.
type LocalPaperRuntime interface {
	Calls() LocalPaperPortCalls
	localPaperRuntime()
	runtimePorts() Ports
}

func NewLocalPaperPorts(request LocalPaperPortsRequest) (LocalPaperRuntime, error) {
	if request.Market == nil || request.Signals == nil || request.Ledger == nil || request.At.IsZero() {
		return nil, ErrLocalPaperPortsInvalid
	}
	if !request.NoTrade && (request.EntryMarket.Session != paperbroker.TMFSessionDay || request.ProtectiveStopTWD <= 0 ||
		request.Risk.Context.TaskID == "" || request.Risk.EvaluatedAt.IsZero() || !request.Risk.EvaluatedAt.Equal(request.At) ||
		request.Risk.Order.Session != paperrisk.TMFTradingSessionDay || request.Risk.Order.Quantity != 1 ||
		request.Risk.Order.EntryPriceTWD != request.EntryMarket.Close || request.Risk.Order.ProtectiveStopTWD != request.ProtectiveStopTWD ||
		request.Risk.Order.EstimatedMarginTWD != paperbroker.TMFEstimatedMarginTWD) {
		return nil, ErrLocalPaperPortsInvalid
	}
	calls := &localPaperCallCounter{}
	risk := &localPaperRiskState{request: request.Risk}
	ports := Ports{
		Market:         request.Market,
		Signals:        request.Signals,
		Portfolio:      localPaperPortfolioPort{calls: calls},
		Risk:           localPaperRiskPort{state: risk, calls: calls},
		Execution:      localPaperExecutionPort{ledger: request.Ledger, risk: risk, market: request.EntryMarket, protectiveStopTWD: request.ProtectiveStopTWD, at: request.At, calls: calls},
		Reconciliation: localPaperReconciliationPort{ledger: request.Ledger, market: request.EntryMarket, at: request.At, calls: calls},
	}
	return localPaperRuntime{ports: ports, calls: calls}, nil
}

func RunLocalPaper(ctx context.Context, input RunInput, paper LocalPaperRuntime) (RunResult, error) {
	if paper == nil {
		return RunResult{}, ErrLocalPaperPortsInvalid
	}
	input.Ports = paper.runtimePorts()
	return run(ctx, input, runtimeIdentity{mode: RuntimeModeLocalPaper, operationalEffect: OperationalEffectLocalPaper, riskAccess: true, brokerAccess: true, executionReason: "local_paper_submitted", completionReason: "local_paper_completed"})
}

type localPaperRuntime struct {
	ports Ports
	calls *localPaperCallCounter
}

func (localPaperRuntime) localPaperRuntime()           {}
func (r localPaperRuntime) runtimePorts() Ports        { return r.ports }
func (r localPaperRuntime) Calls() LocalPaperPortCalls { return r.calls.Calls() }

type localPaperCallCounter struct {
	mu    sync.Mutex
	calls LocalPaperPortCalls
}

func (c *localPaperCallCounter) Calls() LocalPaperPortCalls {
	c.mu.Lock()
	defer c.mu.Unlock()
	return c.calls
}
func (c *localPaperCallCounter) recordPortfolio() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Portfolio++
}
func (c *localPaperCallCounter) recordRisk() { c.mu.Lock(); defer c.mu.Unlock(); c.calls.Risk++ }
func (c *localPaperCallCounter) recordExecution() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Execution++
}
func (c *localPaperCallCounter) recordReconciliation() {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.calls.Reconciliation++
}

type localPaperPortfolioPort struct{ calls *localPaperCallCounter }

func (localPaperPortfolioPort) offlineRuntimePort() {}
func (p localPaperPortfolioPort) Target(ctx context.Context, request TargetRequest) (int, error) {
	p.calls.recordPortfolio()
	if err := ctx.Err(); err != nil {
		return 0, err
	}
	if request.MaxContracts != 1 || absolute(request.DesiredTarget) > 1 || request.DesiredTarget != targetFor(request.AggregateWeight, request.MaxContracts) {
		return 0, ErrLocalPaperTargetInvalid
	}
	return request.DesiredTarget, nil
}

type localPaperRiskPort struct {
	state *localPaperRiskState
	calls *localPaperCallCounter
}

type localPaperRiskState struct {
	mu       sync.Mutex
	request  paperrisk.TMFPolicy13Request
	decision paperrisk.Decision
}

func (s *localPaperRiskState) evaluate(ctx context.Context, request RiskRequest) (paperrisk.Decision, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if string(s.request.Context.TaskID) != request.CycleID {
		return paperrisk.Decision{}, ErrLocalPaperPortsInvalid
	}
	wantSide := paperrisk.OrderSideBuy
	if request.Target < 0 {
		wantSide = paperrisk.OrderSideSell
	}
	if s.request.Order.Side != wantSide || s.request.Order.Quantity != 1 || s.request.Order.PositionEffect != paperrisk.PositionEffectOpen {
		return paperrisk.Decision{}, ErrLocalPaperPortsInvalid
	}
	decision, err := paperrisk.EvaluateTMFPolicy13(ctx, s.request)
	if err == nil {
		s.decision = decision
	}
	return decision, err
}

func (s *localPaperRiskState) approved() (paperrisk.Decision, bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.decision, s.decision.Allowed()
}

func (localPaperRiskPort) offlineRuntimePort() {}
func (p localPaperRiskPort) Decide(ctx context.Context, request RiskRequest) (RiskDecision, error) {
	p.calls.recordRisk()
	if err := ctx.Err(); err != nil {
		return RiskDecision{}, err
	}
	decision, err := p.state.evaluate(ctx, request)
	if err != nil {
		return RiskDecision{}, err
	}
	identity := decision.Evidence()
	result := RiskDecision{Allowed: decision.Allowed(), ReasonCode: decision.ReasonCode()}
	if identity.Present() {
		result.Evidence = []SourceEvidence{{Type: identity.Kind(), Path: identity.Path(), SHA256: identity.SHA256()}}
	}
	return result, nil
}

type localPaperExecutionPort struct {
	ledger            LocalPaperTMFLedger
	risk              *localPaperRiskState
	market            paperbroker.TMFMarketSummary
	protectiveStopTWD float64
	at                time.Time
	calls             *localPaperCallCounter
}

func (localPaperExecutionPort) offlineRuntimePort() {}
func (p localPaperExecutionPort) Submit(ctx context.Context, request ExecutionRequest) (ExecutionReceipt, error) {
	p.calls.recordExecution()
	if err := ctx.Err(); err != nil {
		return ExecutionReceipt{}, err
	}
	side := paperbroker.TMFBuy
	if request.Target < 0 {
		side = paperbroker.TMFSell
	}
	decision, approved := p.risk.approved()
	if !approved {
		return ExecutionReceipt{}, ErrLocalPaperPortsInvalid
	}
	receipt, err := p.ledger.Submit(ctx, paperbroker.TMFSubmitRequest{CommandID: "local-paper-submit-" + request.CycleID, CycleID: request.CycleID, Session: paperbroker.TMFSessionDay, Side: side, Quantity: 1, LimitPrice: p.market.Close, ProtectiveStopTWD: p.protectiveStopTWD, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD, RiskAuthorization: decision, EventAt: p.at})
	if err != nil {
		return ExecutionReceipt{}, err
	}
	settled, err := p.ledger.Settle(ctx, paperbroker.TMFSettleRequest{OrderID: receipt.OrderID(), RequestedQuantity: 1, Market: p.market, EventAt: p.at})
	if err != nil {
		return ExecutionReceipt{}, err
	}
	filled := request.Target
	if settled.State() != paperbroker.TMFOrderFilled {
		filled = 0
	}
	return ExecutionReceipt{OrderID: settled.OrderID(), Target: request.Target, FilledContracts: filled, ReasonCode: "local_paper_settled"}, nil
}

type localPaperReconciliationPort struct {
	ledger LocalPaperTMFLedger
	market paperbroker.TMFMarketSummary
	at     time.Time
	calls  *localPaperCallCounter
}

func (localPaperReconciliationPort) offlineRuntimePort() {}
func (p localPaperReconciliationPort) Reconcile(ctx context.Context, request ReconciliationRequest) (ReconciliationResult, error) {
	p.calls.recordReconciliation()
	if err := ctx.Err(); err != nil {
		return ReconciliationResult{}, err
	}
	if p.ledger.Position() != request.ExpectedPosition {
		return ReconciliationResult{}, paperbroker.ErrReconciliationRequired
	}
	if request.ExpectedPosition != 0 {
		snapshot, err := p.ledger.Snapshot(ctx, paperbroker.TMFSnapshotRequest{CycleID: request.CycleID, Market: p.market, EventAt: p.at})
		if err != nil {
			return ReconciliationResult{}, err
		}
		if !snapshot.Verified() || snapshot.Position() != request.ExpectedPosition {
			return ReconciliationResult{}, paperbroker.ErrReconciliationRequired
		}
	}
	return ReconciliationResult{ActualPosition: request.ExpectedPosition, Reconciled: true, ReasonCode: "local_paper_reconciled"}, nil
}
