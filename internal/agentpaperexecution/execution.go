// Package agentpaperexecution contains the simulation-only Shioaji execution
// adapter. Strategy selection remains in agentpaper; this package can only
// execute a validated, Risk-approved TMF order and reconcile it.
package agentpaperexecution

import (
	"context"
	"errors"
	"fmt"
	"math"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

var (
	ErrInvalidRequest       = errors.New("Agent Paper execution request invalid")
	ErrBrokerStateUnknown   = errors.New("Agent Paper Broker state unknown")
	ErrRiskRejected         = errors.New("Agent Paper Risk rejected")
	ErrFinalPositionNotFlat = errors.New("Agent Paper final position is not flat")
	sha256Pattern           = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

var brokerStateRetryDelay = 20 * time.Second
var brokerStateRetryAttempts = 4
var brokerSnapshotRetryDelay = 20 * time.Second
var brokerSnapshotRetryAttempts = 4

type Side string
type PositionEffect string

const (
	Buy   Side           = "Buy"
	Sell  Side           = "Sell"
	Open  PositionEffect = "Open"
	Close PositionEffect = "Close"
)

type Request struct {
	CycleID               string
	TaskID                string
	At                    time.Time
	CloseAt               time.Time
	StrategyID            string
	StrategyVersion       string
	StrategyStatus        string
	Contract              string
	Side                  Side
	Quantity              int
	ProtectiveStopLossTWD float64
	MaximumPlannedLossTWD float64
	RoundTripCostsTWD     float64
	AssessmentSHA256      string
}

type AccountSnapshot struct {
	SnapshotID            string
	Verified              bool
	AsOf                  time.Time
	EquityTWD             float64
	AccountHighWaterTWD   float64
	AvailableMarginTWD    float64
	BrokerEquityTWD       float64
	BrokerAvailableTWD    float64
	Position              int
	DailyRealizedPNLTWD   float64
	DailyUnrealizedPNLTWD float64
	ActiveStopConditions  []string
	PositionProduct       string
	PositionContract      string
	AverageEntryPriceTWD  float64
	MarkPriceTWD          float64
}

type AuthorizedOrder struct {
	ClientOrderID  string
	CycleID        string
	Contract       string
	Side           Side
	PositionEffect PositionEffect
	Quantity       int
	PriceType      string
	TimeInForce    string
	LimitPrice     float64
	RiskDecision   paperrisk.Decision
}

type OpeningObservation struct {
	Contract      string
	DeliveryMonth string
	ObservedAt    time.Time
	EvaluatedAt   time.Time
	Open          float64
	Close         float64
	Completed     bool
}

type OrderStatus struct {
	ClientOrderID    string
	State            string
	Filled           bool
	ExternalVerified bool
	RequestSHA256    string
	LastEventSHA256  string
	FillPriceTWD     float64
	FilledQuantity   int
}

type Broker interface {
	ReferencePrice(context.Context, string) (float64, error)
	OpeningObservation(context.Context, string, string) (OpeningObservation, error)
	Snapshot(context.Context, string) (AccountSnapshot, error)
	Submit(context.Context, AuthorizedOrder) (OrderStatus, error)
	Status(context.Context, string) (OrderStatus, error)
	Reconcile(context.Context, string) (OrderStatus, error)
	Cancel(context.Context, string) (OrderStatus, error)
	KnownOrder(string) bool
}

type Journal interface {
	Record(context.Context, string, map[string]any, time.Time) error
}

func evaluateRisk(ctx context.Context, request Request, snapshot AccountSnapshot, effect PositionEffect, side Side, referencePrice float64, at time.Time) (paperrisk.Decision, error) {
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(request.TaskID), Mode: "simulation", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(request.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(request.StrategyVersion), StrategyStatus: paperrisk.TMFStrategyStatus(request.StrategyStatus)}
	evidence, err := paperrisk.NewEvidenceIdentity("agent_assessment", "sqlite://agent-paper/"+request.CycleID+"/assessment", request.AssessmentSHA256)
	if err != nil {
		return paperrisk.Decision{}, ErrInvalidRequest
	}
	order := paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSide(side), PositionEffect: paperrisk.PositionEffect(effect), PointValueTWD: paperrisk.TMFPointValueTWD, CostsTWD: request.roundTripCostsTWD(), EstimatedMarginTWD: 31_800}
	if effect == Open {
		order.EntryPriceTWD = referencePrice
		order.ProtectiveStopTWD = protectiveStopPrice(request, side, referencePrice)
		order.PlannedLossTWD = request.ProtectiveStopLossTWD
	}
	riskSnapshot := paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: snapshot.Verified, AsOf: snapshot.AsOf, EquityTWD: snapshot.EquityTWD, AccountHighWaterTWD: snapshot.AccountHighWaterTWD, AvailableMarginTWD: snapshot.AvailableMarginTWD, CurrentTotalContracts: int(math.Abs(float64(snapshot.Position))), DailyRealizedPNLTWD: snapshot.DailyRealizedPNLTWD, DailyUnrealizedPNLTWD: snapshot.DailyUnrealizedPNLTWD, ActiveStopConditions: append([]string(nil), snapshot.ActiveStopConditions...)}
	decision, err := paperrisk.EvaluateTMFPolicy13(ctx, paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: riskSnapshot, Order: order, EvaluatedAt: at, Evidence: evidence, MaximumPlannedLossTWD: request.MaximumPlannedLossTWD})
	if err != nil {
		return decision, err
	}
	if !decision.Allowed() {
		return decision, fmt.Errorf("%w: %s", ErrRiskRejected, decision.ReasonCode())
	}
	return decision, nil
}

func (request Request) roundTripCostsTWD() float64 {
	if request.RoundTripCostsTWD == 0 {
		return paperrisk.TMFRoundTripCostsTWD
	}
	return request.RoundTripCostsTWD
}

func protectiveStopPrice(request Request, side Side, referencePrice float64) float64 {
	distance := (request.ProtectiveStopLossTWD - request.roundTripCostsTWD()) / paperrisk.TMFPointValueTWD
	if side == Sell {
		return referencePrice + distance
	}
	return referencePrice - distance
}

func verifiedOrder(ctx context.Context, broker Broker, clientOrderID string) (OrderStatus, error) {
	status, err := retryBrokerOrderState(ctx, func() (OrderStatus, error) { return broker.Status(ctx, clientOrderID) }, func(value OrderStatus) bool { return validFilled(value, clientOrderID) })
	if err != nil {
		return status, fmt.Errorf("%w: status", ErrBrokerStateUnknown)
	}
	reconciled, err := retryBrokerOrderState(ctx, func() (OrderStatus, error) { return broker.Reconcile(ctx, clientOrderID) }, func(value OrderStatus) bool { return validFilled(value, clientOrderID) })
	if err != nil {
		return reconciled, fmt.Errorf("%w: reconciliation", ErrBrokerStateUnknown)
	}
	return reconciled, nil
}

func verifiedOrderState(ctx context.Context, broker Broker, clientOrderID string) (OrderStatus, error) {
	status, err := retryBrokerOrderState(ctx, func() (OrderStatus, error) { return broker.Status(ctx, clientOrderID) }, func(value OrderStatus) bool { return validOrderIdentity(value, clientOrderID) })
	if err != nil {
		return status, errors.Join(ErrBrokerStateUnknown, err)
	}
	reconciled, err := retryBrokerOrderState(ctx, func() (OrderStatus, error) { return broker.Reconcile(ctx, clientOrderID) }, func(value OrderStatus) bool {
		return validOrderIdentity(value, clientOrderID) && value.ExternalVerified
	})
	if err != nil {
		return reconciled, errors.Join(ErrBrokerStateUnknown, err)
	}
	if reconciled.State != "submitted" && reconciled.State != "filled" && reconciled.State != "cancelled" {
		return reconciled, fmt.Errorf("%w: unsafe order state", ErrBrokerStateUnknown)
	}
	return reconciled, nil
}

func retryBrokerOrderState(ctx context.Context, operation func() (OrderStatus, error), valid func(OrderStatus) bool) (OrderStatus, error) {
	var status OrderStatus
	var err error
	for attempt := 1; attempt <= brokerSnapshotRetryAttempts; attempt++ {
		status, err = operation()
		if err == nil && valid(status) {
			return status, nil
		}
		if err == nil {
			err = ErrBrokerStateUnknown
		}
		if attempt == brokerSnapshotRetryAttempts {
			break
		}
		timer := time.NewTimer(brokerStateRetryDelay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return status, ctx.Err()
		case <-timer.C:
		}
	}
	return status, err
}

func retryBrokerSnapshot(ctx context.Context, operation func() (AccountSnapshot, error), valid func(AccountSnapshot) bool) (AccountSnapshot, error) {
	var snapshot AccountSnapshot
	var err error
	for attempt := 1; attempt <= brokerStateRetryAttempts; attempt++ {
		snapshot, err = operation()
		if err == nil && valid(snapshot) {
			return snapshot, nil
		}
		if err == nil {
			err = ErrBrokerStateUnknown
		}
		if attempt == brokerStateRetryAttempts {
			break
		}
		timer := time.NewTimer(brokerSnapshotRetryDelay)
		select {
		case <-ctx.Done():
			timer.Stop()
			return snapshot, ctx.Err()
		case <-timer.C:
		}
	}
	return snapshot, err
}

func validSnapshot(snapshot AccountSnapshot, at time.Time) bool {
	return snapshot.Verified && !snapshot.AsOf.IsZero() && !snapshot.AsOf.After(at) && at.Sub(snapshot.AsOf) <= 15*time.Minute && snapshot.EquityTWD > 0 && snapshot.AccountHighWaterTWD >= paperrisk.TMFCapitalTWD && snapshot.AvailableMarginTWD >= 0 && snapshot.AvailableMarginTWD <= snapshot.EquityTWD && snapshot.Position >= -1 && snapshot.Position <= 1
}
func validOrderIdentity(status OrderStatus, id string) bool { return status.ClientOrderID == id }
func validFilled(status OrderStatus, id string) bool {
	return validOrderIdentity(status, id) && status.Filled && status.ExternalVerified && status.State == "filled"
}
func signedPosition(side Side) int {
	if side == Sell {
		return -1
	}
	return 1
}
