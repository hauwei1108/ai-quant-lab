package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"flag"
	"fmt"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"gopkg.in/yaml.v3"
)

var nativeTrialContext = flag.String("trial-qa-context", "", "read-only frozen Trial Context for isolated native QA")
var nativeTrialRoot = flag.String("trial-qa-root", "", "exact image repository root")
var nativeTrialImage = flag.String("trial-qa-image", "", "verified image digest supplied by the native Host collector")
var nativeTrialDate = flag.String("trial-qa-date", "", "bound logical trading date; never the real observation clock")

type nativeTrialClock struct{ at time.Time }

func (c *nativeTrialClock) Now() time.Time                             { return c.at }
func (c *nativeTrialClock) Wait(_ context.Context, at time.Time) error { c.at = at; return nil }

type nativeTrialReview struct{}

func (nativeTrialReview) Decision(context.Context, time.Time) (agentpaper.Decision, error) {
	return agentpaper.Decision{Action: agentpaper.ActionFlatten, Rationale: "QA advice must not change the frozen exit"}, nil
}

type nativeTrialJournal struct{ events []map[string]any }

func (j *nativeTrialJournal) Record(_ context.Context, stage string, details map[string]any, at time.Time) error {
	j.events = append(j.events, map[string]any{"stage": stage, "details": details, "logical_at": at})
	return nil
}

type nativeTrialBroker struct {
	clock       *nativeTrialClock
	date        string
	position    int
	stopAt      time.Time
	stopLoss    float64
	orders      []AuthorizedOrder
	closeAt     time.Time
	failedClose bool
	statuses    map[string]OrderStatus
}

func (b *nativeTrialBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45000, nil
}
func (b *nativeTrialBroker) IntradayQuote(context.Context) (agentpaper.MarketQuote, error) {
	return agentpaper.MarketQuote{Contract: "TMFR1", DeliveryMonth: b.clock.at.Format("200601"), ObservedAt: b.clock.at, Verified: true, Open: 45000, High: 45010, Low: 44990, Last: 45000}, nil
}
func (b *nativeTrialBroker) OpeningObservation(context.Context, string, string) (OpeningObservation, error) {
	return OpeningObservation{Contract: "TMFR1", DeliveryMonth: b.clock.at.Format("200601"), ObservedAt: b.clock.at.Add(-time.Minute), EvaluatedAt: b.clock.at, Open: 45000, Close: 45000, Completed: true}, nil
}
func (b *nativeTrialBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	value := snapshotFixture(b.clock.at, b.position, 0)
	if b.position != 0 && !b.stopAt.IsZero() && !b.clock.at.Before(b.stopAt) {
		value.DailyUnrealizedPNLTWD = -b.stopLoss
	}
	return value, nil
}
func (b *nativeTrialBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	b.orders = append(b.orders, order)
	if b.statuses == nil {
		b.statuses = map[string]OrderStatus{}
	}
	if order.PositionEffect == Close && b.failedClose {
		b.failedClose = false
		status := verifiedStatus(order.ClientOrderID)
		status.State = "cancelled"
		status.Filled = false
		b.statuses[order.ClientOrderID] = status
		return status, nil
	}
	if order.PositionEffect == Open {
		b.position = 1
		if order.Side == Sell {
			b.position = -1
		}
	} else {
		b.position = 0
		b.closeAt = b.clock.at
	}
	status := verifiedStatus(order.ClientOrderID)
	b.statuses[order.ClientOrderID] = status
	return status, nil
}
func (b *nativeTrialBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	return b.statuses[id], nil
}
func (b *nativeTrialBroker) Reconcile(_ context.Context, id string) (OrderStatus, error) {
	return b.statuses[id], nil
}
func (b *nativeTrialBroker) Cancel(_ context.Context, id string) (OrderStatus, error) {
	return OrderStatus{ClientOrderID: id, State: "cancelled", ExternalVerified: true, RequestSHA256: agentTestSHA, LastEventSHA256: agentTestSHA}, nil
}
func (b *nativeTrialBroker) KnownOrder(id string) bool { _, ok := b.statuses[id]; return ok }
func (b *nativeTrialBroker) Cleanup() error            { return nil }

// This binary has no real Broker implementation in its execution path. The Host
// also runs it without network, Broker/Secret mounts or a formal database.
func TestNativeFrozenTrialSession(t *testing.T) {
	if *nativeTrialContext == "" {
		t.Skip("native Host must supply the immutable Trial Context")
	}
	oldOrderDelay, oldSnapshotDelay := brokerStateRetryDelay, brokerSnapshotRetryDelay
	brokerStateRetryDelay, brokerSnapshotRetryDelay = 0, 0
	defer func() { brokerStateRetryDelay, brokerSnapshotRetryDelay = oldOrderDelay, oldSnapshotDelay }()
	day, err := time.ParseInLocation(time.DateOnly, *nativeTrialDate, paperday.Taipei())
	if err != nil {
		t.Fatal(err)
	}
	loaded, contextSHA, err := agentpaper.LoadExecutionContext(*nativeTrialContext, *nativeTrialRoot, *nativeTrialImage, day.Add(8*time.Hour+15*time.Minute))
	if err != nil || !loaded.IsTrial() {
		t.Fatalf("actual frozen Trial Context rejected: %v", err)
	}
	profile, err := paperday.LoadExecutionProfile(*nativeTrialRoot, loaded)
	if err != nil {
		t.Fatal(err)
	}
	plan := profile.Plan()
	if plan.Phases.Close.PrimaryFlattenAt != (paperday.ClockTime{Hour: 13, Minute: 43}) || plan.Phases.Close.IndependentSafetyAt != (paperday.ClockTime{Hour: 13, Minute: 44}) || !plan.Phases.IntradayDecision.AdviceOnly {
		t.Fatal("trial exit/advice profile changed")
	}
	inputHandoff := nativeTrialInputHandoff(t, loaded, contextSHA, day)
	var results []map[string]any
	for _, name := range []string{"long_eod", "short_eod", "protective_stop", "cash", "backup_safety"} {
		t.Run(name, func(t *testing.T) {
			clock := &nativeTrialClock{at: day.Add(8*time.Hour + 35*time.Minute)}
			journal := &nativeTrialJournal{}
			broker := &nativeTrialBroker{clock: clock, date: *nativeTrialDate, stopLoss: loaded.MaximumPlannedLossTWD() - loaded.RoundTripCostsTWD()}
			if name == "protective_stop" {
				broker.stopAt = day.Add(10 * time.Hour)
			}
			if name == "backup_safety" {
				broker.failedClose = true
			}
			executor, err := NewAgentExecutor(AgentExecutorConfig{CycleID: "qa-agent-paper-" + day.Format("20060102"), TaskID: loaded.TaskID(), Broker: broker, Journal: journal, OpeningObservationAt: day.Add(8*time.Hour + 46*time.Minute), Now: clock.Now, MaximumPlannedLossTWD: loaded.MaximumPlannedLossTWD(), RoundTripCostsTWD: loaded.RoundTripCostsTWD(), EligibleStrategyStage: loaded.StrategyStage()})
			if err != nil {
				t.Fatal(err)
			}
			decision := agentpaper.Decision{TradingDate: *nativeTrialDate, Phase: agentpaper.PhasePremarket, Action: agentpaper.ActionEnter, Side: agentpaper.SideBuy, Strategy: agentpaper.StrategyBinding{ID: loaded.StrategyID(), Version: loaded.StrategyVersion(), Stage: loaded.StrategyStage()}, Signal: agentpaper.SignalBinding{RawSignal: "long", EffectiveSignal: "long", OpeningGapGuard: agentpaper.OpeningGapGuard{ExecutionDate: *nativeTrialDate, Contract: day.Format("200601"), PriorClose: 45000, MaximumDirectionalGapReturn: 0.1}, StrategyStopDistancePoints: broker.stopLoss / 10, ProtectiveStopDistancePoints: broker.stopLoss / 10}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: loaded.MaximumPlannedLossTWD()}, Simulation: true, LiveEffect: "none"}
			if name == "short_eod" {
				decision.Side = agentpaper.SideSell
				decision.Signal.RawSignal = "short"
				decision.Signal.EffectiveSignal = "short"
			}
			if name == "cash" {
				decision.Action = agentpaper.ActionCash
				decision.Side = ""
				decision.Strategy = agentpaper.StrategyBinding{}
				decision.Signal = agentpaper.SignalBinding{}
			}
			session, err := agentpaper.NewSession(agentpaper.SessionDependencies{Executor: executor, Review: nativeTrialReview{}, Clock: clock, Observer: journal})
			if err != nil {
				t.Fatal(err)
			}
			result, err := session.Run(context.Background(), agentpaper.SessionRequest{Premarket: decision, OpenAt: plan.Phases.Session.EarliestEntryAt.On(day, paperday.Taipei()), ReviewAt: plan.Phases.IntradayDecision.ApplyAt.On(day, paperday.Taipei()), CloseAt: plan.Phases.Close.PrimaryFlattenAt.On(day, paperday.Taipei()), PollInterval: time.Minute, IntradayAdviceOnly: true})
			var independent *AgentEODSafetyResult
			if name == "backup_safety" {
				if err == nil || broker.position == 0 {
					t.Fatal("primary close failure was not reproduced")
				}
				clock.at = plan.Phases.Close.IndependentSafetyAt.On(day, paperday.Taipei())
				independent = &AgentEODSafetyResult{TradingDate: *nativeTrialDate, Simulation: true, LiveEffect: "none"}
				config := AgentSessionConfig{RepositoryRoot: *nativeTrialRoot, WorkspaceRoot: *nativeTrialRoot + "/workspace", TaskContextPath: *nativeTrialContext, RunningImageDigest: *nativeTrialImage, Now: clock.Now, newSafetyBroker: func(ShioajiBrokerConfig) (agentSafetyBroker, error) { return broker, nil }}
				err = performBoundAgentEODSafetyActions(context.Background(), config, "qa-agent-paper-"+day.Format("20060102"), clock.Now(), independent, journal)
				if err != nil || !independent.WasOpen || !independent.Flattened || !independent.Reconciled || broker.position != 0 || !broker.closeAt.Equal(clock.Now()) {
					t.Fatalf("independent safety failed: %+v %v", independent, err)
				}
			}
			if err != nil || broker.position != 0 || name != "backup_safety" && (!result.EndOfDayFlat || !result.Reconciled) {
				t.Fatalf("session unsafe: %+v %v", result, err)
			}
			wantedOrders := 2
			if name == "backup_safety" {
				wantedOrders = 3
			}
			if name == "cash" {
				wantedOrders = 0
			}
			if len(broker.orders) != wantedOrders {
				t.Fatalf("orders=%d want=%d", len(broker.orders), wantedOrders)
			}
			if name == "long_eod" || name == "short_eod" {
				if !broker.closeAt.Equal(plan.Phases.Close.PrimaryFlattenAt.On(day, paperday.Taipei())) {
					t.Fatalf("advice changed the frozen exit: %v", broker.closeAt)
				}
			}
			if name == "protective_stop" && !broker.closeAt.Equal(broker.stopAt) {
				t.Fatalf("stop was delayed: %v", broker.closeAt)
			}
			raw, _ := json.Marshal(journal.events)
			sum := sha256.Sum256(raw)
			results = append(results, map[string]any{"case": name, "result": result, "independent_safety": independent, "order_count": len(broker.orders), "event_count": len(journal.events), "trace_sha256": hex.EncodeToString(sum[:]), "logical_close_at": broker.closeAt})
		})
	}
	value, _ := json.Marshal(map[string]any{"context_sha256": contextSHA, "strategy_id": loaded.StrategyID(), "strategy_version": loaded.StrategyVersion(), "maximum_planned_loss_twd": loaded.MaximumPlannedLossTWD(), "cost_buffer_twd": loaded.RoundTripCostsTWD(), "clock": "simulated", "broker": "fake_only", "input_handoff": inputHandoff, "cases": results})
	fmt.Println("AIQL_NATIVE_TRIAL_TRACE " + string(value))
}

// Exercise the real capture/worker/handoff with exact source bindings. Only
// market rows and the Host Tool response are fixtures, under a disposable root.
func nativeTrialInputHandoff(t *testing.T, loaded agentpaper.ExecutionContext, contextSHA string, day time.Time) map[string]any {
	t.Helper()
	root := t.TempDir()
	raw, err := os.ReadFile(*nativeTrialContext)
	if err != nil {
		t.Fatal(err)
	}
	var trial agentpaper.TrialRuntimeContext
	if err = json.Unmarshal(raw, &trial); err != nil {
		t.Fatal(err)
	}
	contextPath := filepath.Join(root, "context.json")
	if err = os.WriteFile(contextPath, raw, 0600); err != nil {
		t.Fatal(err)
	}
	paths := []string{paperday.TrialPlanPath, "rules/calendars/taifex-" + day.Format("2006") + ".json", "strategies/library/" + loaded.StrategyID() + "/" + loaded.StrategyVersion() + ".yaml", "strategies/state/" + loaded.StrategyID() + "/" + loaded.StrategyVersion() + ".json", trial.PaperSignalConfigReference.Path, trial.QualificationReference.Path}
	for _, relative := range []string{"workspace/decisions/2026-08-29-qualified-single-day-paper-queue.md", "workspace/automation/contracts/qualified-single-day-paper-trial-queue-1.0.0.yaml", "workspace/decisions/2026-09-01-provisional-paper-opportunity-activation.md", "workspace/automation/contracts/provisional-paper-roster-1.0.0.yaml"} {
		if _, statErr := os.Stat(filepath.Join(*nativeTrialRoot, filepath.FromSlash(relative))); statErr == nil {
			paths = append(paths, relative)
		}
	}
	admissionRaw, err := os.ReadFile(filepath.Join(*nativeTrialRoot, filepath.FromSlash(trial.QualificationReference.Path)))
	if err != nil {
		t.Fatal(err)
	}
	var admission struct {
		Assessment struct {
			DataContractReference agentpaper.EvidenceReference `yaml:"data_contract_reference"`
		} `yaml:"assessment"`
	}
	if err = yaml.Unmarshal(admissionRaw, &admission); err != nil {
		t.Fatal(err)
	}
	if admission.Assessment.DataContractReference.Path != "" {
		paths = append(paths, admission.Assessment.DataContractReference.Path)
	}
	for _, relative := range paths {
		copyInputSnapshotFixture(t, *nativeTrialRoot, root, relative)
	}
	for _, relative := range loaded.MarketEvidenceRoots() {
		if err = writeImmutable(filepath.Join(root, filepath.FromSlash(relative), "fixture.json"), []byte("{}\n")); err != nil {
			t.Fatal(err)
		}
	}
	workspace := filepath.Join(root, "workspace")
	at := day.Add(8*time.Hour + 20*time.Minute)
	newBroker := func(config ShioajiBrokerConfig) (*ShioajiBroker, error) {
		if config.TaskID != loaded.TaskID() {
			return nil, fmt.Errorf("capture used another task")
		}
		output := filepath.Join(workspace, "risk", "snapshots", config.CycleID+"-simulation-"+at.Format("20060102T150405.000000000")+".json")
		snapshot := simulationSnapshot{SourceTool: "broker", Verified: true, Simulation: true, AsOf: at.Format(time.RFC3339Nano), SchemaVersion: 1, SnapshotID: "native-qa-fake-only", Environment: "simulation", AvailableMargin: paperriskCapitalTWD, Equity: paperriskCapitalTWD, EquityAmount: paperriskCapitalTWD, IdentifiersRedacted: true, ActiveStopConditions: []string{}, OrdersVerified: true, Positions: []simulationPosition{}}
		encoded, _ := json.Marshal(snapshot)
		if err := writeImmutable(output, encoded); err != nil {
			return nil, err
		}
		relative, relErr := filepath.Rel(workspace, output)
		if relErr != nil {
			return nil, relErr
		}
		envelope, _ := json.Marshal(map[string]any{"schema_version": "1", "tool": "broker", "command": "simulation-snapshot", "status": "ok", "data": map[string]any{"production_accessed": false, "artifact": filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)}})
		config.HostTool = &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: envelope}}}
		return NewShioajiBroker(config)
	}
	inputPath := filepath.Join(workspace, "automation", "native-input.json")
	snapshot, inputSHA, err := captureAgentPaperInput(context.Background(), AgentInputConfig{RepositoryRoot: root, WorkspaceRoot: workspace, TaskContextPath: contextPath, RunningImageDigest: *nativeTrialImage, Phase: agentpaper.PhasePremarket, MarketBundleSHA256: contextSHA, Output: inputPath, PreserveBrokerContext: true, Now: func() time.Time { return at }}, newBroker)
	if err != nil {
		t.Fatalf("frozen capture failed: %v", err)
	}
	decisionPath := filepath.Join(root, "output", "decision.json")
	// Runtime intents belong to the daily roster only; the single-strategy
	// Trial must not be judged through that path.
	if _, err = paperday.RunDecisionWorker(context.Background(), paperday.WorkerConfig{RepositoryRoot: root, TaskContextPath: contextPath, RunningImageDigest: *nativeTrialImage, InputPath: inputPath, OutputPath: decisionPath, Phase: agentpaper.PhasePremarket, Mode: paperday.ProposalModeRuntime, Now: func() time.Time { return at }}); err == nil {
		t.Fatal("runtime mode was accepted for the Trial Context")
	}
	proposal, err := paperday.RunDecisionWorker(context.Background(), paperday.WorkerConfig{RepositoryRoot: root, TaskContextPath: contextPath, RunningImageDigest: *nativeTrialImage, InputPath: inputPath, OutputPath: decisionPath, Phase: agentpaper.PhasePremarket, Mode: paperday.ProposalModeFallback, Now: func() time.Time { return at }})
	if err != nil || proposal.Action != agentpaper.ActionCash {
		t.Fatalf("frozen proposal failed: %+v %v", proposal, err)
	}
	profile, err := paperday.LoadExecutionProfile(root, loaded)
	if err != nil {
		t.Fatal(err)
	}
	handoff, err := paperday.NewHandoff(profile.Plan(), loaded, contextSHA, root, *nativeTrialImage, func() time.Time { return day.Add(8*time.Hour + 35*time.Minute) })
	if err != nil {
		t.Fatal(err)
	}
	receipt, err := handoff.Accept(inputPath, decisionPath, contextPath, "")
	if err != nil || receipt.InputSHA256 != inputSHA {
		t.Fatalf("frozen handoff failed: %+v %v", receipt, err)
	}
	if _, err = os.Stat(filepath.Join(workspace, "automation", "agent-paper-broker-context.json")); err != nil {
		t.Fatal(err)
	}
	return map[string]any{"capture_passed": true, "worker_fallback_passed": true, "handoff_accepted": true, "context_sha256": contextSHA, "task_id": loaded.TaskID(), "strategy": snapshot.Strategy, "market_roots": snapshot.MarketRoots, "input_sha256": inputSHA, "broker": "fake_host_tool_only", "market_data": "synthetic_fixture_only", "receipt": receipt}
}
