package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

type AgentExecutorConfig struct {
	CycleID string
	TaskID  string
	Broker  Broker
	Journal Journal
	Now     func() time.Time
}

// AgentExecutor adapts the strategy-neutral Session controller to the existing
// Risk and simulation-only Broker Tool boundary.
type AgentExecutor struct {
	config                  AgentExecutorConfig
	current                 *agentpaper.Decision
	openCount               int
	reference               float64
	lastOrderID             string
	pendingOrderID          string
	fillsObserved           int
	protectiveMarketLossTWD float64
}

func NewAgentExecutor(config AgentExecutorConfig) (*AgentExecutor, error) {
	if config.CycleID == "" || config.TaskID == "" || config.Broker == nil || config.Journal == nil {
		return nil, ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	return &AgentExecutor{config: config}, nil
}

func (e *AgentExecutor) Open(ctx context.Context, decision agentpaper.Decision) (int, error) {
	if e == nil || decision.Action != agentpaper.ActionEnter && decision.Action != agentpaper.ActionSwitch || decision.Strategy.ID == "" || decision.Strategy.Version == "" || decision.Strategy.Stage != "experimental_paper" && decision.Strategy.Stage != "paper" || decision.Limits.MaximumContracts != 1 || decision.Limits.MaximumPlannedLossTWD != 4000 || !decision.Simulation || decision.LiveEffect != "none" {
		return 0, ErrInvalidRequest
	}
	observation, err := e.config.Broker.OpeningObservation(ctx, "TMFR1", decision.TradingDate)
	if err != nil {
		return 0, fmt.Errorf("%w: completed 08:46 observation", ErrBrokerStateUnknown)
	}
	expectedObservation, parseErr := time.ParseInLocation("2006-01-02 15:04", decision.TradingDate+" 08:46", agentTaipei())
	if parseErr != nil || observation.Contract != "TMFR1" || !observation.Completed || !observation.ObservedAt.Equal(expectedObservation) || observation.EvaluatedAt.Before(expectedObservation.Add(time.Minute)) || !observation.EvaluatedAt.Before(expectedObservation.Add(2*time.Minute)) || observation.EvaluatedAt.After(e.now().Add(5*time.Second)) || observation.Open <= 0 || observation.Close <= 0 {
		return 0, fmt.Errorf("%w: completed 08:46 observation identity", ErrBrokerStateUnknown)
	}
	direction := 1
	if decision.Side == agentpaper.SideSell {
		direction = -1
	}
	guard := decision.Signal.OpeningGapGuard
	guarded := traderuntime.ApplyOpeningGapGuards([]traderuntime.StrategySignal{{StrategyID: decision.Strategy.ID, StrategyVersion: decision.Strategy.Version, Direction: direction, RawSignal: decision.Signal.RawSignal, EffectiveSignal: decision.Signal.EffectiveSignal, OpeningGapGuard: &traderuntime.OpeningGapGuard{ExecutionDate: guard.ExecutionDate, Contract: guard.Contract, PriorClose: guard.PriorClose, MaximumDirectionalGapReturn: guard.MaximumDirectionalGapReturn}}}, traderuntime.OpeningObservation{Contract: observation.DeliveryMonth, ObservedAt: observation.ObservedAt, Open: observation.Open, Completed: observation.Completed, EvaluatedAt: observation.EvaluatedAt})
	if len(guarded) != 1 || guarded[0].Direction == 0 {
		reason := "opening_gap_guard_failed"
		if len(guarded) == 1 && guarded[0].EntryGuardResult != nil {
			reason = guarded[0].EntryGuardResult.ReasonCode
		}
		if recordErr := e.config.Journal.Record(ctx, "agent_entry_reduced_to_cash", map[string]any{"reason_code": reason, "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now()); recordErr != nil {
			return 0, recordErr
		}
		return 0, nil
	}
	e.reference = observation.Close
	e.protectiveMarketLossTWD = decision.Signal.ProtectiveStopDistancePoints * 10
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) || snapshot.Position != 0 {
		return 0, fmt.Errorf("%w: initial snapshot", ErrBrokerStateUnknown)
	}
	request, err := e.riskRequest(decision)
	if err != nil {
		return 0, err
	}
	side := Buy
	if decision.Side == agentpaper.SideSell {
		side = Sell
	}
	riskDecision, err := evaluateRisk(ctx, request, snapshot, Open, side, observation.Close, e.now())
	if err != nil {
		return 0, err
	}
	if err = e.config.Journal.Record(ctx, "agent_risk_approved", map[string]any{"reason_code": riskDecision.ReasonCode(), "strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now()); err != nil {
		return 0, err
	}
	suffix := "entry"
	if e.openCount > 0 {
		suffix = "switch-entry"
	}
	clientOrderID := e.config.CycleID + "-" + suffix
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: side, PositionEffect: Open, Quantity: 1, PriceType: "LMT", TimeInForce: "ROD", LimitPrice: observation.Close, RiskDecision: riskDecision}
	if err = e.config.Journal.Record(ctx, "agent_entry_submitted", map[string]any{"client_order_id": clientOrderID, "submission_result": "pending_reconciliation"}, e.now()); err != nil {
		return 0, err
	}
	status, submitErr := e.config.Broker.Submit(ctx, order)
	if submitErr != nil || !validOrderIdentity(status, clientOrderID) {
		if _, err = verifiedOrderState(ctx, e.config.Broker, clientOrderID); err != nil {
			return 0, fmt.Errorf("%w: entry submit result", ErrBrokerStateUnknown)
		}
	}
	verified, err := verifiedOrderState(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		return 0, err
	}
	if err = e.config.Journal.Record(ctx, "agent_entry_reconciled", orderEvidence(verified), e.now()); err != nil {
		return 0, err
	}
	copy := decision
	e.current = &copy
	e.openCount++
	e.lastOrderID = clientOrderID
	if verified.State == "submitted" {
		e.pendingOrderID = clientOrderID
		return 0, nil
	}
	post, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(post, e.now()) {
		return 0, fmt.Errorf("%w: entry snapshot", ErrBrokerStateUnknown)
	}
	if verified.State == "cancelled" {
		if post.Position != 0 {
			return 0, fmt.Errorf("%w: cancelled entry position mismatch", ErrBrokerStateUnknown)
		}
		return 0, nil
	}
	if verified.State != "filled" || post.Position != signedPosition(side) {
		return 0, fmt.Errorf("%w: entry position mismatch", ErrBrokerStateUnknown)
	}
	e.fillsObserved++
	return 1, nil
}

func (e *AgentExecutor) Close(ctx context.Context, reason string) (int, error) {
	if e == nil || e.current == nil || reason == "" {
		return 0, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		return 0, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) || snapshot.Position == 0 {
		return 0, fmt.Errorf("%w: close snapshot", ErrBrokerStateUnknown)
	}
	request, err := e.riskRequest(*e.current)
	if err != nil {
		return 0, err
	}
	closeSide := Sell
	if snapshot.Position < 0 {
		closeSide = Buy
	}
	riskDecision, err := evaluateRisk(ctx, request, snapshot, Close, closeSide, e.reference, e.now())
	if err != nil {
		return 0, err
	}
	suffix := "exit"
	if e.openCount > 1 {
		suffix = "switch-exit"
	}
	clientOrderID := e.config.CycleID + "-" + suffix
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: closeSide, PositionEffect: Close, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", LimitPrice: 0, RiskDecision: riskDecision}
	if err = e.config.Journal.Record(ctx, "agent_exit_submitted", map[string]any{"client_order_id": clientOrderID, "reason": reason, "submission_result": "pending_reconciliation"}, e.now()); err != nil {
		return 0, err
	}
	status, submitErr := e.config.Broker.Submit(ctx, order)
	if submitErr != nil || !validOrderIdentity(status, clientOrderID) {
		if _, err = verifiedOrder(ctx, e.config.Broker, clientOrderID); err != nil {
			return 0, fmt.Errorf("%w: exit submit result", ErrBrokerStateUnknown)
		}
	}
	verified, err := verifiedOrder(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		return 0, err
	}
	if err = e.config.Journal.Record(ctx, "agent_exit_reconciled", orderEvidence(verified), e.now()); err != nil {
		return 0, err
	}
	post, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		return 0, errors.Join(ErrFinalPositionNotFlat, err)
	}
	if !validSnapshot(post, e.now()) || post.Position != 0 {
		return 0, ErrFinalPositionNotFlat
	}
	e.current = nil
	e.lastOrderID = clientOrderID
	e.fillsObserved++
	return 1, nil
}

func (e *AgentExecutor) HasPosition(ctx context.Context) (bool, error) {
	if e == nil {
		return false, ErrInvalidRequest
	}
	if err := e.refreshPending(ctx); err != nil {
		return false, err
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		return false, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) {
		return false, ErrBrokerStateUnknown
	}
	return snapshot.Position != 0, nil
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

// RecoverPendingForRiskReduction is used only by the independent EOD safety
// process after a primary process crash. It adopts deterministic existing
// entry IDs and may cancel them; it can never create a new order.
func (e *AgentExecutor) RecoverPendingForRiskReduction(ctx context.Context) error {
	if e == nil {
		return ErrInvalidRequest
	}
	for _, suffix := range []string{"entry", "switch-entry"} {
		clientOrderID := e.config.CycleID + "-" + suffix
		if !e.config.Broker.KnownOrder(clientOrderID) {
			continue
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
	if e == nil || maximumLossTWD != 4000 {
		return false, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) {
		return false, ErrBrokerStateUnknown
	}
	threshold := e.protectiveMarketLossTWD
	if threshold <= 0 || threshold > maximumLossTWD-80 {
		threshold = maximumLossTWD - 80
	}
	return snapshot.Position != 0 && snapshot.DailyUnrealizedPNLTWD <= -threshold, nil
}

// AdoptForRiskReducingClose restores only enough validated state to close an
// already-existing simulation position after the primary session process has
// stopped. It cannot submit an opening order.
func (e *AgentExecutor) AdoptForRiskReducingClose(ctx context.Context, decision agentpaper.Decision) error {
	if e == nil || decision.Strategy.ID == "" || decision.Strategy.Version == "" || decision.Strategy.Stage != "experimental_paper" && decision.Strategy.Stage != "paper" || decision.Limits.MaximumContracts != 1 || decision.Limits.MaximumPlannedLossTWD != 4000 || !decision.Simulation || decision.LiveEffect != "none" {
		return ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) || snapshot.Position == 0 {
		return fmt.Errorf("%w: no verified position to adopt", ErrBrokerStateUnknown)
	}
	if snapshot.Position > 0 && decision.Side != agentpaper.SideBuy || snapshot.Position < 0 && decision.Side != agentpaper.SideSell {
		return fmt.Errorf("%w: risk-reducing side does not match verified position", ErrBrokerStateUnknown)
	}
	reference, err := e.config.Broker.ReferencePrice(ctx, "TMFR1")
	if err != nil || reference <= 0 {
		return fmt.Errorf("%w: instrument reference", ErrBrokerStateUnknown)
	}
	copy := decision
	e.current = &copy
	e.reference = reference
	e.openCount = 1
	return e.config.Journal.Record(ctx, "agent_position_adopted_for_risk_reducing_close", map[string]any{"strategy_id": decision.Strategy.ID, "strategy_version": decision.Strategy.Version}, e.now())
}

func (e *AgentExecutor) Reconcile(ctx context.Context) (bool, error) {
	if e == nil {
		return false, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil {
		return false, errors.Join(ErrBrokerStateUnknown, err)
	}
	if !validSnapshot(snapshot, e.now()) {
		return false, ErrBrokerStateUnknown
	}
	return snapshot.Position == 0, nil
}

func (e *AgentExecutor) riskRequest(decision agentpaper.Decision) (Request, error) {
	raw, err := json.Marshal(decision)
	if err != nil {
		return Request{}, err
	}
	digest := sha256.Sum256(raw)
	plannedLoss := decision.Signal.ProtectiveStopDistancePoints*10 + 80
	return Request{CycleID: e.config.CycleID, TaskID: e.config.TaskID, At: e.now(), CloseAt: e.now().Add(time.Hour), StrategyID: decision.Strategy.ID, StrategyVersion: decision.Strategy.Version, StrategyStatus: decision.Strategy.Stage, Contract: "TMFR1", Side: Side(decision.Side), Quantity: 1, ProtectiveStopLossTWD: plannedLoss, AssessmentSHA256: hex.EncodeToString(digest[:])}, nil
}

func (e *AgentExecutor) now() time.Time { return e.config.Now().In(agentTaipei()) }

func orderEvidence(status OrderStatus) map[string]any {
	return map[string]any{"client_order_id": status.ClientOrderID, "state": status.State, "external_verified": status.ExternalVerified, "request_sha256": status.RequestSHA256, "last_event_sha256": status.LastEventSHA256}
}
