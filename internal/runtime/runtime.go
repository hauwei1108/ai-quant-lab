// Package runtime 提供僅限離線演練的確定性交易 Runtime。
package runtime

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimecycle"
)

const (
	RuntimeModeOfflineRehearsal  = "offline_rehearsal"
	RuntimeModeLocalPaper        = "local_paper"
	OperationalEffectNone        = "none"
	OperationalEffectLocalPaper  = "local_paper"
	ForeignPositioningStrategyID = "tmf-foreign-options-agreement-only"
)

type runtimeIdentity struct {
	mode              string
	operationalEffect string
	riskAccess        bool
	brokerAccess      bool
	executionReason   string
	completionReason  string
}

var offlineRehearsalIdentity = runtimeIdentity{mode: RuntimeModeOfflineRehearsal, operationalEffect: OperationalEffectNone, executionReason: "offline_simulated", completionReason: "offline_completed"}

type RunInput struct {
	CycleID           string
	At                time.Time
	LeaseJSON         []byte
	EvidencePath      string
	PortfolioDecision *PortfolioDecision
	Ports             Ports
	Evidence          EvidencePublisher
}
type Ports struct {
	Market         MarketSnapshotPort
	Signals        SignalCalculationPort
	Portfolio      PortfolioTargetPort
	Risk           RiskDecisionPort
	Execution      ExecutionPort
	Reconciliation PositionReconciliationPort
}

// sealedOfflinePort 使交易相關 port 僅能由 runtime package 的 adapter 實作。
type sealedOfflinePort interface{ offlineRuntimePort() }
type MarketSnapshotPort interface {
	Snapshot(context.Context, policylease.Lease) (MarketFrame, error)
}
type SignalCalculationPort interface {
	Calculate(context.Context, MarketFrame, []policylease.StrategyAllocation) ([]StrategySignal, error)
}
type PortfolioTargetPort interface {
	sealedOfflinePort
	Target(context.Context, TargetRequest) (int, error)
}
type RiskDecisionPort interface {
	sealedOfflinePort
	Decide(context.Context, RiskRequest) (RiskDecision, error)
}
type ExecutionPort interface {
	sealedOfflinePort
	Submit(context.Context, ExecutionRequest) (ExecutionReceipt, error)
}
type PositionReconciliationPort interface {
	sealedOfflinePort
	Reconcile(context.Context, ReconciliationRequest) (ReconciliationResult, error)
}

type MarketFrame struct {
	FrameID  string           `json:"frame_id"`
	Product  string           `json:"product,omitempty"`
	Session  string           `json:"session"`
	AsOf     string           `json:"as_of,omitempty"`
	Evidence []SourceEvidence `json:"evidence,omitempty"`
}
type StrategySignal struct {
	StrategyID       string            `json:"strategy_id"`
	StrategyVersion  string            `json:"strategy_version"`
	Direction        int               `json:"direction"`
	RawSignal        string            `json:"raw_signal,omitempty"`
	EffectiveSignal  string            `json:"effective_signal,omitempty"`
	OpeningGapGuard  *OpeningGapGuard  `json:"opening_gap_guard,omitempty"`
	EntryGuardResult *EntryGuardResult `json:"entry_guard_result,omitempty"`
	Evidence         []SourceEvidence  `json:"evidence,omitempty"`
}

// SourceEvidence 是唯讀來源資料的可驗證參考；它不代表 Runtime 發布的 evidence。
type SourceEvidence struct {
	Type   string `json:"type"`
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}
type TargetRequest struct {
	CycleID         string `json:"cycle_id"`
	AggregateWeight int    `json:"aggregate_weight"`
	DesiredTarget   int    `json:"desired_target"`
	MaxContracts    int    `json:"max_contracts"`
}
type RiskRequest struct {
	CycleID string `json:"cycle_id"`
	Target  int    `json:"target"`
}
type RiskDecision struct {
	Allowed    bool             `json:"allowed"`
	ReasonCode string           `json:"reason_code"`
	Evidence   []SourceEvidence `json:"evidence,omitempty"`
}
type ExecutionRequest struct {
	CycleID string `json:"cycle_id"`
	Target  int    `json:"target"`
}

// ExecutionReceipt 僅代表 submit/fill；不得用作 position reconciliation。
type ExecutionReceipt struct {
	OrderID         string `json:"order_id"`
	Target          int    `json:"target"`
	FilledContracts int    `json:"filled_contracts"`
	ReasonCode      string `json:"reason_code"`
}
type ReconciliationRequest struct {
	CycleID          string            `json:"cycle_id"`
	ExpectedPosition int               `json:"expected_position"`
	Receipt          *ExecutionReceipt `json:"receipt,omitempty"`
}
type ReconciliationResult struct {
	ActualPosition int    `json:"actual_position"`
	Reconciled     bool   `json:"reconciled"`
	ReasonCode     string `json:"reason_code"`
}
type LeaseIdentity struct {
	LeaseID      string `json:"lease_id"`
	LeaseVersion string `json:"lease_version"`
	SHA256       string `json:"sha256"`
}

// PortfolioDecision is the Agent's explicit daily choice. Runtime validates
// its identity against the Policy Lease but never creates the choice.
type PortfolioDecision struct {
	Decision        string `json:"decision"`
	StrategyID      string `json:"strategy_id,omitempty"`
	StrategyVersion string `json:"strategy_version,omitempty"`
	Rationale       string `json:"rationale"`
}
type CycleSnapshot struct {
	CycleID string       `json:"cycle_id"`
	Session string       `json:"session"`
	State   string       `json:"state"`
	Events  []CycleEvent `json:"events"`
}
type CycleEvent struct {
	Sequence   uint64 `json:"sequence"`
	Type       string `json:"type"`
	ReasonCode string `json:"reason_code,omitempty"`
}
type RunResult struct {
	RuntimeMode       string                `json:"runtime_mode"`
	OperationalEffect string                `json:"operational_effect"`
	NewRisk           bool                  `json:"new_risk"`
	RiskAccess        bool                  `json:"risk_access"`
	BrokerAccess      bool                  `json:"broker_access"`
	CanaryEligible    bool                  `json:"canary_eligible"`
	At                string                `json:"at"`
	Cycle             CycleSnapshot         `json:"cycle"`
	Lease             LeaseIdentity         `json:"lease"`
	PortfolioDecision *PortfolioDecision    `json:"portfolio_decision,omitempty"`
	Outcome           string                `json:"outcome"`
	Target            int                   `json:"target"`
	GovernancePending bool                  `json:"governance_pending"`
	Market            *MarketFrame          `json:"market,omitempty"`
	Signals           []StrategySignal      `json:"signals,omitempty"`
	AggregateWeight   *int                  `json:"aggregate_weight,omitempty"`
	Risk              *RiskDecision         `json:"risk,omitempty"`
	Receipt           *ExecutionReceipt     `json:"receipt,omitempty"`
	Reconciliation    *ReconciliationResult `json:"reconciliation,omitempty"`
	Evidence          EvidenceReference     `json:"evidence"`
}

func Run(ctx context.Context, input RunInput) (RunResult, error) {
	return run(ctx, input, offlineRehearsalIdentity)
}

func run(ctx context.Context, input RunInput, identity runtimeIdentity) (RunResult, error) {
	lease, err := policylease.DecodeStrict(input.LeaseJSON)
	if err != nil {
		return RunResult{}, fmt.Errorf("無法解析 policy lease: %w", err)
	}
	cycle, err := runtimecycle.New(input.CycleID, string(lease.Session))
	if err != nil {
		return RunResult{}, fmt.Errorf("無法建立 runtime cycle: %w", err)
	}
	result := newResult(cycle, lease, input, identity)
	if err := validateInput(ctx, input); err != nil {
		return fail(cycle, result, "invalid_input", err)
	}
	if err := policylease.Validate(lease, input.At); err != nil {
		return fail(cycle, result, "lease_invalid", err)
	}
	if err := validatePortfolioDecision(input.PortfolioDecision, lease); err != nil {
		return fail(cycle, result, "portfolio_decision_invalid", err)
	}
	if err := apply(cycle, runtimecycle.EventLeaseValidated, "lease_matched"); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	if lease.NoTrade {
		result.Target, result.Outcome = 0, "no_trade"
		return noTradeAndReconcile(ctx, cycle, result, input, identity)
	}

	frame, err := input.Ports.Market.Snapshot(ctx, lease)
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "market_unavailable", firstError(err, ctx.Err()))
	}
	if err := validateFrame(frame, string(lease.Session)); err != nil {
		return fail(cycle, result, "market_mismatch", err)
	}
	result.Market = &frame
	signals, err := input.Ports.Signals.Calculate(ctx, frame, lease.StrategyAllocations)
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "signal_unavailable", firstError(err, ctx.Err()))
	}
	aggregate, err := validateSignals(lease.StrategyAllocations, signals)
	if err != nil {
		return fail(cycle, result, "signal_mismatch", err)
	}
	result.Signals, result.AggregateWeight = append([]StrategySignal(nil), signals...), intReference(aggregate)
	if err := apply(cycle, runtimecycle.EventSignalComputed, "signals_validated"); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	desired := targetFor(aggregate, lease.RiskBudget.MaxContracts)
	target, err := input.Ports.Portfolio.Target(ctx, TargetRequest{CycleID: input.CycleID, AggregateWeight: aggregate, DesiredTarget: desired, MaxContracts: lease.RiskBudget.MaxContracts})
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "target_unavailable", firstError(err, ctx.Err()))
	}
	if target != desired || absolute(target) > lease.RiskBudget.MaxContracts {
		return fail(cycle, result, "target_mismatch", errors.New("portfolio target 超出 runtime 確定性界線"))
	}
	result.Target = target
	if err := apply(cycle, runtimecycle.EventTargetPlanned, "target_validated"); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	if target == 0 {
		result.Outcome = "no_trade"
		return noTradeAndReconcile(ctx, cycle, result, input, identity)
	}

	decision, err := input.Ports.Risk.Decide(ctx, RiskRequest{CycleID: input.CycleID, Target: target})
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "risk_unavailable", firstError(err, ctx.Err()))
	}
	if err := requireTrimmed(decision.ReasonCode); err != nil {
		return fail(cycle, result, "risk_invalid", err)
	}
	result.Risk = &decision
	if !decision.Allowed {
		if err := apply(cycle, runtimecycle.EventRiskRejected, decision.ReasonCode); err != nil {
			return fail(cycle, result, "cycle_transition", err)
		}
		result.Outcome = "risk_rejected"
		return reconcileAndPublish(ctx, cycle, result, input, 0, nil, identity)
	}
	result.NewRisk = identity.operationalEffect == OperationalEffectLocalPaper
	if err := apply(cycle, runtimecycle.EventRiskApproved, decision.ReasonCode); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	receipt, err := input.Ports.Execution.Submit(ctx, ExecutionRequest{CycleID: input.CycleID, Target: target})
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "execution_unavailable", firstError(err, ctx.Err()))
	}
	if err := validateReceipt(receipt, target); err != nil {
		return fail(cycle, result, "receipt_mismatch", err)
	}
	result.Receipt = &receipt
	if err := apply(cycle, runtimecycle.EventExecutionSubmitted, identity.executionReason); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	result.Outcome = "reconciled"
	return reconcileAndPublish(ctx, cycle, result, input, target, &receipt, identity)
}

func noTradeAndReconcile(ctx context.Context, cycle *runtimecycle.Cycle, result RunResult, input RunInput, identity runtimeIdentity) (RunResult, error) {
	if err := apply(cycle, runtimecycle.EventNoTrade, "offline_no_trade"); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	return reconcileAndPublish(ctx, cycle, result, input, 0, nil, identity)
}
func reconcileAndPublish(ctx context.Context, cycle *runtimecycle.Cycle, result RunResult, input RunInput, expected int, receipt *ExecutionReceipt, identity runtimeIdentity) (RunResult, error) {
	if err := ctx.Err(); err != nil {
		return fail(cycle, result, "context_cancelled", err)
	}
	reconciliation, err := input.Ports.Reconciliation.Reconcile(ctx, ReconciliationRequest{CycleID: input.CycleID, ExpectedPosition: expected, Receipt: receipt})
	if err != nil || ctx.Err() != nil {
		return fail(cycle, result, "reconciliation_unavailable", firstError(err, ctx.Err()))
	}
	if err := validateReconciliation(reconciliation, expected); err != nil {
		return fail(cycle, result, "reconciliation_mismatch", err)
	}
	result.Reconciliation = &reconciliation
	if err := apply(cycle, runtimecycle.EventReconciled, reconciliation.ReasonCode); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	return publishThenComplete(ctx, cycle, result, input, identity)
}
func publishThenComplete(ctx context.Context, cycle *runtimecycle.Cycle, result RunResult, input RunInput, identity runtimeIdentity) (RunResult, error) {
	result.Cycle = snapshot(cycle.Snapshot())
	predicted, err := projectedCompleted(result.Cycle, identity.completionReason)
	if err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	predictedResult := result
	predictedResult.Cycle, predictedResult.GovernancePending = predicted, false
	reference, err := input.Evidence.Publish(ctx, input.EvidencePath, EvidenceDocument{Result: predictedResult})
	if err != nil || ctx.Err() != nil {
		result.GovernancePending = true
		return result, fmt.Errorf("evidence publication 失敗: %w", firstError(err, ctx.Err()))
	}
	if err := apply(cycle, runtimecycle.EventCompleted, identity.completionReason); err != nil {
		return fail(cycle, result, "cycle_transition", err)
	}
	result.Cycle, result.Evidence, result.GovernancePending = snapshot(cycle.Snapshot()), reference, false
	return result, nil
}

func validateInput(ctx context.Context, input RunInput) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if input.CycleID == "" || input.At.IsZero() || input.EvidencePath == "" {
		return errors.New("runtime input 不完整")
	}
	if input.Ports.Market == nil || input.Ports.Signals == nil || input.Ports.Portfolio == nil || input.Ports.Risk == nil || input.Ports.Execution == nil || input.Ports.Reconciliation == nil || input.Evidence == nil {
		return errors.New("runtime ports 不完整")
	}
	return nil
}
func validateFrame(frame MarketFrame, session string) error {
	if err := requireTrimmed(frame.FrameID); err != nil {
		return err
	}
	if frame.Session != session {
		return errors.New("market frame 與 lease 不相符")
	}
	return nil
}
func validateSignals(allocations []policylease.StrategyAllocation, signals []StrategySignal) (int, error) {
	if len(signals) != len(allocations) {
		return 0, errors.New("strategy signals 數量不相符")
	}
	weights := make(map[string]int, len(allocations))
	for _, a := range allocations {
		weights[a.StrategyID+"\x00"+a.StrategyVersion] = a.WeightBPS
	}
	seen, aggregate := make(map[string]bool, len(signals)), 0
	for _, signal := range signals {
		key, weight := signal.StrategyID+"\x00"+signal.StrategyVersion, weights[signal.StrategyID+"\x00"+signal.StrategyVersion]
		if _, known := weights[key]; !known || seen[key] {
			return 0, errors.New("strategy signal 缺少、重複或非預期")
		}
		if signal.Direction < -1 || signal.Direction > 1 {
			return 0, errors.New("strategy signal direction 不合法")
		}
		seen[key] = true
		aggregate += weight * signal.Direction
	}
	if len(seen) != len(weights) {
		return 0, errors.New("strategy signal 缺少")
	}
	return aggregate, nil
}

func validatePortfolioDecision(decision *PortfolioDecision, lease policylease.Lease) error {
	if decision == nil {
		return nil
	}
	if strings.TrimSpace(decision.Rationale) == "" || strings.TrimSpace(decision.Rationale) != decision.Rationale {
		return errors.New("portfolio decision rationale 無效")
	}
	switch decision.Decision {
	case "cash":
		if decision.StrategyID != "" || decision.StrategyVersion != "" || !lease.NoTrade || lease.RiskBudget.MaxContracts != 0 || len(lease.StrategyAllocations) != 0 {
			return errors.New("cash decision 與 no-trade lease 不一致")
		}
	case "orders":
		if decision.StrategyID == "" || decision.StrategyVersion == "" || lease.NoTrade || lease.RiskBudget.MaxContracts != 1 || len(lease.StrategyAllocations) != 1 {
			return errors.New("orders decision 與 one-contract lease 不一致")
		}
		allocation := lease.StrategyAllocations[0]
		if allocation.StrategyID != decision.StrategyID || allocation.StrategyVersion != decision.StrategyVersion || allocation.WeightBPS != 10000 {
			return errors.New("orders decision identity 與 lease 不一致")
		}
	default:
		return errors.New("portfolio decision 類型無效")
	}
	return nil
}
func validateReceipt(receipt ExecutionReceipt, target int) error {
	if err := requireTrimmed(receipt.OrderID); err != nil {
		return err
	}
	if err := requireTrimmed(receipt.ReasonCode); err != nil {
		return err
	}
	if receipt.Target != target || receipt.FilledContracts != target {
		return errors.New("execution receipt 與 target 不相符")
	}
	return nil
}
func validateReconciliation(value ReconciliationResult, expected int) error {
	if !value.Reconciled || value.ActualPosition != expected {
		return errors.New("position reconciliation 與 expected position 不相符")
	}
	return requireTrimmed(value.ReasonCode)
}
func requireTrimmed(value string) error {
	if strings.TrimSpace(value) == "" || strings.TrimSpace(value) != value {
		return errors.New("必要字串不得為空或含首尾空白")
	}
	return nil
}
func targetFor(aggregate, max int) int {
	if aggregate > 0 {
		return max
	}
	if aggregate < 0 {
		return -max
	}
	return 0
}
func absolute(v int) int {
	if v < 0 {
		return -v
	}
	return v
}
func firstError(first, second error) error {
	if first != nil {
		return first
	}
	return second
}
func apply(cycle *runtimecycle.Cycle, event runtimecycle.EventType, reason string) error {
	return cycle.Apply(runtimecycle.Event{Type: event, ReasonCode: reason})
}
func newResult(cycle *runtimecycle.Cycle, lease policylease.Lease, input RunInput, identity runtimeIdentity) RunResult {
	var decision *PortfolioDecision
	if input.PortfolioDecision != nil {
		copy := *input.PortfolioDecision
		decision = &copy
	}
	return RunResult{RuntimeMode: identity.mode, OperationalEffect: identity.operationalEffect, RiskAccess: identity.riskAccess, BrokerAccess: identity.brokerAccess, At: input.At.Format(time.RFC3339), Cycle: snapshot(cycle.Snapshot()), Lease: LeaseIdentity{LeaseID: lease.LeaseID, LeaseVersion: lease.LeaseVersion, SHA256: sha256Hex(input.LeaseJSON)}, PortfolioDecision: decision}
}
func fail(cycle *runtimecycle.Cycle, result RunResult, reason string, cause error) (RunResult, error) {
	if !isTerminal(cycle.Snapshot().State) {
		_ = apply(cycle, runtimecycle.EventFailed, reason)
	}
	result.Cycle, result.Outcome = snapshot(cycle.Snapshot()), "failed"
	return result, fmt.Errorf("runtime fail closed: %w", cause)
}
func isTerminal(state runtimecycle.State) bool {
	return state == runtimecycle.StateCompleted || state == runtimecycle.StateFailed
}
func snapshot(value runtimecycle.Snapshot) CycleSnapshot {
	events := make([]CycleEvent, 0, len(value.Events))
	for _, event := range value.Events {
		events = append(events, CycleEvent{Sequence: event.Sequence, Type: string(event.Type), ReasonCode: event.ReasonCode})
	}
	return CycleSnapshot{CycleID: value.CycleID, Session: string(value.Session), State: string(value.State), Events: events}
}
func projectedCompleted(value CycleSnapshot, reason string) (CycleSnapshot, error) {
	if value.State != string(runtimecycle.StateReconciled) {
		return CycleSnapshot{}, errors.New("只有 reconciled cycle 可預計完成")
	}
	predicted := value
	predicted.Events = append(append([]CycleEvent(nil), value.Events...), CycleEvent{Sequence: uint64(len(value.Events) + 1), Type: string(runtimecycle.EventCompleted), ReasonCode: reason})
	predicted.State = string(runtimecycle.StateCompleted)
	return predicted, nil
}
func intReference(value int) *int { return &value }
