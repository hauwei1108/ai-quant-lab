package agentpaperexecution

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// A strategy's own exit (D1 at 13:40) retires only its lot. As one side of an
// offset pair it leaves by its own order, so the partner keeps holding.
func TestCloseDayLotRetiresAnOffsetLotByItsOwnOrder(t *testing.T) {
	contract := "TMF202610"
	runtime, store, broker, poll := offsetPairFixture(t, 320_000, map[string]int{}, map[string]int{}, map[string]int{contract: -1})
	result, err := runtime.CloseDayLot(context.Background(), PortfolioDayLotClose{PositionID: "a-position", Reason: "strategy_exit", Closes: poll.CloseByPosition, OffsetExitByOrder: true})
	if err != nil || result.State != "strategy_closed" || !broker.submitted {
		t.Fatalf("own exit: result=%+v err=%v submitted=%v", result, err, broker.submitted)
	}
	book := store.ledger.State.Book()
	if len(book.Day) != 1 || book.Day[0].PositionID != "b-position" || book.NetByContract()[contract] != -1 {
		t.Fatalf("partner did not keep holding: %+v", book)
	}
	closed := store.ledger.State.ClosedLots
	if len(closed) != 1 || closed[0].StrategyID != "a" || closed[0].Reason != "strategy_exit" || closed[0].VirtualExit {
		t.Fatalf("closed lot: %+v", closed)
	}
}

// When Risk refuses the extra contract, or the scope is risk reducing, the
// lot leaves virtually with its partner and no order is sent.
func TestCloseDayLotFallsBackToVirtualPairClose(t *testing.T) {
	for name, tc := range map[string]struct {
		equity  float64
		byOrder bool
	}{"risk_refuses": {308_000, true}, "risk_reducing_scope": {320_000, false}} {
		t.Run(name, func(t *testing.T) {
			runtime, store, broker, poll := offsetPairFixture(t, tc.equity, map[string]int{}, map[string]int{}, map[string]int{})
			result, err := runtime.CloseDayLot(context.Background(), PortfolioDayLotClose{PositionID: "a-position", Reason: "strategy_exit", Closes: poll.CloseByPosition, OffsetExitByOrder: tc.byOrder})
			if err != nil || result.State != "strategy_closed" || broker.submitted {
				t.Fatalf("pair close: result=%+v err=%v submitted=%v", result, err, broker.submitted)
			}
			closed := store.ledger.State.ClosedLots
			if len(closed) != 2 || closed[0].Reason != "strategy_exit" || closed[1].Reason != "offset_partner_exit" || !closed[0].VirtualExit || !closed[1].VirtualExit {
				t.Fatalf("pair records: %+v", closed)
			}
		})
	}
}

// A pending order is left to Status and Reconcile: no cancel, no order.
func TestCloseDayLotRefusesWhileAnOrderIsPending(t *testing.T) {
	runtime, store, broker, poll := offsetPairFixture(t, 320_000, map[string]int{})
	store.ledger.Pending = &opsruntime.PortfolioOrderIntent{}
	result, err := runtime.CloseDayLot(context.Background(), PortfolioDayLotClose{PositionID: "a-position", Reason: "strategy_exit", Closes: poll.CloseByPosition})
	if !errors.Is(err, opsruntime.ErrConflict) || result.State != "recovery_required" || broker.submitted {
		t.Fatalf("pending: result=%+v err=%v submitted=%v", result, err, broker.submitted)
	}
}

func TestCloseDayLotRejectsMalformedRequestsAndAnswersNotHeld(t *testing.T) {
	runtime, _, broker, poll := offsetPairFixture(t, 320_000, map[string]int{})
	for _, bad := range []PortfolioDayLotClose{{Reason: "strategy_exit"}, {PositionID: "a-position", Reason: "session_end"}} {
		if _, err := runtime.CloseDayLot(context.Background(), bad); !errors.Is(err, ErrInvalidRequest) {
			t.Fatalf("%+v: err=%v", bad, err)
		}
	}
	result, err := runtime.CloseDayLot(context.Background(), PortfolioDayLotClose{PositionID: "missing", Reason: "strategy_exit", Closes: poll.CloseByPosition})
	if err != nil || result.State != "not_held" || broker.submitted {
		t.Fatalf("not held: result=%+v err=%v submitted=%v", result, err, broker.submitted)
	}
}
