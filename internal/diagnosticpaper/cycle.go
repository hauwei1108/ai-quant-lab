// Package diagnosticpaper owns the one-time, bounded Shioaji simulation
// round trip used to verify the target Agent -> Go Runtime -> Risk -> Broker
// -> reconciliation -> review path. It never exposes Live mode.
package diagnosticpaper

import (
	"context"
	"errors"
	"fmt"
	"math"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

const (
	StateSubmitted       = "submitted"
	StateRiskApproved    = "risk_approved"
	StateEntrySubmitted  = "entry_submitted"
	StateEntryReconciled = "entry_reconciled"
	StateExitSubmitted   = "exit_submitted"
	StateExitReconciled  = "exit_reconciled"
	StateCompleted       = "completed"
	StateFailedClosed    = "failed_closed"
)

var (
	ErrInvalidRequest       = errors.New("diagnostic paper request invalid")
	ErrBrokerStateUnknown   = errors.New("diagnostic paper broker state unknown")
	ErrRiskRejected         = errors.New("diagnostic paper risk rejected")
	ErrFinalPositionNotFlat = errors.New("diagnostic paper final position is not flat")
	sha256Pattern           = regexp.MustCompile(`^[0-9a-f]{64}$`)
)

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
	AssessmentSHA256      string
	ResumeState           string
	ImmediateExit         bool
}

type AccountSnapshot struct {
	Verified              bool
	AsOf                  time.Time
	EquityTWD             float64
	AccountHighWaterTWD   float64
	AvailableMarginTWD    float64
	Position              int
	DailyRealizedPNLTWD   float64
	DailyUnrealizedPNLTWD float64
	ActiveStopConditions  []string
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
	RiskDecision   paperrisk.Decision
}

type OrderStatus struct {
	ClientOrderID    string
	State            string
	Filled           bool
	ExternalVerified bool
	RequestSHA256    string
	LastEventSHA256  string
}

type Result struct {
	CycleID            string `json:"cycle_id"`
	FinalPosition      int    `json:"final_position"`
	Reconciled         bool   `json:"reconciled"`
	ExecutionIntegrity string `json:"execution_integrity"`
	EdgeQualification  string `json:"edge_qualification"`
	ExitReason         string `json:"exit_reason"`
}

type Broker interface {
	ReferencePrice(context.Context, string) (float64, error)
	Snapshot(context.Context, string) (AccountSnapshot, error)
	Submit(context.Context, AuthorizedOrder) (OrderStatus, error)
	Status(context.Context, string) (OrderStatus, error)
	Reconcile(context.Context, string) (OrderStatus, error)
}

type Journal interface {
	Record(context.Context, string, map[string]any, time.Time) error
}

type Clock interface {
	Now() time.Time
	Wait(context.Context, time.Time) error
}

type Cycle struct {
	broker  Broker
	journal Journal
	clock   Clock
}

func New(broker Broker, journal Journal, clock Clock) (*Cycle, error) {
	if broker == nil || journal == nil || clock == nil {
		return nil, ErrInvalidRequest
	}
	return &Cycle{broker: broker, journal: journal, clock: clock}, nil
}

func (c *Cycle) Run(ctx context.Context, request Request) (result Result, runErr error) {
	result = Result{CycleID: request.CycleID, EdgeQualification: "UNKNOWN"}
	if err := validateRequest(request); err != nil {
		return result, err
	}
	defer func() {
		if runErr != nil {
			_ = c.journal.Record(context.WithoutCancel(ctx), StateFailedClosed, map[string]any{"reason": safeReason(runErr)}, c.clock.Now())
		}
	}()
	if c.clock.Now().Before(request.At) {
		if err := c.clock.Wait(ctx, request.At); err != nil {
			return result, err
		}
	}
	if (request.ResumeState == "" || request.ResumeState == StateSubmitted || request.ResumeState == StateRiskApproved) && c.clock.Now().After(request.At.Add(15*time.Minute)) {
		return result, fmt.Errorf("%w: entry window expired", ErrInvalidRequest)
	}

	entryID := request.CycleID + "-entry"
	exitID := request.CycleID + "-exit"
	referencePrice, err := c.broker.ReferencePrice(ctx, request.Contract)
	if err != nil || referencePrice <= 0 {
		return result, fmt.Errorf("%w: instrument reference", ErrBrokerStateUnknown)
	}
	snapshot, err := c.broker.Snapshot(ctx, request.CycleID)
	if err != nil || !validSnapshot(snapshot, c.clock.Now()) {
		return result, fmt.Errorf("%w: initial snapshot", ErrBrokerStateUnknown)
	}
	if request.ResumeState == StateExitSubmitted || request.ResumeState == StateExitReconciled {
		if _, err = verifiedOrder(ctx, c.broker, exitID); err != nil {
			return result, err
		}
		if snapshot.Position != 0 {
			return result, ErrFinalPositionNotFlat
		}
		result.FinalPosition, result.Reconciled, result.ExecutionIntegrity, result.ExitReason = 0, true, "passed", "recovered_exit"
		if request.ResumeState == StateExitSubmitted {
			exitStatus, statusErr := verifiedOrder(ctx, c.broker, exitID)
			if statusErr != nil {
				return result, statusErr
			}
			if err = c.journal.Record(ctx, StateExitReconciled, map[string]any{"client_order_id": exitID, "state": exitStatus.State, "external_verified": exitStatus.ExternalVerified, "request_sha256": exitStatus.RequestSHA256, "last_event_sha256": exitStatus.LastEventSHA256}, c.clock.Now()); err != nil {
				return result, err
			}
		}
		if err = c.journal.Record(ctx, StateCompleted, completionDetails("recovered_exit", 0, 0), c.clock.Now()); err != nil {
			return result, err
		}
		return result, nil
	}
	if request.ResumeState == StateEntryReconciled && snapshot.Position == 0 {
		exitStatus, statusErr := verifiedOrder(ctx, c.broker, exitID)
		if statusErr != nil {
			return result, fmt.Errorf("%w: flat position has no verified exit", ErrBrokerStateUnknown)
		}
		result.FinalPosition, result.Reconciled, result.ExecutionIntegrity, result.ExitReason = 0, true, "passed", "recovered_exit"
		if err = c.journal.Record(ctx, StateExitSubmitted, map[string]any{"client_order_id": exitID, "reason": "recovered_legacy_submission", "submission_result": "externally_verified_before_record"}, c.clock.Now()); err != nil {
			return result, err
		}
		if err = c.journal.Record(ctx, StateExitReconciled, map[string]any{"client_order_id": exitID, "state": exitStatus.State, "external_verified": exitStatus.ExternalVerified, "request_sha256": exitStatus.RequestSHA256, "last_event_sha256": exitStatus.LastEventSHA256}, c.clock.Now()); err != nil {
			return result, err
		}
		if err = c.journal.Record(ctx, StateCompleted, completionDetails("recovered_exit", 0, 0), c.clock.Now()); err != nil {
			return result, err
		}
		return result, nil
	}

	if request.ResumeState == StateEntrySubmitted || request.ResumeState == StateEntryReconciled {
		if _, err = verifiedOrder(ctx, c.broker, entryID); err != nil {
			return result, err
		}
		if snapshot.Position != signedPosition(request.Side) {
			return result, fmt.Errorf("%w: resume position mismatch", ErrBrokerStateUnknown)
		}
	} else {
		if request.ResumeState != "" && request.ResumeState != StateSubmitted && request.ResumeState != StateRiskApproved {
			return result, ErrInvalidRequest
		}
		if snapshot.Position != 0 {
			return result, fmt.Errorf("%w: pre-existing exposure", ErrBrokerStateUnknown)
		}
		decision, riskErr := evaluateRisk(ctx, request, snapshot, Open, request.Side, referencePrice, c.clock.Now())
		if riskErr != nil {
			return result, riskErr
		}
		if err = c.journal.Record(ctx, StateRiskApproved, map[string]any{"reason_code": decision.ReasonCode()}, c.clock.Now()); err != nil {
			return result, err
		}
		order := AuthorizedOrder{ClientOrderID: entryID, CycleID: request.CycleID, Contract: request.Contract, Side: request.Side, PositionEffect: Open, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", RiskDecision: decision}
		if err = c.journal.Record(ctx, StateEntrySubmitted, map[string]any{"client_order_id": entryID, "submission_result": "pending_reconciliation"}, c.clock.Now()); err != nil {
			return result, err
		}
		status, submitErr := c.broker.Submit(ctx, order)
		if submitErr != nil || !validOrderIdentity(status, entryID) {
			if _, err = verifiedOrder(ctx, c.broker, entryID); err != nil {
				return result, fmt.Errorf("%w: entry submit result", ErrBrokerStateUnknown)
			}
		}
		if _, err = verifiedOrder(ctx, c.broker, entryID); err != nil {
			return result, err
		}
	}

	snapshot, err = c.broker.Snapshot(ctx, request.CycleID)
	if err != nil || !validSnapshot(snapshot, c.clock.Now()) || snapshot.Position != signedPosition(request.Side) {
		return result, fmt.Errorf("%w: entry position mismatch", ErrBrokerStateUnknown)
	}
	entryStatus, err := verifiedOrder(ctx, c.broker, entryID)
	if err != nil {
		return result, err
	}
	if err = c.journal.Record(ctx, StateEntryReconciled, map[string]any{"position": snapshot.Position, "client_order_id": entryID, "state": entryStatus.State, "external_verified": entryStatus.ExternalVerified, "request_sha256": entryStatus.RequestSHA256, "last_event_sha256": entryStatus.LastEventSHA256}, c.clock.Now()); err != nil {
		return result, err
	}

	exitReason := "diagnostic_round_trip"
	for !request.ImmediateExit && c.clock.Now().Before(request.CloseAt) {
		exitReason = "session_close"
		next := c.clock.Now().Add(time.Minute)
		if next.After(request.CloseAt) {
			next = request.CloseAt
		}
		if err = c.clock.Wait(ctx, next); err != nil {
			return result, err
		}
		snapshot, err = c.broker.Snapshot(ctx, request.CycleID)
		if err != nil || !validSnapshot(snapshot, c.clock.Now()) || snapshot.Position != signedPosition(request.Side) {
			return result, fmt.Errorf("%w: monitor snapshot", ErrBrokerStateUnknown)
		}
		if -(snapshot.DailyRealizedPNLTWD + snapshot.DailyUnrealizedPNLTWD) >= request.ProtectiveStopLossTWD {
			exitReason = "protective_stop"
			break
		}
	}

	closeSide := opposite(request.Side)
	decision, err := evaluateRisk(ctx, request, snapshot, Close, closeSide, referencePrice, c.clock.Now())
	if err != nil {
		return result, err
	}
	exit := AuthorizedOrder{ClientOrderID: exitID, CycleID: request.CycleID, Contract: request.Contract, Side: closeSide, PositionEffect: Close, Quantity: 1, PriceType: "MKT", TimeInForce: "IOC", RiskDecision: decision}
	if err = c.journal.Record(ctx, StateExitSubmitted, map[string]any{"client_order_id": exitID, "reason": exitReason, "submission_result": "pending_reconciliation"}, c.clock.Now()); err != nil {
		return result, err
	}
	status, submitErr := c.broker.Submit(ctx, exit)
	if submitErr != nil || !validOrderIdentity(status, exitID) {
		if _, err = verifiedOrder(ctx, c.broker, exitID); err != nil {
			return result, fmt.Errorf("%w: exit submit result", ErrBrokerStateUnknown)
		}
	}
	exitStatus, err := verifiedOrder(ctx, c.broker, exitID)
	if err != nil {
		return result, err
	}
	if err = c.journal.Record(ctx, StateExitReconciled, map[string]any{"client_order_id": exitID, "state": exitStatus.State, "external_verified": exitStatus.ExternalVerified, "request_sha256": exitStatus.RequestSHA256, "last_event_sha256": exitStatus.LastEventSHA256}, c.clock.Now()); err != nil {
		return result, err
	}
	final, err := c.broker.Snapshot(ctx, request.CycleID)
	if err != nil || !validSnapshot(final, c.clock.Now()) || final.Position != 0 {
		return result, ErrFinalPositionNotFlat
	}
	result.FinalPosition, result.Reconciled, result.ExecutionIntegrity, result.ExitReason = 0, true, "passed", exitReason
	if err = c.journal.Record(ctx, StateCompleted, completionDetails(exitReason, final.DailyRealizedPNLTWD, final.DailyUnrealizedPNLTWD), c.clock.Now()); err != nil {
		return result, err
	}
	return result, nil
}

func completionDetails(exitReason string, realized, unrealized float64) map[string]any {
	return map[string]any{
		"position": 0, "reconciled": true, "execution_integrity": "passed",
		"edge_qualification": "UNKNOWN", "review_present": true,
		"review_reason_code": "diagnostic_cycle_cannot_qualify_edge", "exit_reason": exitReason,
		"daily_realized_pnl_twd": realized, "daily_unrealized_pnl_twd": unrealized,
	}
}

func evaluateRisk(ctx context.Context, request Request, snapshot AccountSnapshot, effect PositionEffect, side Side, referencePrice float64, at time.Time) (paperrisk.Decision, error) {
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(request.TaskID), Mode: "simulation", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(request.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(request.StrategyVersion), StrategyStatus: paperrisk.TMFStrategyStatus(request.StrategyStatus)}
	evidence, err := paperrisk.NewEvidenceIdentity("agent_assessment", "sqlite://diagnostic-paper/"+request.CycleID+"/assessment", request.AssessmentSHA256)
	if err != nil {
		return paperrisk.Decision{}, ErrInvalidRequest
	}
	order := paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: paperrisk.OrderSide(side), PositionEffect: paperrisk.PositionEffect(effect), PointValueTWD: paperrisk.TMFPointValueTWD, CostsTWD: paperrisk.TMFRoundTripCostsTWD, EstimatedMarginTWD: 31_800}
	if effect == Open {
		distance := (request.ProtectiveStopLossTWD - paperrisk.TMFRoundTripCostsTWD) / paperrisk.TMFPointValueTWD
		order.EntryPriceTWD = referencePrice
		order.ProtectiveStopTWD = referencePrice - distance
		if side == Sell {
			order.ProtectiveStopTWD = referencePrice + distance
		}
		order.PlannedLossTWD = request.ProtectiveStopLossTWD
	}
	riskSnapshot := paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: snapshot.Verified, AsOf: snapshot.AsOf, EquityTWD: snapshot.EquityTWD, AccountHighWaterTWD: snapshot.AccountHighWaterTWD, AvailableMarginTWD: snapshot.AvailableMarginTWD, CurrentTotalContracts: int(math.Abs(float64(snapshot.Position))), DailyRealizedPNLTWD: snapshot.DailyRealizedPNLTWD, DailyUnrealizedPNLTWD: snapshot.DailyUnrealizedPNLTWD, ActiveStopConditions: append([]string(nil), snapshot.ActiveStopConditions...)}
	decision, err := paperrisk.EvaluateTMFPolicy13(ctx, paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: riskSnapshot, Order: order, EvaluatedAt: at, Evidence: evidence})
	if err != nil {
		return decision, err
	}
	if !decision.Allowed() {
		return decision, fmt.Errorf("%w: %s", ErrRiskRejected, decision.ReasonCode())
	}
	return decision, nil
}

func verifiedOrder(ctx context.Context, broker Broker, clientOrderID string) (OrderStatus, error) {
	status, err := broker.Status(ctx, clientOrderID)
	if err != nil || !validFilled(status, clientOrderID) {
		return status, fmt.Errorf("%w: status", ErrBrokerStateUnknown)
	}
	reconciled, err := broker.Reconcile(ctx, clientOrderID)
	if err != nil || !validFilled(reconciled, clientOrderID) {
		return reconciled, fmt.Errorf("%w: reconciliation", ErrBrokerStateUnknown)
	}
	return reconciled, nil
}

func validateRequest(request Request) error {
	if request.CycleID == "" || request.TaskID == "" || request.At.IsZero() || request.CloseAt.IsZero() || !request.CloseAt.After(request.At) || request.At.Location().String() != "Asia/Taipei" || request.CloseAt.Location().String() != "Asia/Taipei" || request.At.Year() != request.CloseAt.Year() || request.At.YearDay() != request.CloseAt.YearDay() || request.At.Hour() != 8 || request.At.Minute() != 45 || request.CloseAt.Hour() != 13 || request.CloseAt.Minute() != 35 || request.Contract != "TMFR1" || (request.Side != Buy && request.Side != Sell) || request.Quantity != 1 || request.ProtectiveStopLossTWD != paperrisk.TMFMaxPlannedLossPerTradeTWD || !sha256Pattern.MatchString(request.AssessmentSHA256) || request.StrategyID == "" || request.StrategyVersion == "" || request.StrategyStatus == "" {
		return ErrInvalidRequest
	}
	return nil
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
func opposite(side Side) Side {
	if side == Buy {
		return Sell
	}
	return Buy
}
func safeReason(err error) string {
	if err == nil {
		return "unknown"
	}
	return err.Error()
}
