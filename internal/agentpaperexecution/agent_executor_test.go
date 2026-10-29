package agentpaperexecution

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestAgentExecutorUsesRiskBrokerStatusAndReconciliationForOpenAndClose(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 1, 0),
		snapshotFixture(at, 0, 20),
		snapshotFixture(at, 0, 20),
	}}
	journal := &recordingJournal{}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: journal, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}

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
	if entry := broker.orders[0]; entry.PriceType != "LMT" || entry.TimeInForce != "ROD" || entry.LimitPrice != 45_000 {
		t.Fatalf("entry order must use completed 08:46 close as LMT ROD: %+v", entry)
	}
	if exit := broker.orders[1]; exit.PriceType != "MKT" || exit.TimeInForce != "IOC" || exit.LimitPrice != 0 {
		t.Fatalf("exit order must be MKT IOC: %+v", exit)
	}
	wantStates := []string{"agent_opening_observation_verified", "agent_risk_approved", "agent_entry_submitted", "agent_entry_reconciled", "agent_exit_submitted", "agent_exit_reconciled"}
	if !equalStatePrefix(journal.states, wantStates) {
		t.Fatalf("journal states=%v", journal.states)
	}
}

func TestProvisionalExecutorPreservesFrozenStopAndStressCosts(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	for _, bound := range []bool{false, true} {
		loss := snapshotFixture(at, 1, 0)
		loss.DailyUnrealizedPNLTWD = -3800
		broker := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, 0, 0), snapshotFixture(at, 1, 0), loss, snapshotFixture(at, 1, 0), snapshotFixture(at, 0, -3800)}}
		config := AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "qualified-single-day-paper-trial-20260814", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }, MaximumPlannedLossTWD: 3960, RoundTripCostsTWD: 160}
		if bound {
			config.EligibleStrategyStage = "provisional_paper"
		}
		executor, err := NewAgentExecutor(config)
		if err != nil {
			t.Fatal(err)
		}
		decision := agentpaper.Decision{TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "provisional", Version: "0.1.1", Stage: "provisional_paper"}, Signal: agentpaper.SignalBinding{RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44900, MaximumDirectionalGapReturn: 0.1}, StrategyStopDistancePoints: 380, ProtectiveStopDistancePoints: 380}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 3960}, Simulation: true, LiveEffect: "none"}
		fills, err := executor.Open(context.Background(), decision)
		if !bound {
			if err == nil || fills != 0 || len(broker.orders) != 0 {
				t.Fatal("unbound provisional stage must not open")
			}
			continue
		}
		if err != nil || fills != 1 {
			t.Fatalf("bound provisional open: fills=%d err=%v", fills, err)
		}
		request, err := executor.riskRequest(decision)
		if err != nil || request.ProtectiveStopLossTWD != 3960 || protectiveStopPrice(request, Buy, 45000) != 44620 {
			t.Fatalf("frozen cost or stop changed: %+v %v", request, err)
		}
		if exceeded, err := executor.LossExceeded(context.Background(), 3960); err != nil || !exceeded {
			t.Fatalf("380-point stop was not enforced: %v %v", exceeded, err)
		}
		if _, err := executor.Close(context.Background(), "protective_stop"); err != nil {
			t.Fatal(err)
		}
		if len(broker.orders) != 2 || broker.orders[1].PositionEffect != Close {
			t.Fatal("provisional close did not preserve the Broker path")
		}
	}
}

func TestAgentExecutorOpeningGapFailureStaysCashWithoutRiskOrOrder(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	broker := &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: at.Add(-time.Minute), EvaluatedAt: at, Open: 46_000, Close: 46_010, Completed: true}}
	journal := &recordingJournal{}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: journal, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}

	if fills, openErr := executor.Open(context.Background(), decision); openErr != nil || fills != 0 {
		t.Fatalf("open fills=%d err=%v", fills, openErr)
	}
	if len(broker.orders) != 0 {
		t.Fatalf("gap failure must not submit an order: %+v", broker.orders)
	}
	if !equalStatePrefix(journal.states, []string{"agent_opening_observation_verified", "agent_entry_reduced_to_cash"}) || len(journal.states) != 2 {
		t.Fatalf("journal states=%v", journal.states)
	}
}

func TestNoGapStrategyStillRequiresItsBoundContractRiskAndBroker(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	for _, filter := range []string{"required", "none"} {
		for _, contract := range []string{"202608", "202609"} {
			broker := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, 0, 0), snapshotFixture(at, 1, 0)}}
			executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "qualified-day", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }, OpeningGapFilter: filter, MaximumPlannedLossTWD: 3960, RoundTripCostsTWD: 160, EligibleStrategyStage: "provisional_paper"})
			if err != nil {
				t.Fatal(err)
			}
			decision := agentpaper.Decision{TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "no-gap", Version: "0.1.0", Stage: "provisional_paper"}, Signal: agentpaper.SignalBinding{RawSignal: "long", EffectiveSignal: "long", Execution: &agentpaper.SignalExecutionBinding{ExecutionDate: "2026-08-14", Contract: contract}, StrategyStopDistancePoints: 380, ProtectiveStopDistancePoints: 380}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 3960}, Simulation: true, LiveEffect: "none"}
			fills, err := executor.Open(context.Background(), decision)
			if filter == "none" && contract == "202608" {
				if err != nil || fills != 1 || len(broker.orders) != 1 || !broker.orders[0].RiskDecision.Allowed() {
					t.Fatal("valid no-gap entry failed", fills, err, broker.orders)
				}
			} else if filter == "none" {
				if err != nil || fills != 0 || len(broker.orders) != 0 {
					t.Fatal("a different quoted delivery month must remain cash", err, broker.orders)
				}
			} else if err == nil || len(broker.orders) != 0 {
				t.Fatal("missing filter or mismatched contract placed an order", err, broker.orders)
			}
		}
	}
}

func TestExistingGapStrategiesKeepContractMismatchAsCash(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	for _, gap := range []float64{0.02, 0.1} {
		broker := &recordingBroker{}
		journal := &recordingJournal{}
		executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "existing-gap-strategy", Broker: broker, Journal: journal, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }})
		if err != nil {
			t.Fatal(err)
		}
		decision := agentpaper.Decision{TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "existing", Version: "0.1.0", Stage: "experimental_paper"}, Signal: agentpaper.SignalBinding{RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202609", PriorClose: 44900, MaximumDirectionalGapReturn: gap}, StrategyStopDistancePoints: 380, ProtectiveStopDistancePoints: 380}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
		fills, err := executor.Open(context.Background(), decision)
		if err != nil || fills != 0 || len(broker.orders) != 0 || !equalStatePrefix(journal.states, []string{"agent_opening_observation_verified", "agent_entry_reduced_to_cash"}) {
			t.Fatal("known contract mismatch became a service failure", gap, err, journal.states)
		}
	}
}

func TestAgentExecutorTracePinpointsInitialBrokerSnapshotFailure(t *testing.T) {
	at := time.Date(2026, 8, 26, 8, 47, 0, 0, taipei())
	broker := &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: at.Add(-time.Minute), EvaluatedAt: at, Open: 45_000, Close: 45_000, Completed: true}}
	trace := &recordingOperationLog{}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260826", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-time.Minute), TradingDate: "2026-08-26", OperationLog: trace, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-26", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-26", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	if _, err = executor.Open(context.Background(), decision); err == nil {
		t.Fatal("missing Broker snapshot must fail the entry")
	}
	last := trace.events[len(trace.events)-1]
	if last.Stage != "broker.snapshot.initial" || last.Status != "failed" || last.ErrorCode != "broker_snapshot_invalid" {
		t.Fatalf("trace did not pinpoint failure: %+v", trace.events)
	}
}

func TestAgentExecutorPersistsReadOnlyActiveTradeMarketEvidence(t *testing.T) {
	at := time.Date(2026, 9, 3, 8, 47, 0, 0, taipei())
	active := snapshotFixture(at, -1, -1050)
	active.PositionProduct = "TMF"
	active.PositionContract = "TMF202609"
	active.AverageEntryPriceTWD = 22_315
	active.MarkPriceTWD = 22_210
	active.DailyUnrealizedPNLTWD = 1_050
	broker := &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202609", ObservedAt: at.Add(-time.Minute), EvaluatedAt: at, Open: 22_315, Close: 22_315, Completed: true}, snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		active,
		active,
	}}
	trace := &recordingOperationLog{}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260903", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-time.Minute), TradingDate: "2026-09-03", OperationLog: trace, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-09-03", Action: agentpaper.ActionEnter, Side: agentpaper.SideSell, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "short", EffectiveSignal: "short", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-09-03", Contract: "202609", PriorClose: 22_300, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 392, ProtectiveStopDistancePoints: 392}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	if _, err = executor.Open(context.Background(), decision); err != nil {
		t.Fatal(err)
	}
	if _, err = executor.HasPosition(context.Background()); err != nil {
		t.Fatal(err)
	}

	risk := operationEvent(t, trace.events, "risk.evaluate")
	if risk.Details["stop_price_twd"] != float64(22_707) || risk.Details["planned_loss_twd"] != float64(4000) {
		t.Fatalf("risk details=%+v", risk.Details)
	}
	poll := operationEvent(t, trace.events, "broker.position_poll")
	if poll.Details["product"] != "TMF" || poll.Details["contract"] != "TMF202609" || poll.Details["entry_price_twd"] != float64(22_315) || poll.Details["mark_price_twd"] != float64(22_210) || poll.Details["unrealized_pnl_twd"] != float64(1_050) || poll.Details["stop_price_twd"] != float64(22_707) {
		t.Fatalf("position details=%+v", poll.Details)
	}
}

func operationEvent(t *testing.T, events []operationlog.Event, stage string) operationlog.Event {
	t.Helper()
	for _, event := range events {
		if event.Stage == stage && event.Status == "succeeded" {
			return event
		}
	}
	t.Fatalf("missing succeeded operation event %s", stage)
	return operationlog.Event{}
}

func TestBoundedExecutionCauseKeepsOnlyRegisteredToolCode(t *testing.T) {
	if got := boundedExecutionCause(errors.New("market opening-observation failed: opening_observation_incomplete"), "opening_observation_unavailable"); got != "opening_observation_incomplete" {
		t.Fatalf("got=%s", got)
	}
	if got := boundedExecutionCause(errors.New("broker execution-submit failed: execution_authorization_invalid"), "broker_submit_unknown"); got != "execution_authorization_invalid" {
		t.Fatalf("broker code lost: %s", got)
	}
	if got := boundedExecutionCause(errors.New("provider failed: unsafe value with spaces"), "opening_observation_unavailable"); got != "opening_observation_unavailable" {
		t.Fatalf("unsafe cause escaped: %s", got)
	}
}

func TestAgentExecutorRejectsLateOpeningObservationInsteadOfBackfillingEntry(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 48, 0, 0, taipei())
	broker := &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: at.Add(-2 * time.Minute), EvaluatedAt: at, Open: 45_000, Close: 45_010, Completed: true}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-2 * time.Minute), Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	if _, err = executor.Open(context.Background(), decision); err == nil {
		t.Fatal("late opening observation must not backfill the 08:47 entry")
	}
	if len(broker.orders) != 0 {
		t.Fatalf("late observation submitted orders: %+v", broker.orders)
	}
}

func TestAgentExecutorProtectiveStopReservesRoundTripCosts(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, 0, 0),
		snapshotFixture(at, 1, 0),
		{Verified: true, AsOf: at, EquityTWD: 317_715, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 285_915, Position: 1, OrdersVerified: true, DailyUnrealizedPNLTWD: -2_285},
	}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, OpeningObservationAt: at.Add(-time.Minute), Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	if _, err = executor.Open(context.Background(), decision); err != nil {
		t.Fatal(err)
	}
	exceeded, err := executor.LossExceeded(context.Background(), 4000)
	if err != nil || !exceeded {
		t.Fatalf("exceeded=%v err=%v", exceeded, err)
	}
}

func TestAgentExecutorCanAdoptAndFlattenVerifiedPositionWithoutEntryDecision(t *testing.T) {
	at := time.Date(2026, 8, 21, 13, 46, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(at, -1, 0),
		snapshotFixture(at, -1, 0),
		snapshotFixture(at, 0, 0),
	}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260821", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	riskReduction := agentpaper.Decision{
		TradingDate: "2026-08-21", Side: agentpaper.SideSell,
		Strategy: agentpaper.StrategyBinding{ID: "tmf-foreign-options-agreement-only", Version: "0.1.0", Stage: "experimental_paper"},
		Limits:   agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none",
	}
	if err = executor.AdoptForRiskReducingClose(context.Background(), riskReduction); err != nil {
		t.Fatal(err)
	}
	if fills, closeErr := executor.Close(context.Background(), "end_of_day_safety"); closeErr != nil || fills != 1 {
		t.Fatalf("fills=%d err=%v", fills, closeErr)
	}
	if len(broker.orders) != 1 || broker.orders[0].PositionEffect != Close || broker.orders[0].Side != Buy {
		t.Fatalf("orders=%+v", broker.orders)
	}
	for _, operation := range broker.operations {
		if operation == "instrument" {
			t.Fatal("risk-reducing market close must not depend on an instrument reference")
		}
	}
}

func TestAgentExecutorUsesOneRecoveryExitAfterVerifiedCancelledPrimaryExit(t *testing.T) {
	at := time.Date(2026, 9, 3, 15, 5, 0, 0, taipei())
	cycleID := "agent-paper-20260903"
	primaryID := cycleID + "-exit"
	broker := &recordingBroker{
		snapshots: []AccountSnapshot{
			snapshotFixture(at, -1, 0),
			snapshotFixture(at, -1, 0),
			snapshotFixture(at, 0, 0),
		},
		knownStatuses: map[string]OrderStatus{
			primaryID: {ClientOrderID: primaryID, State: "cancelled", ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA},
		},
	}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: cycleID, TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	riskReduction := agentpaper.Decision{
		TradingDate: "2026-09-03", Side: agentpaper.SideSell,
		Strategy: agentpaper.StrategyBinding{ID: "tmf-foreign-options-agreement-only", Version: "0.1.0", Stage: "experimental_paper"},
		Limits:   agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none",
	}
	if err = executor.AdoptForRiskReducingClose(context.Background(), riskReduction); err != nil {
		t.Fatal(err)
	}
	if fills, closeErr := executor.Close(context.Background(), "end_of_day_safety"); closeErr != nil || fills != 1 {
		t.Fatalf("fills=%d err=%v", fills, closeErr)
	}
	if len(broker.orders) != 1 || broker.orders[0].ClientOrderID != cycleID+"-recovery-exit" || broker.orders[0].PositionEffect != Close || broker.orders[0].Side != Buy {
		t.Fatalf("recovery orders=%+v", broker.orders)
	}
}

func TestAgentExecutorClientOrderIDsAllowOnlyOneBoundedRecoveryExit(t *testing.T) {
	cycleID := "agent-paper-20260903"
	for _, id := range []string{cycleID + "-entry", cycleID + "-exit", cycleID + "-recovery-exit", cycleID + "-day-entry-1", cycleID + "-day-exit-7", cycleID + "-recovery-exit-2", cycleID + "-multi-day-entry", cycleID + "-multi-day-exit"} {
		if !validClientOrderID(id, cycleID) {
			t.Fatalf("expected allowed client order id %s", id)
		}
	}
	for _, id := range []string{cycleID + "-recovery-entry", cycleID + "-day-entry", cycleID + "-day-entry-8", cycleID + "-recovery-exit-0", cycleID + "-multi-entry", cycleID + "-multi-day-exit-2", "agent-paper-20260904-recovery-exit"} {
		if validClientOrderID(id, cycleID) {
			t.Fatalf("unexpected allowed client order id %s", id)
		}
	}
}

func TestAgentExecutorRecoveryExitRequiresCancelledPrimaryAndHasNoSecondFallback(t *testing.T) {
	cycleID := "agent-paper-20260903"
	primaryID := cycleID + "-exit"
	recoveryID := cycleID + "-recovery-exit"
	status := func(id, state string) OrderStatus {
		return OrderStatus{ClientOrderID: id, State: state, ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}
	}
	broker := &recordingBroker{knownStatuses: map[string]OrderStatus{primaryID: status(primaryID, "submitted")}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: cycleID, TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, Now: time.Now})
	if err != nil {
		t.Fatal(err)
	}
	if id, resolveErr := executor.exitClientOrderID(context.Background()); resolveErr != nil || id != primaryID {
		t.Fatalf("submitted primary id=%q err=%v", id, resolveErr)
	}

	broker.knownStatuses[primaryID] = status(primaryID, "cancelled")
	broker.knownStatuses[recoveryID] = status(recoveryID, "cancelled")
	if id, resolveErr := executor.exitClientOrderID(context.Background()); !errors.Is(resolveErr, ErrBrokerStateUnknown) || id != "" {
		t.Fatalf("second recovery id=%q err=%v", id, resolveErr)
	}
}

func TestAgentExecutorFinalReconcileRetriesOnlyTheReadOnlySnapshot(t *testing.T) {
	at := time.Date(2026, 8, 26, 14, 45, 0, 0, taipei())
	broker := &recordingBroker{snapshotFailures: 1, snapshots: []AccountSnapshot{snapshotFixture(at, 0, 0)}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-replay-20260826-retryflat", TaskID: "agent-paper-entry-replay", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	previousDelay := brokerSnapshotRetryDelay
	brokerSnapshotRetryDelay = time.Millisecond
	t.Cleanup(func() { brokerSnapshotRetryDelay = previousDelay })
	flat, err := executor.Reconcile(context.Background())
	if err != nil || !flat {
		t.Fatalf("flat=%v err=%v", flat, err)
	}
	if len(broker.operations) != 2 || broker.operations[0] != "snapshot" || broker.operations[1] != "snapshot" {
		t.Fatalf("operations=%v", broker.operations)
	}
}

func TestAgentExecutorRejectsRiskReductionSideOppositeToVerifiedPosition(t *testing.T) {
	at := time.Date(2026, 8, 21, 13, 46, 0, 0, taipei())
	broker := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, -1, 0)}}
	executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260821", TaskID: "tmf-agent-paper-canary", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
	if err != nil {
		t.Fatal(err)
	}
	wrong := agentpaper.Decision{
		Side:     agentpaper.SideBuy,
		Strategy: agentpaper.StrategyBinding{ID: "tmf-foreign-options-agreement-only", Version: "0.1.0", Stage: "experimental_paper"},
		Limits:   agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none",
	}
	if err = executor.AdoptForRiskReducingClose(context.Background(), wrong); err == nil {
		t.Fatal("risk-reducing close adopted the wrong side")
	}
}

func TestDeferredAgentJournalDoesNotBlockSafetyAndFlushesInOrder(t *testing.T) {
	at := time.Date(2026, 8, 21, 13, 46, 0, 0, taipei())
	deferred := &deferredAgentJournal{}
	if err := deferred.Record(context.Background(), "cancelled", map[string]any{"step": 1}, at); err != nil {
		t.Fatal(err)
	}
	if err := deferred.Record(context.Background(), "flattened", map[string]any{"step": 2}, at.Add(time.Second)); err != nil {
		t.Fatal(err)
	}
	durable := &recordingJournal{}
	if err := deferred.Flush(context.Background(), durable); err != nil {
		t.Fatal(err)
	}
	if !equalStatePrefix(durable.states, []string{"cancelled", "flattened"}) {
		t.Fatalf("journal states=%v", durable.states)
	}
}

func TestAgentExecutorAcceptsBoundedFrozenTrialLoss(t *testing.T) {
	for _, maximumLoss := range []float64{3800, 6000} {
		executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "qualified-single-day-paper-trial-20260814", Broker: &recordingBroker{}, Journal: &recordingJournal{}, MaximumPlannedLossTWD: maximumLoss})
		if err != nil || executor == nil {
			t.Fatalf("frozen loss %.0f executor=%v err=%v", maximumLoss, executor, err)
		}
	}
	if _, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "qualified-single-day-paper-trial-20260814", Broker: &recordingBroker{}, Journal: &recordingJournal{}, MaximumPlannedLossTWD: 6001}); err == nil {
		t.Fatal("over-cap trial loss must fail closed")
	}
}

const agentTestSHA = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"

type intradayTestBroker struct {
	*recordingBroker
	quote agentpaper.MarketQuote
}

func (b *intradayTestBroker) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	return b.quote, nil
}

func TestIntradayCheckRejectsWrongPositionStaleQuoteAndWrongDelivery(t *testing.T) {
	at := time.Date(2026, 9, 7, 11, 0, 0, 0, taipei())
	for _, name := range []string{"valid", "opposite_position", "stale", "wrong_delivery", "invalid_delivery"} {
		t.Run(name, func(t *testing.T) {
			position := 1
			quote := agentpaper.MarketQuote{Contract: "TMFR1", DeliveryMonth: "202609", ObservedAt: at, Open: 100, High: 102, Low: 98, Last: 101, Verified: true}
			switch name {
			case "opposite_position":
				position = -1
			case "stale":
				quote.ObservedAt = at.Add(-6 * time.Minute)
			case "wrong_delivery":
				quote.DeliveryMonth = "202610"
			case "invalid_delivery":
				quote.DeliveryMonth = "202613"
			}
			broker := &intradayTestBroker{recordingBroker: &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(at, position, 0)}}, quote: quote}
			executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260907", TaskID: "test", Broker: broker, Journal: &recordingJournal{}, Now: func() time.Time { return at }})
			if err != nil {
				t.Fatal(err)
			}
			decision := agentpaper.Decision{Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Signal: agentpaper.SignalBinding{OpeningGapGuard: agentpaper.OpeningGapGuard{Contract: "202609"}}}
			err = executor.IntradayCheck(context.Background(), decision)
			if (err == nil) != (name == "valid") {
				t.Fatalf("err=%v", err)
			}
			if len(broker.orders) != 0 {
				t.Fatal("checking safety submitted an order")
			}
		})
	}
}

type recordingBroker struct {
	snapshots         []AccountSnapshot
	snapshotFailures  int
	orders            []AuthorizedOrder
	operations        []string
	opening           OpeningObservation
	statusFailures    int
	reconcileFailures int
	knownStatuses     map[string]OrderStatus
}

func (b *recordingBroker) ReferencePrice(context.Context, string) (float64, error) {
	b.operations = append(b.operations, "instrument")
	return 45_000, nil
}
func (b *recordingBroker) OpeningObservation(context.Context, string, string) (OpeningObservation, error) {
	b.operations = append(b.operations, "opening-observation")
	if !b.opening.ObservedAt.IsZero() {
		return b.opening, nil
	}
	return OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: time.Date(2026, 8, 14, 8, 46, 0, 0, taipei()), EvaluatedAt: time.Date(2026, 8, 14, 8, 47, 0, 0, taipei()), Open: 45_000, Close: 45_000, Completed: true}, nil
}
func (b *recordingBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	b.operations = append(b.operations, "snapshot")
	if b.snapshotFailures > 0 {
		b.snapshotFailures--
		return AccountSnapshot{}, errors.New("transient snapshot failure")
	}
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
	status := verifiedStatus(order.ClientOrderID)
	if b.knownStatuses != nil {
		b.knownStatuses[order.ClientOrderID] = status
	}
	return status, nil
}
func (b *recordingBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "status:"+id)
	if b.statusFailures > 0 {
		b.statusFailures--
		return OrderStatus{}, errors.New("transient status failure")
	}
	if status, ok := b.knownStatuses[id]; ok {
		return status, nil
	}
	return verifiedStatus(id), nil
}
func (b *recordingBroker) Reconcile(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "reconcile:"+id)
	if b.reconcileFailures > 0 {
		b.reconcileFailures--
		return OrderStatus{}, errors.New("transient reconciliation failure")
	}
	if status, ok := b.knownStatuses[id]; ok {
		return status, nil
	}
	return verifiedStatus(id), nil
}
func (b *recordingBroker) Cancel(_ context.Context, id string) (OrderStatus, error) {
	b.operations = append(b.operations, "cancel:"+id)
	return OrderStatus{ClientOrderID: id, State: "cancelled", ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}, nil
}
func (b *recordingBroker) KnownOrder(id string) bool {
	_, ok := b.knownStatuses[id]
	return ok
}
func (b *recordingBroker) Cleanup() error { return nil }

func verifiedStatus(id string) OrderStatus {
	return OrderStatus{ClientOrderID: id, State: "filled", Filled: true, ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}
}

type recordingJournal struct{ states []string }

func (j *recordingJournal) Record(_ context.Context, state string, _ map[string]any, _ time.Time) error {
	j.states = append(j.states, state)
	return nil
}

type recordingOperationLog struct{ events []operationlog.Event }

func (r *recordingOperationLog) Record(event operationlog.Event) { r.events = append(r.events, event) }

func snapshotFixture(at time.Time, position int, pnl float64) AccountSnapshot {
	return AccountSnapshot{Verified: true, AsOf: at, EquityTWD: 320_000 + pnl, AccountHighWaterTWD: 320_000, AvailableMarginTWD: 320_000 + pnl, Position: position, OrdersVerified: true, DailyRealizedPNLTWD: pnl}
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

// The entry guard is the session's hook for the Runtime evidence check: an
// error refuses the entry before the opening observation and any Broker call,
// and leaves no journal state behind.
func TestAgentExecutorEntryGuardRefusesTheEntryBeforeAnyBrokerCall(t *testing.T) {
	at := time.Date(2026, 8, 14, 8, 47, 0, 0, taipei())
	decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: "2026-08-14", Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: "qualified", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: agentTestSHA, StateSHA256: agentTestSHA}, Signal: agentpaper.SignalBinding{SignalID: "sig-test", ArtifactSHA256: agentTestSHA, RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: "2026-08-14", Contract: "202608", PriorClose: 44_900, MaximumDirectionalGapReturn: 0.02}, StrategyStopDistancePoints: 228.5, ProtectiveStopDistancePoints: 228.5}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}, Simulation: true, LiveEffect: "none"}
	for name, tc := range map[string]struct {
		guardErr error
		code     string
	}{
		"recorded invalid": {guardErr: fmt.Errorf("session entry: %w", opsruntime.ErrEventChainInvalid), code: "runtime_evidence_invalid"},
		"unverifiable":     {guardErr: errors.New("open runtime.sqlite3: permission denied"), code: "runtime_evidence_unverified"},
	} {
		t.Run(name, func(t *testing.T) {
			broker := &recordingBroker{opening: OpeningObservation{Contract: "TMFR1", DeliveryMonth: "202608", ObservedAt: at.Add(-time.Minute), EvaluatedAt: at, Open: 46_000, Close: 46_010, Completed: true}}
			journal := &recordingJournal{}
			trace := &recordingOperationLog{}
			calls := 0
			executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "agent-paper-20260814", TaskID: "qualified-day", Broker: broker, Journal: journal, OpeningObservationAt: at.Add(-time.Minute), TradingDate: "2026-08-14", OperationLog: trace, Now: func() time.Time { return at }, EntryGuard: func(context.Context) error { calls++; return tc.guardErr }})
			if err != nil {
				t.Fatal(err)
			}
			fills, openErr := executor.Open(context.Background(), decision)
			if !errors.Is(openErr, tc.guardErr) || fills != 0 || calls != 1 {
				t.Fatalf("fills=%d err=%v calls=%d", fills, openErr, calls)
			}
			if len(broker.orders) != 0 || len(journal.states) != 0 {
				t.Fatalf("a refused entry must not reach the Broker or the journal: orders=%+v states=%v", broker.orders, journal.states)
			}
			if len(trace.events) != 1 || trace.events[0].Stage != "risk.entry_guard" || trace.events[0].Status != "failed" || trace.events[0].ErrorCode != tc.code {
				t.Fatalf("the refusal must be the only Operation Log event and carry its cause: %+v", trace.events)
			}
		})
	}
}
