package diagnosticpaper

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestCycleRunsOneRiskBoundTMFSimulationRoundTripAndExpiresFlat(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at.Add(4*time.Hour+40*time.Minute), 1, 500),
		snapshotFixture(at.Add(4*time.Hour+41*time.Minute), 0, 420),
	}}
	journal := &recordingJournal{}
	cycle, err := New(broker, journal, &jumpClock{now: at, jumpTo: time.Date(at.Year(), at.Month(), at.Day(), 13, 35, 0, 0, at.Location())})
	if err != nil {
		t.Fatal(err)
	}
	result, err := cycle.Run(context.Background(), validRequest(at, Buy))
	if err != nil {
		t.Fatal(err)
	}
	if result.FinalPosition != 0 || !result.Reconciled || result.ExecutionIntegrity != "passed" || result.EdgeQualification != "UNKNOWN" {
		t.Fatalf("unexpected result: %#v", result)
	}
	if len(broker.orders) != 2 {
		t.Fatalf("orders=%d, want entry and exit", len(broker.orders))
	}
	if entry, exit := broker.orders[0], broker.orders[1]; entry.Contract != "TMFR1" || entry.Side != Buy || entry.Quantity != 1 || entry.PositionEffect != Open || !entry.RiskDecision.Allowed() || exit.Side != Sell || exit.PositionEffect != Close || !exit.RiskDecision.Allowed() {
		t.Fatalf("unexpected bounded orders: entry=%#v exit=%#v", entry, exit)
	}
	if journal.states[len(journal.states)-1] != StateCompleted {
		t.Fatalf("states=%v", journal.states)
	}
}

func TestCycleFailsClosedBeforeBrokerWhenRiskRejectsTwoContracts(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, 0, 0)}}
	journal := &recordingJournal{}
	cycle, err := New(broker, journal, &jumpClock{now: at, jumpTo: time.Date(at.Year(), at.Month(), at.Day(), 13, 35, 0, 0, at.Location())})
	if err != nil {
		t.Fatal(err)
	}
	request := validRequest(at, Buy)
	request.Quantity = 2
	if _, err = cycle.Run(context.Background(), request); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("err=%v, want invalid request", err)
	}
	if len(broker.orders) != 0 {
		t.Fatalf("broker received orders after rejection: %#v", broker.orders)
	}
}

func TestCycleResumeReconcilesKnownEntryBeforeAnyRetry(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at.Add(4*time.Hour+40*time.Minute), 1, 100),
		snapshotFixture(at.Add(4*time.Hour+41*time.Minute), 0, 80),
	}}
	journal := &recordingJournal{}
	cycle, err := New(broker, journal, &jumpClock{now: at, jumpTo: time.Date(at.Year(), at.Month(), at.Day(), 13, 35, 0, 0, at.Location())})
	if err != nil {
		t.Fatal(err)
	}
	request := validRequest(at, Buy)
	request.ResumeState = StateEntrySubmitted
	result, err := cycle.Run(context.Background(), request)
	if err != nil || result.FinalPosition != 0 {
		t.Fatalf("result=%#v err=%v", result, err)
	}
	if len(broker.orders) != 1 || broker.orders[0].PositionEffect != Close {
		t.Fatalf("resume must not resend entry: %#v", broker.orders)
	}
	if len(broker.operations) < 3 || broker.operations[0] != "instrument" || broker.operations[1] != "snapshot" || broker.operations[2] != "status:diagnostic-20260813-entry" {
		t.Fatalf("resume must inspect and status first: %v", broker.operations)
	}
}

func TestCycleTriggersRiskReducingExitAtLossLimitWithoutWaitingForAgent(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, -1, 0),
		snapshotFixture(at.Add(time.Minute), -1, -4_000),
		snapshotFixture(at.Add(time.Minute), 0, -4_080),
	}}
	cycle, err := New(broker, &recordingJournal{}, &stepClock{now: at, step: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	result, err := cycle.Run(context.Background(), validRequest(at, Sell))
	if err != nil || result.ExitReason != "protective_stop" || result.FinalPosition != 0 {
		t.Fatalf("result=%#v err=%v", result, err)
	}
	if len(broker.orders) != 2 || broker.orders[1].Side != Buy || broker.orders[1].PositionEffect != Close {
		t.Fatalf("unexpected stop exit: %#v", broker.orders)
	}
}

func TestAmbiguousEntrySubmissionIsRecordedBeforeRecoveryAndNeverResent(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	journal := &recordingJournal{}
	unknown := &ambiguousEntryBroker{snapshot: snapshotFixture(at, 0, 0)}
	cycle, err := New(unknown, journal, &stepClock{now: at, step: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	request := validRequest(at, Buy)
	request.ImmediateExit = true
	if _, err = cycle.Run(context.Background(), request); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("err=%v, want unknown Broker state", err)
	}
	if unknown.submitCalls != 1 {
		t.Fatalf("submit calls=%d", unknown.submitCalls)
	}
	wantPrefix := []string{StateRiskApproved, StateEntrySubmitted, StateFailedClosed}
	if len(journal.states) != len(wantPrefix) {
		t.Fatalf("states=%v", journal.states)
	}
	for index := range wantPrefix {
		if journal.states[index] != wantPrefix[index] {
			t.Fatalf("states=%v", journal.states)
		}
	}

	recovered := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 0, 0),
	}}
	recoveryCycle, err := New(recovered, &recordingJournal{}, &stepClock{now: at, step: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	request.ResumeState = StateEntrySubmitted
	result, err := recoveryCycle.Run(context.Background(), request)
	if err != nil || result.FinalPosition != 0 {
		t.Fatalf("result=%#v err=%v", result, err)
	}
	if len(recovered.orders) != 1 || recovered.orders[0].PositionEffect != Close {
		t.Fatalf("recovery resent entry: %#v", recovered.orders)
	}
}

func TestAmbiguousExitSubmissionIsRecordedBeforeRecoveryAndNeverResent(t *testing.T) {
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, taipei())
	journal := &recordingJournal{}
	unknown := &ambiguousExitBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, 1, 0),
	}}
	cycle, err := New(unknown, journal, &stepClock{now: at, step: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	request := validRequest(at, Buy)
	request.ImmediateExit = true
	if _, err = cycle.Run(context.Background(), request); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("err=%v, want unknown Broker state", err)
	}
	if unknown.submitCalls != 2 {
		t.Fatalf("submit calls=%d", unknown.submitCalls)
	}
	if len(journal.states) < 2 || journal.states[len(journal.states)-2] != StateExitSubmitted || journal.states[len(journal.states)-1] != StateFailedClosed {
		t.Fatalf("states=%v", journal.states)
	}

	recovered := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, 0, 0)}}
	recoveryCycle, err := New(recovered, &recordingJournal{}, &stepClock{now: at, step: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	request.ResumeState = StateExitSubmitted
	result, err := recoveryCycle.Run(context.Background(), request)
	if err != nil || result.FinalPosition != 0 {
		t.Fatalf("result=%#v err=%v", result, err)
	}
	if len(recovered.orders) != 0 {
		t.Fatalf("recovery resent exit: %#v", recovered.orders)
	}
}

type recordingBroker struct {
	snapshots  []AccountSnapshot
	orders     []AuthorizedOrder
	operations []string
}

type ambiguousEntryBroker struct {
	snapshot    AccountSnapshot
	submitCalls int
}

type ambiguousExitBroker struct {
	snapshots   []AccountSnapshot
	submitCalls int
}

func (*ambiguousExitBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45_000, nil
}
func (b *ambiguousExitBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	if len(b.snapshots) == 0 {
		return AccountSnapshot{}, ErrBrokerStateUnknown
	}
	value := b.snapshots[0]
	b.snapshots = b.snapshots[1:]
	return value, nil
}
func (b *ambiguousExitBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.submitCalls++
	if order.PositionEffect == Close {
		return OrderStatus{ClientOrderID: order.ClientOrderID}, ErrBrokerStateUnknown
	}
	return OrderStatus{ClientOrderID: order.ClientOrderID, State: "filled", Filled: true, ExternalVerified: true}, nil
}
func (*ambiguousExitBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	if id == "diagnostic-20260813-exit" {
		return OrderStatus{}, ErrBrokerStateUnknown
	}
	return OrderStatus{ClientOrderID: id, State: "filled", Filled: true, ExternalVerified: true}, nil
}
func (b *ambiguousExitBroker) Reconcile(ctx context.Context, id string) (OrderStatus, error) {
	return b.Status(ctx, id)
}

func (*ambiguousEntryBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45_000, nil
}
func (b *ambiguousEntryBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	return b.snapshot, nil
}
func (b *ambiguousEntryBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.submitCalls++
	return OrderStatus{ClientOrderID: order.ClientOrderID}, ErrBrokerStateUnknown
}
func (*ambiguousEntryBroker) Status(context.Context, string) (OrderStatus, error) {
	return OrderStatus{}, ErrBrokerStateUnknown
}
func (*ambiguousEntryBroker) Reconcile(context.Context, string) (OrderStatus, error) {
	return OrderStatus{}, ErrBrokerStateUnknown
}

func (b *recordingBroker) ReferencePrice(context.Context, string) (float64, error) {
	b.operations = append(b.operations, "instrument")
	return 45_000, nil
}

func (b *recordingBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	b.operations = append(b.operations, "snapshot")
	if len(b.snapshots) == 0 {
		return AccountSnapshot{}, errors.New("no snapshot")
	}
	value := b.snapshots[0]
	b.snapshots = b.snapshots[1:]
	return value, nil
}
func (b *recordingBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.operations = append(b.operations, "submit:"+order.ClientOrderID)
	b.orders = append(b.orders, order)
	return OrderStatus{ClientOrderID: order.ClientOrderID, State: "filled", Filled: true, ExternalVerified: true}, nil
}
func (b *recordingBroker) Status(_ context.Context, clientOrderID string) (OrderStatus, error) {
	b.operations = append(b.operations, "status:"+clientOrderID)
	return OrderStatus{ClientOrderID: clientOrderID, State: "filled", Filled: true, ExternalVerified: true}, nil
}
func (b *recordingBroker) Reconcile(_ context.Context, clientOrderID string) (OrderStatus, error) {
	b.operations = append(b.operations, "reconcile:"+clientOrderID)
	return OrderStatus{ClientOrderID: clientOrderID, State: "filled", Filled: true, ExternalVerified: true}, nil
}

type recordingJournal struct{ states []string }

func (j *recordingJournal) Record(_ context.Context, state string, _ map[string]any, _ time.Time) error {
	j.states = append(j.states, state)
	return nil
}

type jumpClock struct {
	now    time.Time
	jumpTo time.Time
}

func (c *jumpClock) Now() time.Time { return c.now }
func (c *jumpClock) Wait(_ context.Context, until time.Time) error {
	if c.jumpTo.After(until) {
		c.now = c.jumpTo
	} else {
		c.now = until
	}
	return nil
}

type stepClock struct {
	now  time.Time
	step time.Duration
}

func (c *stepClock) Now() time.Time { return c.now }
func (c *stepClock) Wait(_ context.Context, _ time.Time) error {
	c.now = c.now.Add(c.step)
	return nil
}

func validRequest(at time.Time, side Side) Request {
	closeAt := time.Date(at.Year(), at.Month(), at.Day(), 13, 35, 0, 0, at.Location())
	return Request{
		CycleID: "diagnostic-20260813", TaskID: "diagnostic-paper-20260813", At: at,
		CloseAt:    closeAt,
		StrategyID: "tmf-diagnostic", StrategyVersion: "1.0.0", StrategyStatus: "diagnostic_paper",
		Contract: "TMFR1", Side: side, Quantity: 1,
		ProtectiveStopLossTWD: 4_000, AssessmentSHA256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
	}
}

func snapshotFixture(at time.Time, position int, pnl float64) AccountSnapshot {
	return AccountSnapshot{Verified: true, AsOf: at, EquityTWD: 200_000 + pnl, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000 + pnl, Position: position, DailyRealizedPNLTWD: pnl}
}

func taipei() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }
