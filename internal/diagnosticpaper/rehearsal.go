package diagnosticpaper

import (
	"context"
	"errors"
	"fmt"
	"time"
)

// RehearsalResult is the public, side-effect-free proof produced before every
// real diagnostic attempt. It exercises Risk, order construction,
// reconciliation, and flattening with in-memory data only.
type RehearsalResult struct {
	Status        string   `json:"status"`
	CycleID       string   `json:"cycle_id"`
	MockData      bool     `json:"mock_data"`
	BrokerEffect  string   `json:"broker_effect"`
	Actions       []string `json:"actions"`
	FinalPosition int      `json:"final_position"`
	Reconciled    bool     `json:"reconciled"`
	LiveEffect    string   `json:"live_effect"`
}

func Rehearse(ctx context.Context, cycleID string) (RehearsalResult, error) {
	date, err := cycleDate(cycleID)
	if err != nil {
		return RehearsalResult{}, err
	}
	location := time.FixedZone("Asia/Taipei", 8*60*60)
	entry := time.Date(date.Year(), date.Month(), date.Day(), 8, 45, 0, 0, location)
	clock := &rehearsalClock{at: entry}
	broker := &rehearsalBroker{clock: clock, statuses: map[string]OrderStatus{}}
	journal := &rehearsalJournal{}
	cycle, err := New(broker, journal, clock)
	if err != nil {
		return RehearsalResult{}, err
	}
	request, err := fixedDiagnosticRequest(cycleID, "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", "")
	if err != nil {
		return RehearsalResult{}, err
	}
	result, err := cycle.Run(ctx, request)
	if err != nil {
		return RehearsalResult{}, err
	}
	return RehearsalResult{
		Status: "passed", CycleID: cycleID, MockData: true, BrokerEffect: "none",
		Actions: append([]string(nil), broker.actions...), FinalPosition: result.FinalPosition,
		Reconciled: result.Reconciled, LiveEffect: "none",
	}, nil
}

func cycleDate(cycleID string) (time.Time, error) {
	if len(cycleID) != len("diagnostic-20060102") || cycleID[:11] != "diagnostic-" {
		return time.Time{}, ErrInvalidRequest
	}
	date, err := time.Parse("20060102", cycleID[11:])
	if err != nil {
		return time.Time{}, ErrInvalidRequest
	}
	return date, nil
}

type rehearsalClock struct{ at time.Time }

func (c *rehearsalClock) Now() time.Time { return c.at }
func (c *rehearsalClock) Wait(ctx context.Context, until time.Time) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	c.at = until
	return nil
}

type rehearsalBroker struct {
	clock    *rehearsalClock
	position int
	actions  []string
	statuses map[string]OrderStatus
}

func (b *rehearsalBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 10_000, nil
}
func (b *rehearsalBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	return AccountSnapshot{
		Verified: true, AsOf: b.clock.Now(), EquityTWD: 200_000,
		AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000,
		Position: b.position,
	}, nil
}
func (b *rehearsalBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	switch {
	case order.Side == Buy && order.PositionEffect == Open && b.position == 0:
		b.position = 1
	case order.Side == Sell && order.PositionEffect == Close && b.position == 1:
		b.position = 0
	default:
		return OrderStatus{}, ErrInvalidRequest
	}
	b.actions = append(b.actions, fmt.Sprintf("%s %s", order.Side, order.PositionEffect))
	status := OrderStatus{ClientOrderID: order.ClientOrderID, State: "filled", Filled: true, ExternalVerified: true}
	b.statuses[order.ClientOrderID] = status
	return status, nil
}
func (b *rehearsalBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	status, ok := b.statuses[id]
	if !ok {
		return OrderStatus{}, errors.New("mock order missing")
	}
	return status, nil
}
func (b *rehearsalBroker) Reconcile(ctx context.Context, id string) (OrderStatus, error) {
	return b.Status(ctx, id)
}

type rehearsalJournal struct{}

func (*rehearsalJournal) Record(context.Context, string, map[string]any, time.Time) error { return nil }
