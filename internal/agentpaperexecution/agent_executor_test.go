package agentpaperexecution

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func TestAgentExecutorUsesRiskBrokerStatusAndReconciliationForOpenAndClose(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 30, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 0, 20),
		snapshotFixture(at, 0, 20),
	}}
	journal := &recordingJournal{}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: journal, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}

	if fills, openErr := executor.Open(context.Background(), decision); openErr != nil || fills != 1 {
		t.Fatalf("open fills=%d err=%v", fills, openErr)
	}
	if fills, closeErr := executor.Close(context.Background(), "end_of_day"); closeErr != nil || fills != 1 {
		t.Fatalf("close fills=%d err=%v", fills, closeErr)
	}
	flat, reconcileErr := executor.Reconcile(context.Background())
	if reconcileErr != nil || !flat {
		t.Fatalf("flat=%v err=%v", flat, reconcileErr)
	}
	if len(broker.orders) != 2 || broker.orders[0].PositionEffect != Open || broker.orders[1].PositionEffect != Close {
		t.Fatalf("orders=%+v", broker.orders)
	}
	wantStates := []string{"agent_risk_approved", "agent_entry_submitted", "agent_entry_reconciled", "agent_exit_submitted", "agent_exit_reconciled"}
	if !equalStatePrefix(journal.states, wantStates) {
		t.Fatalf("journal states=%v", journal.states)
	}
}

const agentTestSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

type recordingBroker struct {
	snapshots  []AccountSnapshot
	orders     []AuthorizedOrder
	operations []string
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
	return verifiedStatus(order.ClientOrderID), nil
}
func (b *recordingBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "status:"+id)
	return verifiedStatus(id), nil
}
func (b *recordingBroker) Reconcile(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "reconcile:"+id)
	return verifiedStatus(id), nil
}

func verifiedStatus(id string) OrderStatus {
	return OrderStatus{ClientOrderID: id, State: "filled", Filled: true, ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}
}

type recordingJournal struct{ states []string }

func (j *recordingJournal) Record(_ context.Context, state string, _ map[string]any, _ time.Time) error {
	j.states = append(j.states, state)
	return nil
}

func snapshotFixture(at time.Time, position int, pnl float64) AccountSnapshot {
	return AccountSnapshot{Verified: true, AsOf: at, EquityTWD: 200_000 + pnl, AccountHighWaterTWD: 200_000, AvailableMarginTWD: 200_000 + pnl, Position: position, DailyRealizedPNLTWD: pnl}
}
func taipei() *time.Location { return time.FixedZone("Asia/Taipei", 8*60*60) }

func equalStatePrefix(actual, want []string) bool {
	if len(actual) != len(want) {
		return false
	}
	for index := range want {
		if actual[index] != want[index] {
			return false
		}
	}
	return true
}
