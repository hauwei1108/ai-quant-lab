package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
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
	config      AgentExecutorConfig
	current     *agentpaper.Decision
	openCount   int
	reference   float64
	lastOrderID string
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
	reference, err := e.config.Broker.ReferencePrice(ctx, "TMFR1")
	if err != nil || reference <= 0 {
		return 0, fmt.Errorf("%w: instrument reference", ErrBrokerStateUnknown)
	}
	e.reference = reference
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
	riskDecision, err := evaluateRisk(ctx, request, snapshot, Open, side, reference, e.now())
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
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: side, PositionEffect: Open, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", RiskDecision: riskDecision}
	if err = e.config.Journal.Record(ctx, "agent_entry_submitted", map[string]any{"client_order_id": clientOrderID, "submission_result": "pending_reconciliation"}, e.now()); err != nil {
		return 0, err
	}
	status, submitErr := e.config.Broker.Submit(ctx, order)
	if submitErr != nil || !validOrderIdentity(status, clientOrderID) {
		if _, err = verifiedOrder(ctx, e.config.Broker, clientOrderID); err != nil {
			return 0, fmt.Errorf("%w: entry submit result", ErrBrokerStateUnknown)
		}
	}
	verified, err := verifiedOrder(ctx, e.config.Broker, clientOrderID)
	if err != nil {
		return 0, err
	}
	if err = e.config.Journal.Record(ctx, "agent_entry_reconciled", orderEvidence(verified), e.now()); err != nil {
		return 0, err
	}
	post, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(post, e.now()) || post.Position != signedPosition(side) {
		return 0, fmt.Errorf("%w: entry position mismatch", ErrBrokerStateUnknown)
	}
	copy := decision
	e.current = &copy
	e.openCount++
	e.lastOrderID = clientOrderID
	return 1, nil
}

func (e *AgentExecutor) Close(ctx context.Context, reason string) (int, error) {
	if e == nil || e.current == nil || reason == "" {
		return 0, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) || snapshot.Position == 0 {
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
	order := AuthorizedOrder{ClientOrderID: clientOrderID, CycleID: e.config.CycleID, Contract: "TMFR1", Side: closeSide, PositionEffect: Close, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", RiskDecision: riskDecision}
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
	if err != nil || !validSnapshot(post, e.now()) || post.Position != 0 {
		return 0, ErrFinalPositionNotFlat
	}
	e.current = nil
	e.lastOrderID = clientOrderID
	return 1, nil
}

func (e *AgentExecutor) HasPosition(ctx context.Context) (bool, error) {
	if e == nil {
		return false, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) {
		return false, ErrBrokerStateUnknown
	}
	return snapshot.Position != 0, nil
}

func (e *AgentExecutor) LossExceeded(ctx context.Context, maximumLossTWD float64) (bool, error) {
	if e == nil || maximumLossTWD != 4000 {
		return false, ErrInvalidRequest
	}
	snapshot, err := e.config.Broker.Snapshot(ctx, e.config.CycleID)
	if err != nil || !validSnapshot(snapshot, e.now()) {
		return false, ErrBrokerStateUnknown
	}
	return snapshot.Position != 0 && snapshot.DailyUnrealizedPNLTWD <= -maximumLossTWD, nil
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
	if err != nil || !validSnapshot(snapshot, e.now()) {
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
	return Request{CycleID: e.config.CycleID, TaskID: e.config.TaskID, At: e.now(), CloseAt: e.now().Add(time.Hour), StrategyID: decision.Strategy.ID, StrategyVersion: decision.Strategy.Version, StrategyStatus: decision.Strategy.Stage, Contract: "TMFR1", Side: Side(decision.Side), Quantity: 1, ProtectiveStopLossTWD: 4000, AssessmentSHA256: hex.EncodeToString(digest[:])}, nil
}

func (e *AgentExecutor) now() time.Time { return e.config.Now().In(agentTaipei()) }

func orderEvidence(status OrderStatus) map[string]any {
	return map[string]any{"client_order_id": status.ClientOrderID, "state": status.State, "external_verified": status.ExternalVerified, "request_sha256": status.RequestSHA256, "last_event_sha256": status.LastEventSHA256}
}
