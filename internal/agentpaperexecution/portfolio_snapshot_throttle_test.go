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

// A flat account is read once per snapshot heartbeat within the session, not
// every minute (Owner decision 2026-11-12, section 5 rule 1): a poll inside
// the heartbeat answers from the ledger without a Broker read, and the read
// after the heartbeat appends.
func TestPollRiskReadsAFlatAccountOncePerHeartbeat(t *testing.T) {
	now := time.Date(2026, 10, 21, 10, 0, 0, 0, taipei())
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261021", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	reads := 0
	broker.onSnapshot = func() { reads++ }
	poll := func(wantAction string, wantReads int, wantRevision uint64, why string) {
		t.Helper()
		broker.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, nil)}
		result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-10-21", Calendar: &calendar})
		if err != nil || result.Decision.Action != wantAction || !result.Runtime.DayLaneFlat || result.Runtime.PendingOrder || result.Runtime.Revision != wantRevision || store.ledger.Revision != wantRevision || reads != wantReads {
			t.Fatalf("%s: result=%+v err=%v ledger revision=%d reads=%d", why, result, err, store.ledger.Revision, reads)
		}
	}
	poll("flat", 1, 8, "first observation reads and records")
	verified := now
	now = now.Add(time.Minute)
	poll("flat_verified_recently", 1, 8, "a minute later answers from the ledger")
	now = verified.Add(multidaypaper.VerifiedSnapshotHeartbeat - time.Second)
	poll("flat_verified_recently", 1, 8, "just inside the heartbeat still answers from the ledger")
	now = verified.Add(multidaypaper.VerifiedSnapshotHeartbeat)
	poll("flat", 2, 9, "the heartbeat reads and appends")
	now = now.Add(time.Minute)
	poll("flat_verified_recently", 2, 9, "the next minute answers from the ledger again")
	// A verification from before this session's open never stands in for a
	// read in this session.
	store.ledger.State.LastVerifiedAt = time.Date(2026, 10, 21, 8, 40, 0, 0, taipei())
	now = time.Date(2026, 10, 21, 8, 46, 0, 0, taipei())
	poll("flat", 3, 9, "the first poll of a session reads")
}

// A held lot is still read every minute: the throttle is for a flat account
// only.
func TestPollRiskReadsAHeldAccountEveryMinute(t *testing.T) {
	now := time.Date(2026, 10, 21, 10, 0, 0, 0, taipei())
	contract := "TMF202611"
	held := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now, Reconciled: true, NetByContract: map[string]int{contract: 1}}
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, now.AddDate(0, 0, -3), 20)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000, LastVerifiedAccount: &held, LastVerifiedAt: now}}}
	broker := &outageBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}, reads: []error{snapshotTimeout("orders_refresh"), snapshotTimeout("orders_refresh")}}
	now = now.Add(time.Minute)
	runtime := outageRuntime(t, store, broker, &now)
	calendar := loadAgentCalendar(t)
	result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-10-21", Calendar: &calendar})
	if !errors.Is(err, ErrBrokerStateUnknown) || result.Decision.Action == "flat_verified_recently" || len(broker.reads) != 0 {
		t.Fatalf("held poll=%+v err=%v reads left=%d", result, err, len(broker.reads))
	}
}

func TestEndSessionDayRepeatAnswersFromTheLedgerWithoutTheBroker(t *testing.T) {
	calendar := loadAgentCalendar(t)
	at := time.Date(2026, 9, 23, 13, 45, 0, 0, taipei())
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(at, 370_000, nil)}}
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
	if !SessionAlreadyClosed(store.ledger, input, at) {
		t.Fatal("recorded day close must be reported as already closed")
	}
	if SessionAlreadyClosed(store.ledger, PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-09-24", ClosedAt: time.Date(2026, 9, 24, 13, 45, 0, 0, taipei()), Calendar: &calendar}, time.Date(2026, 9, 24, 13, 45, 0, 0, taipei())) {
		t.Fatal("the next trading date is not already closed")
	}
	// Once the snapshot heartbeat has elapsed the recorded close is no longer
	// reused: the repeat reconciles with the Broker again (and fails closed
	// without a Broker read), which bounds how long a late divergence can hide.
	at = at.Add(multidaypaper.VerifiedSnapshotHeartbeat)
	input.ClosedAt = at
	if SessionAlreadyClosed(store.ledger, input, at) {
		t.Fatal("a recorded close older than the heartbeat must not be reused")
	}
	if _, err = runtime.EndSession(context.Background(), input); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("repeat after the heartbeat without a Broker read must fail closed: %v", err)
	}
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(at, 370_000, nil)}
	late, err := runtime.EndSession(context.Background(), input)
	if err != nil || late.State != "session_closed" || store.ledger.Revision <= recorded || !store.ledger.State.LastVerifiedAt.Equal(at) {
		t.Fatalf("repeat after the heartbeat must reconcile again: %+v err=%v revision=%d", late, err, store.ledger.Revision)
	}
}

// The observation that demands a reconciliation is evidence even when the
// account facts did not change within the heartbeat: the reading that fails the
// poll closed is appended before the poll returns reconcile_required.
func TestPollRiskAppendsTheSnapshotThatDemandsAReconciliation(t *testing.T) {
	start := time.Date(2026, 10, 21, 10, 0, 0, 0, taipei())
	captured := start.Add(time.Minute)
	reads, phase := 0, 0
	clock := func() time.Time {
		if phase == 0 {
			return start
		}
		phase++
		if phase == 2 {
			// The observation time: fresh enough to verify the Broker reading.
			return captured.Add(50 * time.Second)
		}
		// The evaluation time: the reading is now older than the poll interval.
		return captured.Add(75 * time.Second)
	}
	// A held lot is read every minute; a flat account inside the heartbeat is
	// not read at all.
	contract := "TMF202611"
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, start.AddDate(0, 0, -3), 20)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(start, 370_000, map[string]int{contract: 1})}}
	broker.onSnapshot = func() {
		reads++
		if reads == 2 {
			phase = 1
		}
	}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261021", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: clock})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	poll := PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-10-21", Calendar: &calendar}
	if result, err := runtime.PollRisk(context.Background(), poll); err != nil || result.Decision.Action != "hold" || store.ledger.Revision != 8 {
		t.Fatalf("first poll result=%+v err=%v revision=%d", result, err, store.ledger.Revision)
	}
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(captured, 370_000, map[string]int{contract: 1})}
	result, err := runtime.PollRisk(context.Background(), poll)
	if !errors.Is(err, ErrBrokerStateUnknown) || result.Decision.Action != "reconcile_required" {
		t.Fatalf("result=%+v err=%v", result, err)
	}
	if store.ledger.Revision != 9 || !store.ledger.State.LastVerifiedAt.Equal(captured.Add(50*time.Second)) {
		t.Fatalf("the observation that demanded the reconciliation was not appended: revision=%d verified=%v", store.ledger.Revision, store.ledger.State.LastVerifiedAt)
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
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 4, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000}}}
	broker := &portfolioBrokerFixture{snapshots: []AccountSnapshot{portfolioSnapshot(closedAt, 370_000, nil)}}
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
	if SessionAlreadyClosed(store.ledger, input, closedAt) {
		t.Fatal("a night session is never answered from the ledger")
	}
	if _, err = runtime.EndSession(context.Background(), input); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("night retry without a Broker read must fail closed: %v", err)
	}
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(closedAt, 370_000, nil)}
	if _, err = runtime.EndSession(context.Background(), input); err != nil || store.ledger.Revision != 6 {
		t.Fatalf("night retry must append a fresh reconciliation: err=%v revision=%d", err, store.ledger.Revision)
	}
}
