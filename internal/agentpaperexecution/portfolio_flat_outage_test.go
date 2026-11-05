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

// outageBroker answers the risk-poll snapshot from a scripted queue of reads:
// a nil error returns the next fixture snapshot, any other error is returned
// as the Broker read failure.
type outageBroker struct {
	*portfolioBrokerFixture
	reads []error
}

func (b *outageBroker) SnapshotForNewRisk(ctx context.Context, cycleID string) (AccountSnapshot, error) {
	if len(b.reads) > 0 {
		err := b.reads[0]
		b.reads = b.reads[1:]
		if err != nil {
			return AccountSnapshot{}, err
		}
	}
	return b.portfolioBrokerFixture.SnapshotForNewRisk(ctx, cycleID)
}

func snapshotTimeout(stage string) error {
	return &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "broker_timeout", snapshotDetails: map[string]any{"failure_stage": stage, "failure_kind": "timeout", "exception_type": "TimeoutError"}}
}

func outageRuntime(t *testing.T, store *portfolioStoreFixture, broker *outageBroker, now *time.Time) *PortfolioRuntime {
	t.Helper()
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261105", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return *now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	return runtime
}

// A flat account with no pending order must keep Paper running through a
// transient Broker read outage: the poll blocks new risk, writes nothing and
// the next minute reads again. The outage on 10/30, 11/2 and 11/4 failed the
// tick and closed Paper behind the Recovery Gate while holding nothing.
func TestPollRiskRidesOutABrokerReadOutageWhileFlat(t *testing.T) {
	now := time.Date(2026, 11, 5, 10, 0, 0, 0, taipei())
	verified := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-time.Minute), Reconciled: true, NetByContract: map[string]int{}}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &verified, LastVerifiedAt: now.Add(-time.Minute)}}}
	broker := &outageBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}, reads: []error{snapshotTimeout("orders_refresh"), snapshotTimeout("orders_refresh")}}
	runtime := outageRuntime(t, store, broker, &now)
	calendar := loadAgentCalendar(t)
	poll := PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-05", Calendar: &calendar}
	result, err := runtime.PollRisk(context.Background(), poll)
	if err != nil || result.Decision.Action != "broker_unavailable_flat" || result.Runtime.State != "broker_unavailable_flat" || !result.Decision.BlockNewRisk || len(result.Decision.Reasons) != 1 || result.Decision.Reasons[0] != "broker_snapshot_unavailable" {
		t.Fatalf("flat outage poll=%+v err=%v", result, err)
	}
	if !result.Runtime.DayLaneFlat || result.Runtime.MultiDayHeld || result.Runtime.PendingOrder || store.ledger.Revision != 7 || len(broker.reads) != 0 {
		t.Fatalf("flat outage changed the ledger or skipped the retry: %+v revision=%d reads left=%d", result.Runtime, store.ledger.Revision, len(broker.reads))
	}
	// The next minute reads the Broker again and returns to the normal answer.
	now = now.Add(time.Minute)
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, nil)}
	result, err = runtime.PollRisk(context.Background(), poll)
	if err != nil || result.Decision.Action != "flat" || len(broker.snapshots) != 0 {
		t.Fatalf("recovered poll=%+v err=%v", result, err)
	}
}

func TestPollRiskStillFailsClosedOnABrokerOutageWithExposureOrDoubt(t *testing.T) {
	now := time.Date(2026, 11, 5, 10, 0, 0, 0, taipei())
	contract := "TMF202611"
	flat := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-time.Minute), Reconciled: true, NetByContract: map[string]int{}}
	held := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-time.Minute), Reconciled: true, NetByContract: map[string]int{contract: 1}}
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, now.AddDate(0, 0, -3), 20)
	timeout := func() []error { return []error{snapshotTimeout("orders_refresh"), snapshotTimeout("orders_refresh")} }
	for name, tc := range map[string]struct {
		state multidaypaper.Ledger
		reads []error
	}{
		"position_held":         {multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000, LastVerifiedAccount: &held, LastVerifiedAt: flat.CapturedAt}, timeout()},
		"broker_net_not_flat":   {multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &held, LastVerifiedAt: flat.CapturedAt}, timeout()},
		"never_verified":        {multidaypaper.Ledger{AccountHighWaterTWD: 370_000}, timeout()},
		"orders_unverified":     {multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &flat, LastVerifiedAt: flat.CapturedAt}, []error{ErrBrokerStateUnknown}},
		"credentials":           {multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &flat, LastVerifiedAt: flat.CapturedAt}, []error{&brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}}},
		"non_retryable_stage":   {multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &flat, LastVerifiedAt: flat.CapturedAt}, []error{snapshotTimeout("positions_normalize")}},
		"order_command_failure": {multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &flat, LastVerifiedAt: flat.CapturedAt}, []error{&brokerToolFailure{Tool: "broker", Command: "execution-status", Code: "broker_timeout"}}},
	} {
		store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: tc.state}}
		broker := &outageBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}, reads: tc.reads}
		runtime := outageRuntime(t, store, broker, &now)
		calendar := loadAgentCalendar(t)
		result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-05", Calendar: &calendar})
		if err == nil || !errors.Is(err, ErrBrokerStateUnknown) || result.Decision.Action == "broker_unavailable_flat" {
			t.Fatalf("%s: poll=%+v err=%v", name, result, err)
		}
		if store.ledger.Revision != 7 {
			t.Fatalf("%s: ledger written", name)
		}
	}
}

// A ledger error after a good Broker read is not a read outage, and an outage
// longer than the limit fails closed so it is surfaced.
func TestFlatBrokerReadOutageRequiresTheReadItselfWithinTheLimit(t *testing.T) {
	open := time.Date(2026, 11, 5, 8, 45, 0, 0, taipei())
	now := open.Add(3 * time.Hour)
	marked := errors.Join(ErrBrokerStateUnknown, &brokerSnapshotReadError{err: snapshotTimeout("orders_refresh")})
	flat := multidaypaper.AccountSnapshot{NetByContract: map[string]int{}}
	ledger := func(verifiedAt time.Time, account *multidaypaper.AccountSnapshot) opsruntime.PortfolioLedger {
		return opsruntime.PortfolioLedger{State: multidaypaper.Ledger{LastVerifiedAccount: account, LastVerifiedAt: verifiedAt}}
	}
	if flatBrokerReadOutage(ledger(now.Add(-time.Minute), &flat), errors.Join(ErrBrokerStateUnknown, snapshotTimeout("orders_refresh")), open, now) {
		t.Fatal("an unmarked error was treated as a read outage")
	}
	if !flatBrokerReadOutage(ledger(now.Add(-flatBrokerOutageLimit), &flat), marked, open, now) {
		t.Fatal("a marked timeout within the limit was not treated as a read outage")
	}
	if flatBrokerReadOutage(ledger(now.Add(-flatBrokerOutageLimit-time.Second), &flat), marked, open, now) {
		t.Fatal("an outage past the limit was tolerated")
	}
	// A verification from the previous session counts from this session's open.
	previous := open.Add(-19 * time.Hour)
	if !flatBrokerReadOutage(ledger(previous, &flat), marked, open, open.Add(time.Minute)) || flatBrokerReadOutage(ledger(previous, &flat), marked, open, open.Add(flatBrokerOutageLimit+time.Second)) {
		t.Fatal("the session open did not bound an outage at the start of a session")
	}
	if flatBrokerReadOutage(ledger(time.Time{}, &flat), marked, open, now) || flatBrokerReadOutage(ledger(now, nil), marked, open, now) || flatBrokerReadOutage(ledger(now, &multidaypaper.AccountSnapshot{NetByContract: map[string]int{"TMF202611": -1}}), marked, open, now) {
		t.Fatal("a missing or non-flat verification was treated as flat")
	}
	pending := ledger(now, &flat)
	pending.Pending = &opsruntime.PortfolioOrderIntent{}
	if flatBrokerReadOutage(pending, marked, open, now) {
		t.Fatal("a pending order was treated as flat")
	}
}
