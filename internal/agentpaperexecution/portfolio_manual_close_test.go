package agentpaperexecution

import (
	"context"
	"fmt"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

type manualCloseBroker struct {
	recordingBroker
	snapshotCount              int
	at                         time.Time
	net                        int
	unknown, delay, cancelFill bool
	prepared                   map[string]AuthorizedOrder
	states                     map[string]OrderStatus
	submissions, cancels       int
}

func (b *manualCloseBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	if b.unknown {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	net := map[string]int{}
	if b.net != 0 {
		net["TMF202610"] = b.net
	}
	b.snapshotCount++
	value := portfolioSnapshot(b.at, 370000, net)
	value.SnapshotID = fmt.Sprintf("manual-snapshot-%d", b.snapshotCount)
	return value, nil
}
func (b *manualCloseBroker) SnapshotForNewRisk(ctx context.Context, id string) (AccountSnapshot, error) {
	return b.Snapshot(ctx, id)
}
func (b *manualCloseBroker) KnownOrder(id string) bool { _, ok := b.states[id]; return ok }
func (b *manualCloseBroker) PrepareOrder(order AuthorizedOrder) (PreparedOrder, error) {
	b.prepared[order.ClientOrderID] = order
	return PreparedOrder{ClientOrderID: order.ClientOrderID, AuthorizationSHA256: strings.Repeat("9", 64)}, nil
}
func (b *manualCloseBroker) SubmitPrepared(_ context.Context, order PreparedOrder) (OrderStatus, error) {
	b.submissions++
	state := OrderStatus{ClientOrderID: order.ClientOrderID, State: "submitted", ExternalVerified: true, RequestSHA256: strings.Repeat("e", 64), LastEventSHA256: strings.Repeat("f", 64)}
	b.states[order.ClientOrderID] = state
	if !b.delay {
		b.fill(order.ClientOrderID)
	}
	return b.states[order.ClientOrderID], nil
}
func (b *manualCloseBroker) fill(id string) {
	order := b.prepared[id]
	if order.Side == Buy {
		b.net++
	} else {
		b.net--
	}
	b.states[id] = filledPortfolioOrder(id, b.at, 45000)
}
func (b *manualCloseBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	state, ok := b.states[id]
	if !ok {
		return OrderStatus{}, ErrBrokerStateUnknown
	}
	return state, nil
}
func (b *manualCloseBroker) Reconcile(ctx context.Context, id string) (OrderStatus, error) {
	return b.Status(ctx, id)
}
func (b *manualCloseBroker) Cancel(ctx context.Context, id string) (OrderStatus, error) {
	b.cancels++
	state, err := b.Status(ctx, id)
	if err != nil {
		return state, err
	}
	if state.State == "submitted" {
		if b.cancelFill {
			b.fill(id)
		} else {
			state.State = "cancelled"
			b.states[id] = state
		}
	}
	return b.Status(ctx, id)
}
func (b *manualCloseBroker) DiscardPrepared(PreparedOrder) error { return nil }

func newManualCloseFixture(t *testing.T, lanes ...multidaypaper.Lane) (*PortfolioRuntime, *portfolioStoreFixture, *manualCloseBroker, PortfolioManualClose) {
	t.Helper()
	at := time.Date(2026, 10, 13, 12, 0, 0, 0, taipei())
	state := multidaypaper.Ledger{AccountHighWaterTWD: 370000}
	for _, lane := range lanes {
		loss, days := int64(4000), 1
		if lane == multidaypaper.MultiDayLane {
			loss, days = 6000, 20
		}
		state.Positions = append(state.Positions, portfolioHeldPosition(string(lane), lane, string(lane), "TMF202610", loss, at.Add(-time.Hour), days))
	}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 1, State: state}}
	broker := &manualCloseBroker{at: at, net: len(lanes), prepared: map[string]AuthorizedOrder{}, states: map[string]OrderStatus{}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "release", CycleID: "agent-paper-20261013", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return broker.at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, err := NewPortfolioRuntime(caller)
	if err != nil {
		t.Fatal(err)
	}
	input := PortfolioManualClose{OwnsTask: func(task string) bool {
		return task == "day-task" || task == "multi_day-task" || task == "portfolio-task"
	}, CloseFor: func(held multidaypaper.Position) (PortfolioLaneClose, error) {
		request := portfolioCloseRequest(t, held)
		if held.StrategyID == "strategy" {
			request.Risk.Context.TaskID = "portfolio-task"
			request.Risk.Proposal.TaskID = "portfolio-task"
		}
		return PortfolioLaneClose{ClientOrderID: "agent-paper-20261013-" + map[multidaypaper.Lane]string{multidaypaper.DayLane: "day-exit-1", multidaypaper.MultiDayLane: "multi-day-exit-1"}[held.Lane], Risk: request}, nil
	}}
	return runtime, store, broker, input
}

func TestPortfolioManualCloseClosesBothLanesWithoutAgingSession(t *testing.T) {
	r, store, broker, input := newManualCloseFixture(t, multidaypaper.DayLane, multidaypaper.MultiDayLane)
	result, err := r.CloseAll(context.Background(), input)
	if err != nil || result.State != "portfolio_flat" || !result.DayLaneFlat || result.MultiDayHeld || result.PendingOrder || broker.net != 0 || broker.submissions != 2 || store.ledger.State.LastCountedTradingDate != "" {
		t.Fatalf("incomplete manual close: %+v %v ledger=%+v", result, err, store.ledger)
	}
	for _, order := range broker.prepared {
		if order.PositionEffect != Close || order.Quantity != 1 {
			t.Fatal("manual close created entry authority")
		}
	}
	result, err = r.CloseAll(context.Background(), input)
	if err != nil || broker.submissions != 2 || result.PendingOrder {
		t.Fatal("repeated manual close resubmitted", result, err)
	}
}
func TestPortfolioManualCloseReconcilesPendingEntryFillBeforeClosing(t *testing.T) {
	r, store, broker, input := newManualCloseFixture(t)
	store.ledger.State.AccountHighWaterTWD = 0
	broker.delay = true
	opened, err := r.caller.Execute(context.Background(), "agent-paper-20261013-day-entry-1", "", portfolioOpenRequest(t, "TMF202610"))
	if err != nil || opened.Ledger.Pending == nil {
		t.Fatal("pending fixture", opened, err)
	}
	broker.delay = false
	broker.cancelFill = true
	result, err := r.CloseAll(context.Background(), input)
	if err != nil || result.PendingOrder || result.MultiDayHeld || !result.DayLaneFlat || broker.net != 0 || broker.submissions != 2 || broker.cancels != 1 || store.ledger.Pending != nil {
		t.Fatal("cancel/fill race was not reconciled", result, err)
	}
}
func TestPortfolioManualCloseKeepsLateClosePendingUntilConfirmed(t *testing.T) {
	r, store, broker, input := newManualCloseFixture(t, multidaypaper.MultiDayLane)
	broker.delay = true
	result, err := r.CloseAll(context.Background(), input)
	if err == nil || !result.PendingOrder || !result.MultiDayHeld || store.ledger.Pending == nil || broker.submissions != 1 {
		t.Fatal("unfilled close claimed zero", result, err)
	}
	broker.fill(store.ledger.Pending.ClientOrderID)
	broker.delay = false
	result, err = r.CloseAll(context.Background(), input)
	if err != nil || result.MultiDayHeld || result.PendingOrder || broker.submissions != 1 || broker.net != 0 {
		t.Fatal("late fill caused another close", result, err)
	}
}
func TestPortfolioManualCloseRejectsUnknownForeignAndOpeningRequests(t *testing.T) {
	for _, scenario := range []string{"unknown_broker", "foreign_task", "open_request"} {
		t.Run(scenario, func(t *testing.T) {
			r, store, broker, input := newManualCloseFixture(t, multidaypaper.MultiDayLane)
			switch scenario {
			case "unknown_broker":
				broker.unknown = true
			case "foreign_task":
				store.ledger.Pending = &opsruntime.PortfolioOrderIntent{ClientOrderID: "foreign-entry", TaskID: "foreign", PositionEffect: "Open"}
			case "open_request":
				input.CloseFor = func(held multidaypaper.Position) (PortfolioLaneClose, error) {
					request := portfolioCloseRequest(t, held)
					request.Risk.Order.PositionEffect = paperrisk.PositionEffectOpen
					return PortfolioLaneClose{ClientOrderID: "attempt-entry", Risk: request}, nil
				}
			}
			result, err := r.CloseAll(context.Background(), input)
			if err == nil || !result.MultiDayHeld || broker.submissions != 0 || broker.cancels != 0 || len(store.ledger.State.Book().MultiDay) == 0 {
				t.Fatal("unknown/foreign ownership changed", scenario, err)
			}
		})
	}
}
