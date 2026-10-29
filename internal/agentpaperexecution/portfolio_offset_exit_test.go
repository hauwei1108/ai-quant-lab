package agentpaperexecution

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// offsetPairFixture holds strategy a long and strategy b short in the same
// contract, so the account is flat. a's stop is triggered at 44,600.
func offsetPairFixture(t *testing.T, equity float64, snapshots ...map[string]int) (*PortfolioRuntime, *portfolioStoreFixture, *portfolioBrokerFixture, PortfolioRiskPoll) {
	t.Helper()
	at := time.Date(2026, 9, 23, 10, 0, 0, 0, taipei())
	contract := "TMF202610"
	long := portfolioHeldPosition("a-position", multidaypaper.DayLane, "a", contract, 4_000, at.Add(-time.Hour), 1)
	short := portfolioHeldPosition("b-position", multidaypaper.DayLane, "b", contract, 4_000, at.Add(-time.Hour), 1)
	short.Risk.Side, short.StopPricePoints, short.EntryOrderID = multidaypaper.Short, 45_392, ""
	long.EntryOrderID, long.VirtualEntry, short.VirtualEntry = "", true, true
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{long, short}, AccountHighWaterTWD: 320_000}}}
	broker := &portfolioBrokerFixture{status: filledPortfolioOrder("agent-paper-20260923-day-exit-1", at, 44_600)}
	for _, net := range snapshots {
		snapshot := portfolioSnapshot(at, equity, net)
		snapshot.MarkByContract[contract] = 44_600
		snapshot.DailyRealizedPNLTWD = equity - 320_000
		broker.snapshots = append(broker.snapshots, snapshot)
	}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20260923", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	poll := PortfolioRiskPoll{
		Session: multidaypaper.DaySession, TradingDate: "2026-09-23", Calendar: &calendar, OffsetExitByOrder: true,
		CloseByPosition: map[string]PortfolioLaneClose{
			long.Risk.PositionID:  {ClientOrderID: "agent-paper-20260923-day-exit-1", Risk: portfolioCloseRequest(t, long.Risk)},
			short.Risk.PositionID: {ClientOrderID: "agent-paper-20260923-day-exit-2", Risk: portfolioCloseRequest(t, short.Risk)},
		},
	}
	return runtime, store, broker, poll
}

// Owner decision 2026-10-29: when one lot of an offset pair stops, only that
// lot exits; its partner keeps holding under its own rules, so the account
// takes on the partner's exposure by a real one-contract order.
func TestStoppedOffsetLotLeavesAloneAndThePartnerKeepsHolding(t *testing.T) {
	contract := "TMF202610"
	runtime, store, broker, poll := offsetPairFixture(t, 320_000, map[string]int{}, map[string]int{}, map[string]int{contract: -1})
	result, err := runtime.PollRisk(context.Background(), poll)
	if err != nil || len(result.Decision.ExitPositions) != 1 || result.Decision.ExitPositions[0] != "a-position" || result.Runtime.DayLaneFlat || result.Runtime.DayLots != 1 || !broker.submitted {
		t.Fatalf("offset exit: poll=%+v err=%v submitted=%v", result, err, broker.submitted)
	}
	book := store.ledger.State.Book()
	if len(book.Day) != 1 || book.Day[0].PositionID != "b-position" || book.NetByContract()[contract] != -1 {
		t.Fatalf("partner did not keep holding: %+v", book)
	}
	closed := store.ledger.State.ClosedLots
	if len(closed) != 1 || closed[0].StrategyID != "a" || closed[0].Reason != "protective_stop" || closed[0].VirtualExit {
		t.Fatalf("stopped lot record: %+v", closed)
	}
}

// When Risk refuses the extra account contract (here the daily loss already
// blocks new exposure), the stopped lot still leaves at once, together with
// its partner, and no Broker order is sent.
func TestOffsetExitFallsBackToPairCloseWhenRiskRefusesNewExposure(t *testing.T) {
	runtime, store, broker, poll := offsetPairFixture(t, 308_000, map[string]int{}, map[string]int{}, map[string]int{})
	result, err := runtime.PollRisk(context.Background(), poll)
	if err != nil || !result.Runtime.DayLaneFlat || broker.submitted {
		t.Fatalf("fallback: poll=%+v err=%v submitted=%v", result, err, broker.submitted)
	}
	closed := store.ledger.State.ClosedLots
	if len(closed) != 2 || closed[0].Reason != "protective_stop" || closed[1].Reason != "offset_partner_exit" || !closed[0].VirtualExit || !closed[1].VirtualExit {
		t.Fatalf("pair close records: %+v", closed)
	}
}

// Outside the active program (risk-reducing scope) the runtime never asks
// for the extra contract: the pair closes together without an order.
func TestRiskReducingScopeClosesTheOffsetPairTogether(t *testing.T) {
	runtime, store, broker, poll := offsetPairFixture(t, 320_000, map[string]int{}, map[string]int{})
	poll.OffsetExitByOrder = false
	result, err := runtime.PollRisk(context.Background(), poll)
	if err != nil || !result.Runtime.DayLaneFlat || broker.submitted || len(store.ledger.State.ClosedLots) != 2 {
		t.Fatalf("risk-reducing pair close: poll=%+v err=%v submitted=%v closed=%+v", result, err, broker.submitted, store.ledger.State.ClosedLots)
	}
}
