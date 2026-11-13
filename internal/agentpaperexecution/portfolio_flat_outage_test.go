package agentpaperexecution

import (
	"context"
	"errors"
	"fmt"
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

// slowBroker reproduces the read Shioaji actually gives on a slow day: the
// first attempt comes back as the provider's own timeout, and the retry is
// still waiting on the provider when its three-second budget runs out, so the
// host tool client returns the retry context's deadline error.
type slowBroker struct {
	*portfolioBrokerFixture
	reads int
}

func (b *slowBroker) SnapshotForNewRisk(ctx context.Context, cycleID string) (AccountSnapshot, error) {
	b.reads++
	switch b.reads {
	case 1:
		return AccountSnapshot{}, &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "broker_timeout", snapshotDetails: map[string]any{"failure_stage": "orders_refresh", "failure_kind": "timeout", "exception_type": "ShioajiTimeoutError"}}
	case 2:
		<-ctx.Done()
		return AccountSnapshot{}, fmt.Errorf("host Broker Tool unavailable: %w", ctx.Err())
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
	verified := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-20 * time.Minute), Reconciled: true, NetByContract: map[string]int{}}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &verified, LastVerifiedAt: now.Add(-20 * time.Minute)}}}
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

// On 11/11 every lock began the same way: orders_refresh hit Shioaji's own
// five-second timeout, and the retry was cut off by its three-second budget
// before the provider could answer. The retry's deadline error carries no
// Broker classification, so the flat-account rule above never applied and the
// tick failed closed (10:10, 10:15, 10:30, 10:33, 10:36, 12:36) with 0 lots.
func TestPollRiskRidesOutARetryThatRunsOutOfItsBudgetWhileFlat(t *testing.T) {
	now := time.Date(2026, 11, 11, 12, 36, 0, 0, taipei())
	verified := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-20 * time.Minute), Reconciled: true, NetByContract: map[string]int{}}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &verified, LastVerifiedAt: now.Add(-20 * time.Minute)}}}
	broker := &slowBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261111", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	poll := PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-11", Calendar: &calendar}
	result, err := runtime.PollRisk(context.Background(), poll)
	if err != nil || result.Decision.Action != "broker_unavailable_flat" || !result.Decision.BlockNewRisk || result.Runtime.PendingOrder || store.ledger.Revision != 7 || broker.reads != 2 {
		t.Fatalf("flat poll with an expired retry=%+v err=%v reads=%d revision=%d", result, err, broker.reads, store.ledger.Revision)
	}
	now = now.Add(time.Minute)
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, nil)}
	result, err = runtime.PollRisk(context.Background(), poll)
	if err != nil || result.Decision.Action != "flat" || len(broker.snapshots) != 0 {
		t.Fatalf("recovered poll=%+v err=%v", result, err)
	}
}

// The expired retry is an outage only for a flat account. With a position the
// poll still fails closed, and a caller whose own context ended is not told
// the Broker was merely slow.
func TestAnExpiredRetryStillFailsClosedWithExposureOrACancelledCaller(t *testing.T) {
	now := time.Date(2026, 11, 11, 12, 36, 0, 0, taipei())
	contract := "TMF202611"
	held := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-time.Minute), Reconciled: true, NetByContract: map[string]int{contract: 1}}
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, now.AddDate(0, 0, -3), 20)
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{multi}, AccountHighWaterTWD: 370_000, LastVerifiedAccount: &held, LastVerifiedAt: now.Add(-time.Minute)}}}
	broker := &slowBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}}
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261111", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	calendar := loadAgentCalendar(t)
	result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-11", Calendar: &calendar})
	if err == nil || !errors.Is(err, ErrBrokerStateUnknown) || !errors.Is(err, context.DeadlineExceeded) || result.Decision.Action == "broker_unavailable_flat" || store.ledger.Revision != 7 {
		t.Fatalf("held poll with an expired retry=%+v err=%v", result, err)
	}

	// The caller's own deadline ends during the retry: that is the caller
	// giving up, not a Broker read outage.
	parent, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	_, err = readSnapshot(parent, (&slowBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}}).snapshotRead(), nil)
	if err == nil || !errors.Is(err, context.DeadlineExceeded) || snapshotReadOutage(err) {
		t.Fatalf("a cancelled caller was classified as a Broker read outage: %v", err)
	}
	// A retry that did answer after its budget passed is never an outage:
	// unknown order state, a credential failure and a late snapshot all keep
	// failing closed.
	late := func(answer func() (AccountSnapshot, error)) error {
		reads := 0
		_, lateErr := readSnapshot(context.Background(), func(ctx context.Context) (AccountSnapshot, error) {
			if reads++; reads == 1 {
				return AccountSnapshot{}, snapshotTimeout("orders_refresh")
			}
			<-ctx.Done()
			return answer()
		}, nil)
		return lateErr
	}
	for name, answer := range map[string]func() (AccountSnapshot, error){
		"orders_unverified": func() (AccountSnapshot, error) { return AccountSnapshot{}, ErrBrokerStateUnknown },
		"unknown_with_deadline": func() (AccountSnapshot, error) {
			return AccountSnapshot{}, errors.Join(ErrBrokerStateUnknown, context.DeadlineExceeded)
		},
		"credentials": func() (AccountSnapshot, error) {
			return AccountSnapshot{}, &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}
		},
		"late_snapshot": func() (AccountSnapshot, error) { return portfolioSnapshot(now, 370_000, nil), nil },
	} {
		if lateErr := late(answer); lateErr == nil || snapshotReadOutage(lateErr) {
			t.Fatalf("%s: a late answer was classified as a Broker read outage: %v", name, lateErr)
		}
	}
	// A first failure that may not be retried never reaches the retry, so it
	// can never be reclassified.
	credentials := &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}
	reads := 0
	_, err = readSnapshot(context.Background(), func(context.Context) (AccountSnapshot, error) { reads++; return AccountSnapshot{}, credentials }, nil)
	if reads != 1 || snapshotReadOutage(err) {
		t.Fatalf("a credential failure was retried or classified as an outage: reads=%d err=%v", reads, err)
	}
}

func (b *slowBroker) snapshotRead() func(context.Context) (AccountSnapshot, error) {
	return func(ctx context.Context) (AccountSnapshot, error) { return b.SnapshotForNewRisk(ctx, "") }
}

func TestPollRiskStillFailsClosedOnABrokerOutageWithExposureOrDoubt(t *testing.T) {
	now := time.Date(2026, 11, 5, 10, 0, 0, 0, taipei())
	contract := "TMF202611"
	flat := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-20 * time.Minute), Reconciled: true, NetByContract: map[string]int{}}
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

// Flat is three facts at once, and an outage is only the Broker read itself
// timing out or losing its connection.
func TestFlatBrokerReadOutageNeedsAFlatLedgerAndTheReadItself(t *testing.T) {
	now := time.Date(2026, 11, 5, 11, 45, 0, 0, taipei())
	marked := errors.Join(ErrBrokerStateUnknown, &brokerSnapshotReadError{err: snapshotTimeout("orders_refresh")})
	flat := multidaypaper.AccountSnapshot{Reconciled: true, NetByContract: map[string]int{}}
	ledger := func(verifiedAt time.Time, account *multidaypaper.AccountSnapshot) opsruntime.PortfolioLedger {
		return opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{LastVerifiedAccount: account, LastVerifiedAt: verifiedAt}}
	}
	// No time limit: yesterday's verified flat account is still flat today.
	if !flatBrokerReadOutage(ledger(now.Add(-19*time.Hour), &flat), marked) {
		t.Fatal("a marked timeout over a flat ledger was not treated as a read outage")
	}
	if flatBrokerReadOutage(ledger(now, &flat), errors.Join(ErrBrokerStateUnknown, snapshotTimeout("orders_refresh"))) {
		t.Fatal("an unmarked error was treated as a read outage")
	}
	credentials := &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}
	if flatBrokerReadOutage(ledger(now, &flat), errors.Join(ErrBrokerStateUnknown, &brokerSnapshotReadError{err: credentials})) {
		t.Fatal("a credential failure was treated as a read outage")
	}
	unreconciled := multidaypaper.AccountSnapshot{NetByContract: map[string]int{}}
	missing := ledger(now, &flat)
	missing.Revision = 0
	pending := ledger(now, &flat)
	pending.Pending = &opsruntime.PortfolioOrderIntent{}
	held := ledger(now, &flat)
	held.State.Positions = []multidaypaper.FilledPosition{portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", "TMF202611", 6_000, now.AddDate(0, 0, -3), 20)}
	for name, tc := range map[string]opsruntime.PortfolioLedger{
		"never_verified":      ledger(time.Time{}, &flat),
		"no_verified_account": ledger(now, nil),
		"broker_net_not_flat": ledger(now, &multidaypaper.AccountSnapshot{Reconciled: true, NetByContract: map[string]int{"TMF202611": -1}}),
		"not_reconciled":      ledger(now, &unreconciled),
		"no_ledger":           missing,
		"pending_order":       pending,
		"position_held":       held,
	} {
		if flatLedger(tc) || flatBrokerReadOutage(tc, marked) {
			t.Fatalf("%s was treated as flat", name)
		}
	}
}

func flatOutageFixture(t *testing.T, now *time.Time, reads []error) (*portfolioStoreFixture, *outageBroker, *PortfolioRuntime) {
	t.Helper()
	verified := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-20 * time.Minute), Reconciled: true, NetByContract: map[string]int{}}
	store := &portfolioStoreFixture{found: true, ledger: opsruntime.PortfolioLedger{Revision: 7, State: multidaypaper.Ledger{AccountHighWaterTWD: 370_000, LastVerifiedAccount: &verified, LastVerifiedAt: verified.CapturedAt}}}
	broker := &outageBroker{portfolioBrokerFixture: &portfolioBrokerFixture{}, reads: reads}
	return store, broker, outageRuntime(t, store, broker, now)
}

func twoTimeouts() []error {
	return []error{snapshotTimeout("orders_refresh"), snapshotTimeout("orders_refresh")}
}

// 13:43 and 13:44 (the session-end close and its safety retry), and the
// failure-safety flatten: with nothing held, a silent Broker is a skipped
// step. Before, the close failed, failure-safety failed the same way and the
// Recovery Gate stayed (10/30, 11/4, 11/10).
func TestCloseDaySkipsWhileFlatAndTheBrokerIsSilent(t *testing.T) {
	for _, reason := range []string{"session_end", "safety_flatten"} {
		now := time.Date(2026, 11, 10, 13, 43, 0, 0, taipei())
		store, broker, runtime := flatOutageFixture(t, &now, twoTimeouts())
		result, err := runtime.CloseDay(context.Background(), PortfolioDayClose{Reason: reason})
		if err != nil || result.State != FlatBrokerUnavailable || !result.DayLaneFlat || result.MultiDayHeld || result.PendingOrder || store.ledger.Revision != 7 || len(broker.reads) != 0 || len(broker.orders) != 0 {
			t.Fatalf("%s: close=%+v err=%v revision=%d reads left=%d orders=%d", reason, result, err, store.ledger.Revision, len(broker.reads), len(broker.orders))
		}
	}
}

// The finalize wake: the close is not recorded while the Broker is silent,
// and the next wake records it once the Broker answers.
func TestEndSessionSkipsWhileFlatAndRecordsOnceTheBrokerAnswers(t *testing.T) {
	now := time.Date(2026, 11, 10, 13, 45, 0, 0, taipei())
	store, broker, runtime := flatOutageFixture(t, &now, twoTimeouts())
	calendar := loadAgentCalendar(t)
	input := PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-11-10", ClosedAt: now, Calendar: &calendar}
	result, err := runtime.EndSession(context.Background(), input)
	if err != nil || result.State != FlatBrokerUnavailable || result.TradingDayAged || store.ledger.Revision != 7 || store.ledger.State.LastCountedTradingDate == "2026-11-10" || SessionAlreadyClosed(store.ledger, input, now) {
		t.Fatalf("finalize during the outage=%+v err=%v ledger=%+v", result, err, store.ledger)
	}
	now = now.Add(time.Minute)
	input.ClosedAt = now
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, nil)}
	result, err = runtime.EndSession(context.Background(), input)
	if err != nil || result.State != "session_closed" || store.ledger.State.LastCountedTradingDate != "2026-11-10" {
		t.Fatalf("finalize after the Broker answered=%+v err=%v ledger=%+v", result, err, store.ledger)
	}
}

// The entry minute: nothing started, so the entry reports that it was not
// attempted instead of leaving an unknown command behind. No intent is
// stored and the Broker never sees an order.
func TestOpenIsNotAttemptedWhileFlatAndTheBrokerIsSilent(t *testing.T) {
	now := time.Date(2026, 11, 10, 8, 47, 0, 0, taipei())
	store, broker, runtime := flatOutageFixture(t, &now, twoTimeouts())
	calendar := loadAgentCalendar(t)
	command := PortfolioOpenCommand{ClientOrderID: "agent-paper-20261105-day-entry-1", TradingDate: "2026-11-10", Calendar: &calendar, Risk: portfolioOpenRequest(t, "TMF202611")}
	result, err := runtime.Open(context.Background(), command)
	if !errors.Is(err, ErrFlatBrokerUnavailable) || !errors.Is(err, ErrBrokerStateUnknown) || result.PendingOrder || store.ledger.Pending != nil || store.ledger.Revision != 7 || len(broker.orders) != 0 || broker.submitted {
		t.Fatalf("open=%+v err=%v ledger=%+v orders=%d", result, err, store.ledger, len(broker.orders))
	}

	store, broker, runtime = flatOutageFixture(t, &now, twoTimeouts())
	leg := portfolioOpenRequest(t, "TMF202611")
	leg.Limits.MaximumDayContracts = 4
	day, err := runtime.OpenDay(context.Background(), PortfolioDayOpen{TradingDate: "2026-11-10", Calendar: &calendar, Legs: []PortfolioDayLeg{{Slot: 1, Risk: leg}}, ObservationSHA256: strings.Repeat("b", 64), MaximumDayContracts: 4})
	if !errors.Is(err, ErrFlatBrokerUnavailable) || len(day.Legs) != 1 || day.Legs[0].State != "not_attempted" || day.Legs[0].ClientOrderID != "" || store.ledger.Pending != nil || store.ledger.Revision != 7 || len(broker.orders) != 0 {
		t.Fatalf("open-daily=%+v err=%v ledger=%+v orders=%d", day, err, store.ledger, len(broker.orders))
	}
}

// Everything that is not "flat and silent" keeps failing exactly as before:
// a held lot, a credential failure, a read that answered with unverified
// orders, and an order identity the Broker has already seen.
func TestTheFlatOutageRuleDoesNotCoverExposureDoubtOrAKnownOrder(t *testing.T) {
	now := time.Date(2026, 11, 10, 8, 47, 0, 0, taipei())
	calendar := loadAgentCalendar(t)
	contract := "TMF202611"
	credentials := &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}
	held := multidaypaper.AccountSnapshot{SnapshotID: "verified", CapturedAt: now.Add(-20 * time.Minute), Reconciled: true, NetByContract: map[string]int{contract: 1}}
	multi := portfolioHeldPosition("multi-position", multidaypaper.MultiDayLane, "multi-strategy", contract, 6_000, now.AddDate(0, 0, -3), 20)
	for name, tc := range map[string]struct {
		reads []error
		held  bool
		known bool
	}{
		"position_held":     {twoTimeouts(), true, false},
		"credentials":       {[]error{credentials}, false, false},
		"orders_unverified": {[]error{ErrBrokerStateUnknown}, false, false},
		"known_order":       {twoTimeouts(), false, true},
	} {
		setup := func() (*portfolioStoreFixture, *outageBroker, *PortfolioRuntime) {
			store, broker, runtime := flatOutageFixture(t, &now, append([]error{}, tc.reads...))
			if tc.held {
				store.ledger.State.Positions, store.ledger.State.LastVerifiedAccount = []multidaypaper.FilledPosition{multi}, &held
			}
			broker.submitted = tc.known
			return store, broker, runtime
		}
		store, _, runtime := setup()
		_, err := runtime.Open(context.Background(), PortfolioOpenCommand{ClientOrderID: "agent-paper-20261105-day-entry-1", TradingDate: "2026-11-10", Calendar: &calendar, Risk: portfolioOpenRequest(t, contract)})
		if err == nil || errors.Is(err, ErrFlatBrokerUnavailable) || store.ledger.Revision != 7 {
			t.Fatalf("%s: open err=%v revision=%d", name, err, store.ledger.Revision)
		}
		if tc.known {
			continue
		}
		store, _, runtime = setup()
		if result, err := runtime.CloseDay(context.Background(), PortfolioDayClose{Reason: "session_end"}); err == nil || result.State == FlatBrokerUnavailable {
			t.Fatalf("%s: close=%+v err=%v", name, result, err)
		}
		store, _, runtime = setup()
		closeAt := time.Date(2026, 11, 10, 13, 45, 0, 0, taipei())
		now = closeAt
		if result, err := runtime.EndSession(context.Background(), PortfolioSessionClose{Session: multidaypaper.DaySession, TradingDate: "2026-11-10", ClosedAt: closeAt, Calendar: &calendar}); err == nil || result.State == FlatBrokerUnavailable {
			t.Fatalf("%s: finalize=%+v err=%v", name, result, err)
		}
		now = time.Date(2026, 11, 10, 8, 47, 0, 0, taipei())
		_ = store
	}
}

// A read that succeeds and disagrees with the flat ledger is never an outage:
// the poll demands a reconciliation and fails closed, as before.
func TestAReadThatSucceedsAndDisagreesStillFailsClosed(t *testing.T) {
	now := time.Date(2026, 11, 10, 10, 0, 0, 0, taipei())
	store, broker, runtime := flatOutageFixture(t, &now, nil)
	broker.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, map[string]int{"TMF202611": 1})}
	calendar := loadAgentCalendar(t)
	result, err := runtime.PollRisk(context.Background(), PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-10", Calendar: &calendar})
	if err == nil || result.Decision.Action == FlatBrokerUnavailable || result.Decision.Action == "flat" || result.Decision.Action == "flat_verified_recently" {
		t.Fatalf("mismatch poll=%+v err=%v revision=%d", result, err, store.ledger.Revision)
	}
}

// A read that answers and disagrees with the flat ledger, or that fails for a
// reason other than an outage, leaves the account in doubt. The ledger still
// looks flat (a disagreeing read is never written to it), so without the
// reconciled marker the failure-safety that follows would skip on a timeout and
// remove its own Gate. It must fail, and keep failing, until a read
// reconciles again.
func TestAnOutageAfterADisagreeingReadIsNotSkipped(t *testing.T) {
	credentials := &brokerToolFailure{Tool: "broker", Command: "simulation-snapshot", Code: "internal_error", snapshotDetails: map[string]any{"failure_stage": "session_login", "failure_kind": "authentication", "exception_type": "AuthError"}}
	for name, trigger := range map[string]func(*outageBroker, time.Time){
		"extra_lot": func(b *outageBroker, now time.Time) {
			b.snapshots = []AccountSnapshot{portfolioSnapshot(now, 370_000, map[string]int{"TMF202611": 1})}
		},
		"working_order": func(b *outageBroker, now time.Time) {
			s := portfolioSnapshot(now, 370_000, nil)
			s.ActiveOrderCount = 1
			b.snapshots = []AccountSnapshot{s}
		},
		"authentication": func(b *outageBroker, _ time.Time) { b.reads = []error{credentials} },
		"orders_unknown": func(b *outageBroker, _ time.Time) { b.reads = []error{ErrBrokerStateUnknown} },
	} {
		now := time.Date(2026, 11, 10, 10, 0, 0, 0, taipei())
		store, broker, _ := flatOutageFixture(t, &now, nil)
		doubt := t.TempDir() + "/runtime.sqlite3.account-reconciled.json"
		newRuntime := func() *PortfolioRuntime {
			caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261105", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }, AccountReconciledPath: doubt})
			if err != nil {
				t.Fatal(err)
			}
			runtime, _ := NewPortfolioRuntime(caller)
			return runtime
		}
		calendar := loadAgentCalendar(t)
		poll := PortfolioRiskPoll{Session: multidaypaper.DaySession, TradingDate: "2026-11-10", Calendar: &calendar}
		trigger(broker, now)
		if result, err := newRuntime().PollRisk(context.Background(), poll); err == nil {
			t.Fatalf("%s: the triggering poll did not fail: %+v", name, result)
		}
		// Each step below is its own process on the host: a new caller, the
		// same marker on disk.
		broker.snapshots, broker.reads = nil, twoTimeouts()
		if result, err := newRuntime().CloseDay(context.Background(), PortfolioDayClose{Reason: "safety_flatten"}); err == nil || result.State == FlatBrokerUnavailable {
			t.Fatalf("%s: failure-safety close was skipped while in doubt: %+v err=%v", name, result, err)
		}
		broker.reads = twoTimeouts()
		runtime := newRuntime()
		_, reconcileErr := runtime.Reconcile(context.Background())
		if _, flat := runtime.FlatBrokerOutage(context.Background(), reconcileErr); reconcileErr == nil || flat {
			t.Fatalf("%s: failure-safety reconcile was skipped while in doubt: %v", name, reconcileErr)
		}
		broker.reads = twoTimeouts()
		if result, err := newRuntime().PollRisk(context.Background(), poll); err == nil {
			t.Fatalf("%s: a poll was skipped while in doubt: %+v", name, result)
		}
		broker.reads = twoTimeouts()
		if _, err := newRuntime().Open(context.Background(), PortfolioOpenCommand{ClientOrderID: "agent-paper-20261105-day-entry-1", TradingDate: "2026-11-10", Calendar: &calendar, Risk: portfolioOpenRequest(t, "TMF202611")}); err == nil || errors.Is(err, ErrFlatBrokerUnavailable) {
			t.Fatalf("%s: an entry was reported not attempted while in doubt: %v", name, err)
		}
		// A read that reconciles clears the doubt; the next outage is skipped.
		broker.reads, broker.snapshots = nil, []AccountSnapshot{portfolioSnapshot(now, 370_000, nil)}
		if _, err := newRuntime().Reconcile(context.Background()); err != nil {
			t.Fatalf("%s: reconciling read failed: %v", name, err)
		}
		now = now.Add(20 * time.Minute)
		broker.reads = twoTimeouts()
		if result, err := newRuntime().PollRisk(context.Background(), poll); err != nil || result.Decision.Action != FlatBrokerUnavailable {
			t.Fatalf("%s: an outage after the reconciling read was not skipped: %+v err=%v", name, result, err)
		}
	}
}

// An order that reached the Broker in this call, even one that ended
// cancelled, is never reported as "nothing was submitted" because a later
// leg's read timed out.
func TestOpenDayIsNotReportedUnsubmittedAfterAnEarlierLegReachedTheBroker(t *testing.T) {
	results := []PortfolioLegResult{{Slot: 1, State: "cancelled", ClientOrderID: "cycle-day-entry-1"}, {Slot: 2, State: "not_attempted", ClientOrderID: "cycle-day-entry-2"}}
	if noLegReachedTheBroker(results, 1) {
		t.Fatal("a cancelled earlier leg was ignored")
	}
	if !noLegReachedTheBroker([]PortfolioLegResult{{Slot: 1, State: "held"}, {Slot: 2, ClientOrderID: "cycle-day-entry-2"}}, 1) {
		t.Fatal("a leg without an order identity counted as an order")
	}
}

// With the marker configured and missing (a new host, or a marker that could
// not be written), the account has not been proved reconciled: an outage is
// not skipped even though the ledger looks flat.
func TestAnOutageWithoutTheReconciledMarkerIsNotSkipped(t *testing.T) {
	now := time.Date(2026, 11, 10, 13, 43, 0, 0, taipei())
	store, broker, _ := flatOutageFixture(t, &now, twoTimeouts())
	caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "paper-release", CycleID: "agent-paper-20261105", SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: func() time.Time { return now }, AccountReconciledPath: t.TempDir() + "/runtime.sqlite3.account-reconciled.json"})
	if err != nil {
		t.Fatal(err)
	}
	runtime, _ := NewPortfolioRuntime(caller)
	if result, err := runtime.CloseDay(context.Background(), PortfolioDayClose{Reason: "safety_flatten"}); err == nil {
		t.Fatalf("an unproved account was skipped: %+v", result)
	}
}
