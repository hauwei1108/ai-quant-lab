package agentpaperexecution

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// A flat account polled every minute must not grow the append-only chain by
// one snapshot per minute: only a changed fact, a raised high-water or the
// heartbeat appends. Every poll still reads the Broker.
func TestPollRiskAppendsSnapshotOnlyWhenAccountChangesOrHeartbeatElapses(t *testing.T) {
	now := time.Date(2026, 10, 21, 10, 0, 0, 0, taipei())
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261021", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	reads := 0
	broker.onSnapshot = func() { reads++ }
	// The verified Paper equity is fixed capital plus ledger P&L, so a flat
	// ledger's equity never moves between polls; the observable account facts
	// that can change while flat are the Broker's active stop conditions.
	poll := func(stops []string, wantRevision uint64, why string) {
		t.Helper()
		snapshot := portfolioSnapshot(now, 250_000, nil)
		snapshot.ActiveStopConditions = stops
		broker.snapshots = []AccountSnapshot{snapshot}
		result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-10-21", Calendar: &calendar})
		if err != nil || result.Decision.Action != "flat" || result.Runtime.Revision != wantRevision || store.ledger.Revision != wantRevision {
			t.Fatalf("%s: result=%+v err=%v ledger revision=%d", why, result, err, store.ledger.Revision)
		}
		if len(broker.snapshots) != 0 {
			t.Fatalf("%s: the poll did not read the Broker", why)
		}
	}
	poll(nil, 8, "first observation records")
	if store.ledger.State.LastVerifiedAccount == nil || !store.ledger.State.LastVerifiedAt.Equal(now) {
		t.Fatalf("recorded observation missing: %+v", store.ledger.State)
	}
	now = now.Add(time.Minute)
	poll(nil, 8, "unchanged account within the heartbeat does not append")
	now = now.Add(time.Minute)
	poll([]string{"daily_loss_limit"}, 9, "a changed account fact appends")
	now = now.Add(time.Minute)
	poll([]string{"daily_loss_limit"}, 9, "unchanged account after the change does not append")
	now = now.Add(multidaypaper.VerifiedSnapshotHeartbeat)
	poll([]string{"daily_loss_limit"}, 10, "heartbeat appends")
	now = now.Add(time.Minute)
	poll(nil, 11, "a cleared account fact appends")
	if reads != 6 {
		t.Fatalf("every poll must read the Broker: reads=%d", reads)
	}
}

func TestEndSessionDayRepeatAnswersFromTheLedgerWithoutTheBroker(t *testing.T) {
	calendar := loadAgentCalendar(t)
	at := time.Date(2026, 9, 23, 13, 45, 0, 0, taipei())
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(at, 250_000, nil)}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	input := PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-09-23", ClosedAt: at, Calendar: &calendar}
	first, err := runtime.EndSession(context.Background(), input)
	if err != nil || first.State != "session_closed" || !first.TradingDayAged || store.ledger.State.LastCountedTradingDate != "2026-09-23" {
		t.Fatalf("first close=%+v err=%v ledger=%+v", first, err, store.ledger)
	}
	recorded := store.ledger.Revision
	if len(broker.snapshots) != 0 {
		t.Fatal("the first close must reconcile with the Broker")
	}
	at = at.Add(time.Minute)
	input.ClosedAt = at
	for minute := 0; minute < 3; minute++ {
		second, err := runtime.EndSession(context.Background(), input)
		if err != nil || second.State != "session_closed" || second.TradingDayAged || second.Revision != recorded || store.ledger.Revision != recorded {
			t.Fatalf("repeated close appended or changed state: %+v err=%v revision=%d", second, err, store.ledger.Revision)
		}
		at = at.Add(time.Minute)
		input.ClosedAt = at
	}
	if !SessionAlreadyClosed(store.ledger, input) {
		t.Fatal("recorded day close must be reported as already closed")
	}
	if SessionAlreadyClosed(store.ledger, PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-09-24", ClosedAt: time.Date(2026, 9, 24, 13, 45, 0, 0, taipei()), Calendar: &calendar}) {
		t.Fatal("the next trading date is not already closed")
	}
}

// The night finalize retry keeps its contract: every 04:55-04:59 wake performs
// a fresh flat reconciliation (the night observation retains the first close).
func TestEndSessionNightRepeatStillReconcilesFreshly(t *testing.T) {
	calendar := loadAgentCalendar(t)
	exchangeDate := time.Date(2026, 9, 21, 0, 0, 0, 0, taipei())
	window, err := calendar.Window(exchangeDate, "night")
	if err != nil {
		t.Fatal(err)
	}
	closedAt := window.CloseAt.Add(-5 * time.Minute)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{AccountHighWaterTWD: 250_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(closedAt, 250_000, nil)}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "portfolio-cycle", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return closedAt }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	input := PortfolioSessionClose{Session: multidaypaper.NightSession, TradingDate: "2026-09-21", ClosedAt: closedAt, Calendar: &calendar}
	if _, err = runtime.EndSession(context.Background(), input); err != nil || store.ledger.Revision != 5 {
		t.Fatalf("first night close err=%v revision=%d", err, store.ledger.Revision)
	}
	closedAt = closedAt.Add(time.Minute)
	input.ClosedAt = closedAt
	if SessionAlreadyClosed(store.ledger, input) {
		t.Fatal("a night session is never answered from the ledger")
	}
	if _, err = runtime.EndSession(context.Background(), input); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("night retry without a Broker read must fail closed: %v", err)
	}
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(closedAt, 250_000, nil)}
	if _, err = runtime.EndSession(context.Background(), input); err != nil || store.ledger.Revision != 6 {
		t.Fatalf("night retry must append a fresh reconciliation: err=%v revision=%d", err, store.ledger.Revision)
	}
}
