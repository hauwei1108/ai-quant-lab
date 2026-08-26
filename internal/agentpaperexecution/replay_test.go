package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func TestReplayAgentEntryAllowsHistoricalOpeningEvaluationAndReportsNextFailure(t *testing.T) {
	root := t.TempDir()
	writeReplayStrategy(t, root)
	issued := time.Date(2026, 8, 26, 8, 18, 0, 0, taipei())
	decision := replayDecision(t, root, issued)
	decisionPath := filepath.Join(t.TempDir(), "premarket.json")
	raw, _ := json.Marshal(decision)
	if err := os.WriteFile(decisionPath, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
	replayAt := time.Date(2026, 8, 26, 14, 10, 0, 0, taipei())
	broker := &replayTestBroker{recordingBroker: &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202609", ObservedAt: time.Date(2026, 8, 26, 8, 46, 0, 0, taipei()), EvaluatedAt: replayAt, Open: 45_000, Close: 45_010, Completed: true}, snapshots: []AccountSnapshot{{}, snapshotFixture(replayAt, 0, 0)}}}
	capture := operationlog.NewCaptureRecorder()
	result, err := ReplayAgentEntry(context.Background(), ReplayEntryConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(t.TempDir(), "workspace"), DecisionPath: decisionPath, ReplayID: "agent-paper-replay-20260826-identity", OperationLog: capture, Now: func() time.Time { return replayAt }, newBroker: func(ShioajiBrokerConfig) (replayBroker, error) { return broker, nil }})
	if err != nil {
		t.Fatal(err)
	}
	if !result.ReproducedFailure || result.FailureStage != "broker.snapshot.initial" || result.ErrorCode != "broker_snapshot_invalid" || !result.FinalFlat || !result.Reconciled || result.ReplayOrderKnown {
		t.Fatalf("unexpected replay result: %+v", result)
	}
	if len(broker.orders) != 0 || broker.cleaned != true {
		t.Fatalf("replay isolation failed: orders=%+v cleaned=%v", broker.orders, broker.cleaned)
	}
	for _, event := range capture.Events() {
		if event.Mode != "replay" || !event.Replay || event.CycleID != result.ReplayID {
			t.Fatalf("event escaped replay identity: %+v", event)
		}
	}
}

func TestReplayAgentEntryClosesSuccessfulEntryWithoutRedundantRecoveryLookups(t *testing.T) {
	root := t.TempDir()
	writeReplayStrategy(t, root)
	issued := time.Date(2026, 8, 26, 8, 18, 0, 0, taipei())
	decision := replayDecision(t, root, issued)
	decisionPath := filepath.Join(t.TempDir(), "premarket.json")
	raw, _ := json.Marshal(decision)
	if err := os.WriteFile(decisionPath, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
	replayAt := time.Date(2026, 8, 26, 13, 0, 0, 0, taipei())
	broker := &replayTestBroker{recordingBroker: &recordingBroker{
		opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202609", ObservedAt: time.Date(2026, 8, 26, 8, 46, 0, 0, taipei()), EvaluatedAt: replayAt, Open: 45_000, Close: 45_010, Completed: true},
		snapshots: []AccountSnapshot{
			snapshotFixture(replayAt, 0, 0),
			snapshotFixture(replayAt, -1, 0),
			snapshotFixture(replayAt, -1, 0),
			snapshotFixture(replayAt, 0, 0),
			snapshotFixture(replayAt, 0, 0),
		},
	}}
	capture := operationlog.NewCaptureRecorder()
	result, err := ReplayAgentEntry(context.Background(), ReplayEntryConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(t.TempDir(), "workspace"), DecisionPath: decisionPath, ReplayID: "agent-paper-replay-20260826-directclose", OperationLog: capture, Now: func() time.Time { return replayAt }, newBroker: func(ShioajiBrokerConfig) (replayBroker, error) { return broker, nil }})
	if err != nil {
		t.Fatal(err)
	}
	if !result.EntryAttempted || !result.ReplayOrderKnown || !result.FinalFlat || !result.Reconciled || result.ReproducedFailure {
		t.Fatalf("unexpected replay result: %+v", result)
	}
	if len(broker.orders) != 2 || broker.orders[0].PositionEffect != Open || broker.orders[1].PositionEffect != Close {
		t.Fatalf("orders=%+v", broker.orders)
	}
	for _, event := range capture.Events() {
		if event.Stage == "journal.agent_position_adopted_for_risk_reducing_close" {
			t.Fatal("successful replay entry took the crash-recovery path")
		}
	}
}

func TestReplayAgentEntryCancelsSubmittedEntryBeforeDeclaringFlat(t *testing.T) {
	root := t.TempDir()
	writeReplayStrategy(t, root)
	issued := time.Date(2026, 8, 26, 8, 18, 0, 0, taipei())
	decision := replayDecision(t, root, issued)
	decisionPath := filepath.Join(t.TempDir(), "premarket.json")
	raw, _ := json.Marshal(decision)
	if err := os.WriteFile(decisionPath, append(raw, '\n'), 0o600); err != nil {
		t.Fatal(err)
	}
	replayAt := time.Date(2026, 8, 26, 14, 15, 0, 0, taipei())
	base := &replayTestBroker{recordingBroker: &recordingBroker{
		opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202609", ObservedAt: time.Date(2026, 8, 26, 8, 46, 0, 0, taipei()), EvaluatedAt: replayAt, Open: 45_000, Close: 45_010, Completed: true},
		snapshots: []AccountSnapshot{
			snapshotFixture(replayAt, 0, 0),
			snapshotFixture(replayAt, 0, 0),
			snapshotFixture(replayAt, 0, 0),
		},
	}}
	broker := &pendingReplayBroker{replayTestBroker: base, state: "submitted"}
	result, err := ReplayAgentEntry(context.Background(), ReplayEntryConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(t.TempDir(), "workspace"), DecisionPath: decisionPath, ReplayID: "agent-paper-replay-20260826-cancelpending", Now: func() time.Time { return replayAt }, newBroker: func(ShioajiBrokerConfig) (replayBroker, error) { return broker, nil }})
	if err != nil {
		t.Fatal(err)
	}
	if !result.FinalFlat || !result.Reconciled || result.ReproducedFailure || broker.state != "cancelled" {
		t.Fatalf("result=%+v state=%s", result, broker.state)
	}
	if len(broker.orders) != 1 || broker.orders[0].PositionEffect != Open {
		t.Fatalf("orders=%+v", broker.orders)
	}
}

type replayTestBroker struct {
	*recordingBroker
	cleaned bool
}

func (b *replayTestBroker) Cleanup() error { b.cleaned = true; return nil }
func (b *replayTestBroker) KnownOrder(id string) bool {
	for _, order := range b.orders {
		if order.ClientOrderID == id {
			return true
		}
	}
	return false
}

type pendingReplayBroker struct {
	*replayTestBroker
	state string
}

func (b *pendingReplayBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.operations = append(b.operations, "submit:"+order.ClientOrderID)
	b.orders = append(b.orders, order)
	return OrderStatus{ClientOrderID: order.ClientOrderID, State: b.state}, nil
}
func (b *pendingReplayBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "status:"+id)
	return OrderStatus{ClientOrderID: id, State: b.state, Filled: b.state == "filled", ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}, nil
}
func (b *pendingReplayBroker) Reconcile(ctx context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "reconcile:"+id)
	return b.Status(ctx, id)
}
func (b *pendingReplayBroker) Cancel(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "cancel:"+id)
	b.state = "cancelled"
	return OrderStatus{ClientOrderID: id, State: b.state, ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}, nil
}

func writeReplayStrategy(t *testing.T, root string) {
	t.Helper()
	definition := filepath.Join(root, "strategies", "library", "tmf-foreign-options-agreement-only", "0.1.0.yaml")
	state := filepath.Join(root, "strategies", "state", "tmf-foreign-options-agreement-only", "0.1.0.json")
	if err := os.MkdirAll(filepath.Dir(definition), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Dir(state), 0o750); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(definition, []byte("strategy_id: tmf-foreign-options-agreement-only\nversion: 0.1.0\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(state, []byte(`{"strategy_id":"tmf-foreign-options-agreement-only","version":"0.1.0","stage":"experimental_paper"}`), 0o600); err != nil {
		t.Fatal(err)
	}
}

func replayDecision(t *testing.T, root string, issued time.Time) agentpaper.Decision {
	t.Helper()
	fileSHA := func(path string) string {
		raw, _ := os.ReadFile(path)
		value := sha256.Sum256(raw)
		return hex.EncodeToString(value[:])
	}
	return agentpaper.Decision{SchemaVersion: 2, CycleID: "agent-paper-20260826", TradingDate: "2026-08-26", Phase: agentpaper.PhasePremarket, IssuedAt: issued, ExpiresAt: issued.Add(20 * time.Minute), AutomationID: agentpaper.PremarketAutomationID, Action: agentpaper.ActionEnter, Side: agentpaper.SideSell, Rationale: "Replay a frozen accepted Paper decision.", Strategy: agentpaper.StrategyBinding{ID: "tmf-foreign-options-agreement-only", Version: "0.1.0", Stage: "experimental_paper", DefinitionSHA256: fileSHA(filepath.Join(root, "strategies/library/tmf-foreign-options-agreement-only/0.1.0.yaml")), StateSHA256: fileSHA(filepath.Join(root, "strategies/state/tmf-foreign-options-agreement-only/0.1.0.json"))}, Signal: agentpaper.SignalBinding{SignalID: "sig-replay", ArtifactSHA256: agentTestSHA, RawSignal: "short", EffectiveSignal: "short", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-26", Contract: "202609", PriorClose: 45_037, MaximumDirectionalGapReturn: 0.0125}, StrategyStopDistancePoints: 703, ProtectiveStopDistancePoints: 392}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
}
