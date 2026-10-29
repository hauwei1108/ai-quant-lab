package agentpaperexecution

// The simulated clock, journal and fake-only Broker the native daily session
// tests drive the real executor with.

import (
	"context"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

type nativeClock struct{ at time.Time }

func (c *nativeClock) Now() time.Time                             { return c.at }
func (c *nativeClock) Wait(_ context.Context, at time.Time) error { c.at = at; return nil }

type nativeReview struct{}

func (nativeReview) Decision(context.Context, time.Time) (agentpaper.Decision, error) {
	return agentpaper.Decision{Action: agentpaper.ActionFlatten, Rationale: "QA advice must not change the frozen exit"}, nil
}

type nativeJournal struct{ events []map[string]any }

func (j *nativeJournal) Record(_ context.Context, stage string, details map[string]any, at time.Time) error {
	j.events = append(j.events, map[string]any{"stage": stage, "details": details, "logical_at": at})
	return nil
}

type nativeBroker struct {
	clock       *nativeClock
	date        string
	position    int
	stopAt      time.Time
	stopLoss    float64
	orders      []AuthorizedOrder
	closeAt     time.Time
	failedClose bool
	statuses    map[string]OrderStatus
}

func (b *nativeBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45000, nil
}
func (b *nativeBroker) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	return agentpaper.MarketQuote{Contract: "TMFR1", DeliveryMonth: b.clock.at.Format("200601"), ObservedAt: b.clock.at, Verified: true, Open: 45000, High: 45010, Low: 44990, Last: 45000}, nil
}
func (b *nativeBroker) OpeningObservation(context.Context, string, string) (OpeningObservation, error) {
	return OpeningObservation{Contract: "TMFR1", DeliveryMonth: b.clock.at.Format("200601"), ObservedAt: b.clock.at.Add(-time.Minute), EvaluatedAt: b.clock.at, Open: 45000, Close: 45000, Completed: true}, nil
}
func (b *nativeBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	value := snapshotFixture(b.clock.at, b.position, 0)
	if b.position != 0 && !b.stopAt.IsZero() && !b.clock.at.Before(b.stopAt) {
		value.DailyUnrealizedPNLTWD = -b.stopLoss
	}
	return value, nil
}
func (b *nativeBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.orders = append(b.orders, order)
	if b.statuses == nil {
		b.statuses = map[string]OrderStatus{}
	}
	if order.PositionEffect == Close && b.failedClose {
		b.failedClose = false
		status := verifiedStatus(order.ClientOrderID)
		status.State = "cancelled"
		status.Filled = false
		b.statuses[order.ClientOrderID] = status
		return status, nil
	}
	if order.PositionEffect == Open {
		b.position = 1
		if order.Side == Sell {
			b.position = -1
		}
	} else {
		b.position = 0
		b.closeAt = b.clock.at
	}
	status := verifiedStatus(order.ClientOrderID)
	b.statuses[order.ClientOrderID] = status
	return status, nil
}
func (b *nativeBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	return b.statuses[id], nil
}
func (b *nativeBroker) Reconcile(_ context.Context, id string) (OrderStatus, error) {
	return b.statuses[id], nil
}
func (b *nativeBroker) Cancel(_ context.Context, id string) (OrderStatus, error) {
	return OrderStatus{ClientOrderID: id, State: "cancelled", ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}, nil
}
func (b *nativeBroker) KnownOrder(id string) bool { _, ok := b.statuses[id]; return ok }
func (b *nativeBroker) Cleanup() error            { return nil }

// This binary has no real Broker implementation in its execution path. The Host
// also runs it without network, Broker/Secret mounts or a formal database.
