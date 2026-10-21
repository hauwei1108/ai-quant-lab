package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

type AgentExecutorConfig struct {
	CycleID               string
	TaskID                string
	Broker                Broker
	Journal               Journal
	OpeningObservationAt  time.Time
	TradingDate           string
	OperationMode         string
	Replay                bool
	OperationLog          operationlog.Recorder
	Now                   func() time.Time
	MaximumPlannedLossTWD float64
	RoundTripCostsTWD     float64
	EligibleStrategyStage string
	OpeningGapFilter      string
	// EntryGuard runs at the start of Open, before the opening observation and
	// any Broker order call; an error refuses the entry. Risk reduction (close,
	// recovery, adoption of a verified position) never consults it.
	EntryGuard func(context.Context) error
}

// AgentExecutor adapts the strategy-neutral Session controller to the existing
// Risk and simulation-only Broker Tool boundary.
type AgentExecutor struct {
	config                  AgentExecutorConfig
	current                 *agentpaper.Decision
	reference               float64
	lastOrderID             string
	pendingOrderID          string
	fillsObserved           int
	protectiveMarketLossTWD float64
	protectiveStopPriceTWD  float64
}

func NewAgentExecutor(config AgentExecutorConfig) (*AgentExecutor, error) {
	if config.CycleID == "" || config.TaskID == "" || config.Broker == nil || config.Journal == nil {
		return nil, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	if config.OperationLog == nil {
		config.OperationLog = operationlog.Noop()
	}
	if config.OperationMode == "" {
		config.OperationMode = "paper"
	}
	if config.MaximumPlannedLossTWD == 0 {
		config.MaximumPlannedLossTWD = 4000
	}
	if config.MaximumPlannedLossTWD <= 0 || config.MaximumPlannedLossTWD > 6000 {
		return nil, ErrInvalidRequest
	}
	if config.RoundTripCostsTWD == 0 {
		config.RoundTripCostsTWD = 80
	}
	if config.OpeningGapFilter == "" {
		config.OpeningGapFilter = "required"
	}
	if config.OpeningGapFilter != "required" && config.OpeningGapFilter != "none" {
		return nil, ErrInvalidRequest
	}
	if math.IsNaN(config.RoundTripCostsTWD) || math.IsInf(config.RoundTripCostsTWD, 0) || config.RoundTripCostsTWD < 80 || config.RoundTripCostsTWD >= config.MaximumPlannedLossTWD || config.EligibleStrategyStage == "provisional_paper" && config.MaximumPlannedLossTWD > 4000 {
		return nil, ErrInvalidRequest
	}
	return &AgentExecutor{config: config}, nil
}

func (e *AgentExecutor) acceptsStage(stage string) bool {
	return stage == "experimental_paper" || stage == "paper" || stage == "provisional_paper" && e.config.EligibleStrategyStage == "provisional_paper"
}

func (e *AgentExecutor) Open(ctx context.Context, decision agentpaper.Decision) (int, error) {
	if e == nil || decision.Action != agentpaper.ActionEnter || decision.Strategy.ID == "" || decision.Strategy.Version == "" || !e.acceptsStage(decision.Strategy.Stage) || decision.Limits.MaximumContracts != 1 || decision.Limits.MaximumPlannedLossTWD != e.config.MaximumPlannedLossTWD || !decision.Simulation || decision.LiveEffect != "none" {
		return 0, ErrInvalidRequest
	}
	execution := decision.Signal.ExecutionIdentity()
	month, monthErr := time.Parse("200601", execution.Contract)
	if execution.ExecutionDate != decision.TradingDate || monthErr != nil || month.Format("200601") != execution.Contract || decision.Signal.HasOpeningGapGuard() != (e.config.OpeningGapFilter == "required") || e.config.OpeningGapFilter == "none" && decision.Signal.Execution == nil {
		return 0, ErrInvalidRequest
	}
	if e.config.EntryGuard != nil {
		if err := e.config.EntryGuard(ctx); err != nil {
			e.record("risk.entry_guard", "failed", entryGuardErrorCode(err), nil)
			return 0, fmt.Errorf("entry refused: %w", err)
		}
	}
	e.record("market.opening_observation", "started", "", nil)
	observation, err := e.config.Broker.OpeningObservation(ctx, "TMFR1", decision.TradingDate)
	if err != nil {
		e.record("market.opening_observation", "failed", boundedExecutionCause(err, "opening_observation_unavailable"), nil)
		return 0, fmt.Errorf("%w: completed opening observation", ErrBrokerStateUnknown)
	}
	expectedObservation := e.config.OpeningObservationAt.In(agentTaipei())
	evaluationValid := !observation.EvaluatedAt.Before(expectedObservation.Add(time.Minute)) && !observation.EvaluatedAt.After(e.now().Add(5*time.Second))
	if !e.config.Replay {
		evaluationValid = evaluationValid && observation.EvaluatedAt.Before(expectedObservation.Add(2*time.Minute))
	}
	if expectedObservation.IsZero() || expectedObservation.Format(time.DateOnly) != decision.TradingDate || observation.Contract != "TMFR1" || !observation.Completed || !observation.ObservedAt.Equal(expectedObservation) || !evaluationValid || observation.Open <= 0 || observation.Close <= 0 {
		e.record("market.opening_observation", "failed", "opening_observation_identity", map[string]any{"observed_at": observation.ObservedAt, "evaluated_at": observation.EvaluatedAt})
		return 0, fmt.Errorf("%w: completed opening observation identity", ErrBrokerStateUnknown)
	}
	e.record("market.opening_observation", "succeeded", "", map[string]any{"contract": observation.Contract, "delivery_month": observation.DeliveryMonth, "observed_at": observation.ObservedAt, "evaluated_at": observation.EvaluatedAt})
	if err := e.config.Journal.Record(ctx, "agent_opening_observation_verified", map[string]any{"observed_at": observation.ObservedAt, "evaluated_at": observation.EvaluatedAt}, e.now()); err != nil {
		return 0, err
	}
	direction := 1
	if decision.Side == agentpaper.SideSell {
		direction = -1
	}
	guardEvaluatedAt := observation.EvaluatedAt
	if e.config.Replay {
		guardEvaluatedAt = expectedObservation.Add(time.Minute)
	}
	guard := decision.Signal.OpeningGapGuard
	var gapFilter *traderuntime.OpeningGapGuard
	if decision.Signal.HasOpeningGapGuard() {
		gapFilter = &traderuntime.OpeningGapGuard{ExecutionDate: guard.ExecutionDate, Contract: guard.Contract, PriorClose: guard.PriorClose, MaximumDirectionalGapReturn: guard.MaximumDirectionalGapReturn}
	}
	guarded := traderuntime.ApplyOpeningGapGuards([]traderuntime.StrategySignal{{StrategyID: decision.Strategy.ID, StrategyVersion: decision.Strategy.Version, Direction: direction, RawSignal: decision.Signal.RawSignal, EffectiveSignal: decision.Signal.EffectiveSignal, OpeningGapGuard: gapFilter}}, traderuntime.OpeningObservation{Contract: observation.DeliveryMonth, ObservedAt: observation.ObservedAt, Open: observation.Open, Completed: observation.Completed, EvaluatedAt: guardEvaluatedAt})
	if len(guarded) != 1 || guarded[0].Direction == 0 || observation.DeliveryMonth != execution.Contract {
		reason := "opening_gap_guard_failed"
		if observation.DeliveryMonth != execution.Contract {
			reason = "opening_contract_mismatch"
		}
		if len(guarded) == 1 && guarded[0].EntryGuardResult != nil {
			reason = guarded[0].EntryGuardResult.ReasonCode
		}
		if recordErr := e.config.Journal.Record(ctx, "agent_entry_reduced_to_cash", map[string]any{"reason_code": reason, "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now()); recordErr != nil {
			e.record("strategy.opening_gap_guard", "failed", "evidence_record_unavailable", map[string]any{"reason_code": reason})
			return 0, recordErr
		}
		e.record("strategy.opening_gap_guard", "skipped", "", map[string]any{"reason_code": reason})
		return 0, nil
	}
	e.record("strategy.opening_gap_guard", "succeeded", "", nil)
	e.reference = observation.Close
	e.protectiveMarketLossTWD = decision.Signal.ProtectiveStopDistancePoints * 10
	e.record("broker.snapshot.initial", "started", "", nil)
	snapshot, err := snapshotForNewRisk(ctx, e.config.Broker, e.config.CycleID, e.observeSnapshotRead)
	if err != nil || !validSnapshot(snapshot, e.now()) || !snapshot.OrdersVerified || snapshot.ActiveOrderCount != 0 || snapshot.UnknownOrderCount != 0 || snapshot.Position != 0 {
		e.record("broker.snapshot.initial", "failed", "broker_snapshot_invalid", map[string]any{"position": snapshot.Position, "verified": snapshot.Verified})
		return 0, fmt.Errorf("%w: initial snapshot", ErrBrokerStateUnknown)
	}
	e.record("broker.snapshot.initial", "succeeded", "", e.snapshotDetails(snapshot))
	request, err := e.riskRequest(decision)
	if err != nil {
		e.record("risk.request", "failed", "risk_request_invalid", nil)
		return 0, err
	}
	side := Buy
	if decision.Side == agentpaper.SideSell {
		side = Sell
	}
	e.protectiveStopPriceTWD = protectiveStopPrice(request, side, observation.Close)
	e.record("risk.evaluate", "started", "", map[string]any{"maximum_contracts": 1, "maximum_planned_loss_twd": decision.Limits.MaximumPlannedLossTWD})
	riskDecision, err := evaluateRisk(ctx, request, snapshot, Open, side, observation.Close, e.now())
	if err != nil {
		e.record("risk.evaluate", "failed", operationErrorCode(err), map[string]any{"reason_code": riskDecision.ReasonCode()})
		return 0, err
	}
	e.record("risk.evaluate", "succeeded", "", map[string]any{"reason_code": riskDecision.ReasonCode(), "stop_price_twd": e.protectiveStopPriceTWD, "planned_loss_twd": request.ProtectiveStopLossTWD})
	if err = e.config.Journal.Record(ctx, "agent_risk_approved", map[string]any{"reason_code": riskDecision.ReasonCode(), "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now()); err != nil {
		return 0, err
	}
	clientOrderID := e.config.CycleID + "-entry"
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: side, PositionEffect: Open, Quantity: 1, PriceType: "LMT", TimeInForce: "ROD", LimitPrice: observation.Close, RiskDecision: riskDecision}
	e.record("order.intent", "succeeded", "", map[string]any{"client_order_id": clientOrderID, "side": side, "quantity": 1, "position_effect": Open, "price_type": "LMT", "limit_price_twd": observation.Close})
	if err = e.config.Journal.Record(ctx, "agent_entry_submitted", map[string]any{"client_order_id": clientOrderID, "submission_result": "pending_reconciliation"}, e.now()); err != nil {
		return 0, err
	}
	e.record("broker.submit", "started", "", map[string]any{"client_order_id": clientOrderID})
	status, submitErr := e.config.Broker.Submit(ctx, order)
	if submitErr != nil || !validOrderIdentity(status, clientOrderID) {
		e.record("broker.submit", "failed", boundedExecutionCause(submitErr, "broker_submit_unknown"), map[string]any{"client_order_id": clientOrderID})
		if _, err = verifiedOrderState(ctx, e.config.Broker, clientOrderID); err != nil {
			e.record("broker.order_state", "failed", boundedExecutionCause(err, "broker_order_state_unknown"), map[string]any{"client_order_id": clientOrderID})
			return 0, fmt.Errorf("%w: entry submit result", ErrBrokerStateUnknown)
		}
	} else {
		e.record("broker.submit", "succeeded", "", map[string]any{"client_order_id": clientOrderID, "state": status.State})
	}
	e.record("broker.order_state", "started", "", map[string]any{"client_order_id": clientOrderID})
	verified, err := verifiedOrderState(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		e.record("broker.order_state", "failed", boundedExecutionCause(err, "broker_order_state_unknown"), map[string]any{"client_order_id": clientOrderID})
		return 0, err
	}
	e.record("broker.order_state", "succeeded", "", map[string]any{"client_order_id": clientOrderID, "state": verified.State})
	if err = e.config.Journal.Record(ctx, "agent_entry_reconciled", orderEvidence(verified), e.now()); err != nil {
		return 0, err
	}
	copy := decision
	e.current = &copy
	e.lastOrderID = clientOrderID
	if verified.State == "submitted" {
		e.pendingOrderID = clientOrderID
		e.record("entry.result", "succeeded", "", map[string]any{"state": "submitted", "filled": false})
		return 0, nil
	}
	e.record("broker.snapshot.entry", "started", "", nil)
	post, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(post, e.now()) {
		e.record("broker.snapshot.entry", "failed", "broker_snapshot_invalid", nil)
		return 0, fmt.Errorf("%w: entry snapshot", ErrBrokerStateUnknown)
	}
	e.record("broker.snapshot.entry", "succeeded", "", e.snapshotDetails(post))
	if verified.State == "cancelled" {
		if post.Position != 0 {
			return 0, fmt.Errorf("%w: cancelled entry position mismatch", ErrBrokerStateUnknown)
		}
		return 0, nil
	}
	if verified.State != "filled" || post.Position != signedPosition(side) {
		e.record("entry.result", "failed", "entry_position_mismatch", map[string]any{"order_state": verified.State, "position": post.Position})
		return 0, fmt.Errorf("%w: entry position mismatch", ErrBrokerStateUnknown)
	}
	e.fillsObserved++
	details := e.snapshotDetails(post)
	details["client_order_id"] = clientOrderID
	details["state"] = "filled"
	details["filled"] = true
	addFillEvidence(details, verified)
	e.record("entry.result", "succeeded", "", details)
	return 1, nil
}

func (e *AgentExecutor) record(stage, status, code string, details map[string]any) {
	if e == nil || e.config.OperationLog == nil {
		return
	}
	at := e.now().In(agentTaipei())
	tradingDate := e.config.TradingDate
	if tradingDate == "" {
		tradingDate = at.Format(time.DateOnly)
	}
	e.config.OperationLog.Record(operationlog.Event{Mode: e.config.OperationMode, TradingDate: tradingDate, CycleID: e.config.CycleID, Component: "execution", Stage: stage, Status: status, ErrorCode: code, OccurredAt: at, Replay: e.config.Replay, Details: details})
}

// entryGuardErrorCode separates a definitive evidence failure (the chain is
// recorded invalid or verified invalid) from a guard that could not verify at
// all (the database is unreadable); both refuse the entry.
func entryGuardErrorCode(err error) string {
	if errors.Is(err, opsruntime.ErrEventChainInvalid) {
		return "runtime_evidence_invalid"
	}
	return "runtime_evidence_unverified"
}

func operationErrorCode(err error) string {
	switch {
	case errors.Is(err, ErrRiskRejected):
		return "risk_rejected"
	case errors.Is(err, ErrBrokerStateUnknown):
		return "broker_state_unknown"
	case errors.Is(err, ErrFinalPositionNotFlat):
		return "final_position_not_flat"
	default:
		return "execution_error"
	}
}

func boundedExecutionCause(err error, fallback string) string {
	if err == nil {
		return fallback
	}
	message := err.Error()
	if separator := strings.LastIndex(message, ": "); separator >= 0 {
		if candidate := safeToolErrorCode(message[separator+2:]); candidate != "unknown" {
			return candidate
		}
	}
	return fallback
}

func (e *AgentExecutor) Close(ctx context.Context, reason string) (int, error) {
	if e == nil || e.current == nil || reason == "" {
		return 0, ErrInvalidRequest
	}
	e.record("broker.snapshot.close", "started", "", map[string]any{"reason": reason})
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		e.record("broker.snapshot.close", "failed", "broker_snapshot_invalid", nil)
		return 0, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) || snapshot.Position == 0 {
		e.record("broker.snapshot.close", "failed", "broker_snapshot_invalid", map[string]any{"position": snapshot.Position})
		return 0, fmt.Errorf("%w: close snapshot", ErrBrokerStateUnknown)
	}
	e.record("broker.snapshot.close", "succeeded", "", e.snapshotDetails(snapshot))
	request, err := e.riskRequest(*e.current)
	if err != nil {
		return 0, err
	}
	closeSide := Sell
	if snapshot.Position < 0 {
		closeSide = Buy
	}
	e.record("risk.exit", "started", "", map[string]any{"reason": reason})
	riskDecision, err := evaluateRisk(ctx, request, snapshot, Close, closeSide, e.reference, e.now())
	if err != nil {
		e.record("risk.exit", "failed", operationErrorCode(err), nil)
		return 0, err
	}
	e.record("risk.exit", "succeeded", "", map[string]any{"reason_code": riskDecision.ReasonCode()})
	clientOrderID, err := e.exitClientOrderID(ctx)
	if err != nil {
		e.record("broker.exit_identity", "failed", "broker_order_state_unknown", nil)
		return 0, err
	}
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: closeSide, PositionEffect: Close, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", LimitPrice: 0, RiskDecision: riskDecision}
	e.record("order.exit_intent", "succeeded", "", map[string]any{"client_order_id": clientOrderID, "reason": reason, "side": closeSide, "quantity": 1, "position_effect": Close, "price_type": "MKT"})
	if err = e.config.Journal.Record(ctx, "agent_exit_submitted", map[string]any{"client_order_id": clientOrderID, "reason": reason, "submission_result": "pending_reconciliation"}, e.now()); err != nil {
		return 0, err
	}
	e.record("broker.exit_submit", "started", "", map[string]any{"client_order_id": clientOrderID})
	status, submitErr := e.config.Broker.Submit(ctx, order)
	if submitErr != nil || !validOrderIdentity(status, clientOrderID) {
		e.record("broker.exit_submit", "failed", "broker_submit_unknown", map[string]any{"client_order_id": clientOrderID})
		if _, err = verifiedOrder(ctx, e.config.Broker, clientOrderID); err != nil {
			return 0, fmt.Errorf("%w: exit submit result", ErrBrokerStateUnknown)
		}
	} else {
		e.record("broker.exit_submit", "succeeded", "", map[string]any{"client_order_id": clientOrderID, "state": status.State})
	}
	e.record("broker.exit_reconcile", "started", "", map[string]any{"client_order_id": clientOrderID})
	verified, err := verifiedOrder(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		e.record("broker.exit_reconcile", "failed", "broker_order_state_unknown", nil)
		return 0, err
	}
	exitDetails := orderEvidence(verified)
	exitDetails["filled"] = verified.Filled
	e.record("broker.exit_reconcile", "succeeded", "", exitDetails)
	if err = e.config.Journal.Record(ctx, "agent_exit_reconciled", orderEvidence(verified), e.now()); err != nil {
		return 0, err
	}
	post, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		e.record("broker.snapshot.final", "failed", "final_position_unknown", nil)
		return 0, errors.Join(ErrFinalPositionNotFlat, err)
	}
	if !validSnapshot(post, e.now()) || post.Position != 0 {
		e.record("broker.snapshot.final", "failed", "final_position_not_flat", map[string]any{"position": post.Position})
		return 0, ErrFinalPositionNotFlat
	}
	e.record("broker.snapshot.final", "succeeded", "", e.snapshotDetails(post))
	e.current = nil
	e.lastOrderID = clientOrderID
	e.fillsObserved++
	return 1, nil
}

// exitClientOrderID preserves the canonical idempotency key unless the Broker
// has externally verified that the primary exit was cancelled. In that one
// case a single, deterministic recovery key is allowed so a safety process can
// flatten the still-open position without deleting or rewriting the original
// execution chain.
func (e *AgentExecutor) exitClientOrderID(ctx context.Context) (string, error) {
	primary := e.config.CycleID + "-exit"
	if !e.config.Broker.KnownOrder(primary) {
		return primary, nil
	}
	status, err := verifiedOrderState(ctx, e.config.Broker, primary)
	if err != nil {
		return "", errors.Join(ErrBrokerStateUnknown, err)
	}
	switch status.State {
	case "submitted":
		return primary, nil
	case "cancelled":
		recovery := e.config.CycleID + "-recovery-exit"
		if !e.config.Broker.KnownOrder(recovery) {
			return recovery, nil
		}
		recoveryStatus, recoveryErr := verifiedOrderState(ctx, e.config.Broker, recovery)
		if recoveryErr != nil {
			return "", errors.Join(ErrBrokerStateUnknown, recoveryErr)
		}
		if recoveryStatus.State == "submitted" {
			return recovery, nil
		}
		return "", ErrBrokerStateUnknown
	default:
		return "", ErrBrokerStateUnknown
	}
}

func (e *AgentExecutor) HasPosition(ctx context.Context) (bool, error) {
	if e == nil {
		return false, ErrInvalidRequest
	}
	if err := e.refreshPending(ctx); err != nil {
		return false, err
	}
	e.record("broker.position_poll", "started", "", nil)
	snapshot, err := readSnapshot(ctx, func(readCtx context.Context) (AccountSnapshot, error) {
		return e.config.Broker.Snapshot(readCtx, e.config.CycleID)
	}, e.observeSnapshotRead)
	if err != nil {
		e.record("broker.position_poll", "failed", snapshotFailureCode(snapshot, e.now(), err), nil)
		return false, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) {
		e.record("broker.position_poll", "failed", snapshotFailureCode(snapshot, e.now(), nil), nil)
		return false, ErrBrokerStateUnknown
	}
	e.record("broker.position_poll", "succeeded", "", e.snapshotDetails(snapshot))
	return snapshot.Position != 0, nil
}

func (e *AgentExecutor) observeSnapshotRead(attempt int, failure error) {
	status, code := "succeeded", ""
	if failure != nil {
		status, code = "failed", "broker_snapshot_read"
	}
	details := SnapshotFailureDetails(failure)
	if details == nil {
		details = map[string]any{}
	}
	details["read_attempt"] = attempt
	e.record("broker.snapshot_read", status, code, details)
}

func snapshotFailureCode(snapshot AccountSnapshot, at time.Time, err error) string {
	var toolError *brokerToolFailure
	if errors.As(err, &toolError) {
		return "broker_" + toolError.Code
	}
	if err != nil {
		if snapshotTransportFailure(err) {
			return "broker_snapshot_transport"
		}
		for fragment, code := range map[string]string{"artifact path mismatch": "broker_snapshot_path", "artifact invalid": "broker_snapshot_schema", "timestamp invalid": "broker_snapshot_timestamp", "position invalid": "broker_snapshot_position", "position total mismatch": "broker_snapshot_position_total", "margin invalid": "broker_snapshot_margin", "contract invalid": "broker_response_contract"} {
			if strings.Contains(err.Error(), fragment) {
				return code
			}
		}
		return "broker_snapshot_invalid"
	}
	if !snapshot.Verified {
		return "broker_snapshot_unverified"
	}
	if snapshot.AsOf.IsZero() {
		return "broker_snapshot_time_missing"
	}
	if snapshot.AsOf.After(at) {
		return "broker_snapshot_future"
	}
	if at.Sub(snapshot.AsOf) > 15*time.Minute {
		return "broker_snapshot_stale"
	}
	return "broker_snapshot_numbers_invalid"
}

func (e *AgentExecutor) CancelPending(ctx context.Context, reason string) error {
	if e == nil || reason == "" {
		return ErrInvalidRequest
	}
	if err := e.refreshPending(ctx); err != nil {
		return err
	}
	if e.pendingOrderID == "" {
		return nil
	}
	status, err := e.config.Broker.Cancel(ctx, e.pendingOrderID)
	if err != nil || status.ClientOrderID != e.pendingOrderID {
		return ErrBrokerStateUnknown
	}
	verified, err := verifiedOrderState(ctx, e.config.Broker, e.pendingOrderID)
	if err != nil || verified.State != "cancelled" {
		return ErrBrokerStateUnknown
	}
	if err = e.config.Journal.Record(ctx, "agent_pending_entry_cancelled", map[string]any{"client_order_id": e.pendingOrderID, "reason": reason}, e.now()); err != nil {
		return err
	}
	e.pendingOrderID = ""
	return nil
}

func (e *AgentExecutor) ObservedFillCount() int {
	if e == nil {
		return 0
	}
	return e.fillsObserved
}

// IntradayCheck makes the fixed strategy's midday checks without consulting
// AI advice. Unknown position identity or stale price evidence fails closed.
func (e *AgentExecutor) IntradayCheck(ctx context.Context, decision agentpaper.Decision) error {
	if e == nil {
		return ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) {
		return ErrBrokerStateUnknown
	}
	if snapshot.Position == 0 {
		return nil
	}
	expected := 1
	if decision.Side == agentpaper.SideSell {
		expected = -1
	}
	if decision.Action != agentpaper.ActionEnter || (decision.Side != agentpaper.SideBuy && decision.Side != agentpaper.SideSell) || snapshot.Position != expected {
		return ErrBrokerStateUnknown
	}
	source, ok := e.config.Broker.(interface {
		IntradayQuote(context.Context) (agentpaper.MarketQuote, error)
	})
	if !ok {
		return ErrBrokerStateUnknown
	}
	quote, err := source.IntradayQuote(ctx)
	for _, price := range []float64{quote.Open, quote.High, quote.Low, quote.Last} {
		if price <= 0 || math.IsNaN(price) || math.IsInf(price, 0) {
			return ErrBrokerStateUnknown
		}
	}
	month, monthErr := time.Parse("200601", quote.DeliveryMonth)
	if err != nil || !quote.Verified || quote.Contract != "TMFR1" || monthErr != nil || month.Format("200601") != quote.DeliveryMonth || quote.DeliveryMonth != decision.Signal.ExecutionIdentity().Contract || quote.ObservedAt.IsZero() || quote.ObservedAt.After(e.now()) || e.now().Sub(quote.ObservedAt) > 5*time.Minute || quote.High < quote.Low || quote.Last < quote.Low || quote.Last > quote.High || quote.Open < quote.Low || quote.Open > quote.High {
		return ErrBrokerStateUnknown
	}
	e.record("risk.intraday_check", "succeeded", "", map[string]any{"position": snapshot.Position, "observed_at": quote.ObservedAt})
	return nil
}

// RecoverPendingForRiskReduction is used only by the independent EOD safety
// process after a primary process crash. It adopts deterministic existing
// entry IDs and may cancel them; it can never create a new order.
func (e *AgentExecutor) RecoverPendingForRiskReduction(ctx context.Context) error {
	if e == nil {
		return ErrInvalidRequest
	}
	clientOrderID := e.config.CycleID + "-entry"
	if !e.config.Broker.KnownOrder(clientOrderID) {
		return nil
	}
	verified, err := verifiedOrderState(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		return err
	}
	if verified.State == "submitted" {
		e.pendingOrderID = clientOrderID
		if err = e.CancelPending(ctx, "end_of_day_safety"); err != nil {
			return err
		}
	} else if verified.State == "filled" {
		e.fillsObserved++
	}
	return nil
}

func (e *AgentExecutor) refreshPending(ctx context.Context) error {
	if e.pendingOrderID == "" {
		return nil
	}
	verified, err := verifiedOrderState(ctx, e.config.Broker, e.pendingOrderID)
	if err != nil {
		return err
	}
	switch verified.State {
	case "submitted":
		return nil
	case "cancelled":
		e.pendingOrderID = ""
		return nil
	case "filled":
		e.pendingOrderID = ""
		e.fillsObserved++
		return e.config.Journal.Record(ctx, "agent_entry_fill_observed", orderEvidence(verified), e.now())
	default:
		return ErrBrokerStateUnknown
	}
}

func (e *AgentExecutor) LossExceeded(ctx context.Context, maximumLossTWD float64) (bool, error) {
	if e == nil || maximumLossTWD != e.config.MaximumPlannedLossTWD {
		return false, ErrInvalidRequest
	}
	e.record("risk.protective_stop_check", "started", "", nil)
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) {
		e.record("risk.protective_stop_check", "failed", "broker_snapshot_invalid", nil)
		return false, ErrBrokerStateUnknown
	}
	threshold := e.protectiveMarketLossTWD
	if threshold <= 0 || threshold > maximumLossTWD-e.config.RoundTripCostsTWD {
		threshold = maximumLossTWD - e.config.RoundTripCostsTWD
	}
	exceeded := snapshot.Position != 0 && snapshot.DailyUnrealizedPNLTWD <= -threshold
	details := e.snapshotDetails(snapshot)
	details["loss_exceeded"] = exceeded
	details["threshold_twd"] = threshold
	e.record("risk.protective_stop_check", "succeeded", "", details)
	return exceeded, nil
}

// AdoptForRiskReducingClose restores only enough validated state to close an
// already-existing simulation position after the primary session process has
// stopped. It cannot submit an opening order.
func (e *AgentExecutor) AdoptForRiskReducingClose(ctx context.Context, decision agentpaper.Decision) error {
	if e == nil || decision.Strategy.ID == "" || decision.Strategy.Version == "" || !e.acceptsStage(decision.Strategy.Stage) || decision.Limits.MaximumContracts != 1 || decision.Limits.MaximumPlannedLossTWD != e.config.MaximumPlannedLossTWD || !decision.Simulation || decision.LiveEffect != "none" {
		return ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) || snapshot.Position == 0 {
		return fmt.Errorf("%w: no verified position to adopt", ErrBrokerStateUnknown)
	}
	if snapshot.Position > 0 && decision.Side != agentpaper.SideBuy || snapshot.Position < 0 && decision.Side != agentpaper.SideSell {
		return fmt.Errorf("%w: risk-reducing side does not match verified position", ErrBrokerStateUnknown)
	}
	copy := decision
	e.current = &copy
	e.reference = 0
	return e.config.Journal.Record(ctx, "agent_position_adopted_for_risk_reducing_close", map[string]any{"strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now())
}

func (e *AgentExecutor) Reconcile(ctx context.Context) (bool, error) {
	if e == nil {
		return false, ErrInvalidRequest
	}
	e.record("broker.final_reconcile", "started", "", nil)
	snapshot, err := retryBrokerSnapshot(ctx, func() (AccountSnapshot, error) {
		return e.config.Broker.Snapshot(ctx, e.config.CycleID)
	}, func(value AccountSnapshot) bool { return validSnapshot(value, e.now()) })
	if err != nil {
		e.record("broker.final_reconcile", "failed", "broker_snapshot_invalid", nil)
		return false, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) {
		e.record("broker.final_reconcile", "failed", "broker_snapshot_invalid", nil)
		return false, ErrBrokerStateUnknown
	}
	flat := snapshot.Position == 0
	if !flat {
		e.record("broker.final_reconcile", "failed", "final_position_not_flat", map[string]any{"position": snapshot.Position})
		return false, nil
	}
	e.record("broker.final_reconcile", "succeeded", "", map[string]any{"position": 0})
	return true, nil
}

func (e *AgentExecutor) riskRequest(decision agentpaper.Decision) (Request, error) {
	raw, err := json.Marshal(decision)
	if err != nil {
		return Request{}, err
	}
	digest := sha256.Sum256(raw)
	plannedLoss := decision.Signal.ProtectiveStopDistancePoints*10 + e.config.RoundTripCostsTWD
	return Request{CycleID: e.config.CycleID, TaskID: e.config.TaskID, At: e.now(), CloseAt: e.now().Add(time.Hour), StrategyID: decision.Strategy.ID, StrategyVersion: decision.Strategy.Version, StrategyStatus: decision.Strategy.Stage, Contract: "TMFR1", Side: Side(decision.Side), Quantity: 1, ProtectiveStopLossTWD: plannedLoss, MaximumPlannedLossTWD: decision.Limits.MaximumPlannedLossTWD, RoundTripCostsTWD: e.config.RoundTripCostsTWD, AssessmentSHA256: hex.EncodeToString(digest[:])}, nil
}

func (e *AgentExecutor) now() time.Time { return e.config.Now().In(agentTaipei()) }

func (e *AgentExecutor) snapshotDetails(snapshot AccountSnapshot) map[string]any {
	details := map[string]any{
		"position":               snapshot.Position,
		"verified":               snapshot.Verified,
		"as_of":                  snapshot.AsOf,
		"daily_realized_pnl_twd": snapshot.DailyRealizedPNLTWD,
		"unrealized_pnl_twd":     snapshot.DailyUnrealizedPNLTWD,
	}
	if snapshot.PositionProduct != "" {
		details["product"] = snapshot.PositionProduct
	}
	if snapshot.PositionContract != "" {
		details["contract"] = snapshot.PositionContract
	}
	if snapshot.AverageEntryPriceTWD > 0 {
		details["entry_price_twd"] = snapshot.AverageEntryPriceTWD
	}
	if snapshot.MarkPriceTWD > 0 {
		details["mark_price_twd"] = snapshot.MarkPriceTWD
	}
	if e.protectiveStopPriceTWD > 0 && snapshot.Position != 0 {
		details["stop_price_twd"] = e.protectiveStopPriceTWD
	}
	return details
}

func orderEvidence(status OrderStatus) map[string]any {
	details := map[string]any{"client_order_id": status.ClientOrderID, "state": status.State, "external_verified": status.ExternalVerified, "request_sha256": status.RequestSHA256, "last_event_sha256": status.LastEventSHA256}
	addFillEvidence(details, status)
	return details
}

func addFillEvidence(details map[string]any, status OrderStatus) {
	if status.ExternalVerified && status.Filled && status.FillPriceTWD > 0 && status.FilledQuantity == 1 {
		details["fill_price_twd"] = status.FillPriceTWD
		details["filled_quantity"] = status.FilledQuantity
	}
}
