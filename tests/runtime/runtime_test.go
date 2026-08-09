package runtime_test

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

func TestReadOnlyPortsAreOpenAndCarryIntegrationMetadata(t *testing.T) {
	t.Parallel()
	market := externalReadOnlyMarket{}
	signals := externalReadOnlySignals{}
	var ports runtime.Ports
	ports.Market = market
	ports.Signals = signals
	if ports.Market == nil || ports.Signals == nil {
		t.Fatal("唯讀 ports 未能由 runtime package 外實作")
	}
	frame, err := ports.Market.Snapshot(context.Background(), policylease.Lease{})
	if err != nil {
		t.Fatal(err)
	}
	calculated, err := ports.Signals.Calculate(context.Background(), frame, nil)
	if err != nil {
		t.Fatal(err)
	}
	if frame.Product != "TMF" || frame.Session != "day" || frame.AsOf != "2026-08-09" || len(frame.Evidence) != 1 {
		t.Fatalf("MarketFrame metadata = %#v", frame)
	}
	if len(calculated) != 1 || calculated[0].StrategyID != "alpha" || calculated[0].RawSignal != "long" || calculated[0].EffectiveSignal != "flat" || len(calculated[0].Evidence) != 1 {
		t.Fatalf("StrategySignal metadata = %#v", calculated)
	}
}

type externalReadOnlyMarket struct{}

func (externalReadOnlyMarket) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return runtime.MarketFrame{FrameID: "market-day", Product: "TMF", Session: "day", AsOf: "2026-08-09", Evidence: []runtime.SourceEvidence{{Type: "market_snapshot", Path: "workspace/data/day.json", SHA256: "abc"}}}, nil
}

type externalReadOnlySignals struct{}

func (externalReadOnlySignals) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 0, RawSignal: "long", EffectiveSignal: "flat", Evidence: []runtime.SourceEvidence{{Type: "strategy_evaluate", Path: "workspace/research/evaluate.json", SHA256: "def"}}}}, nil
}

func TestRunRequiredScenariosReachCompleted(t *testing.T) {
	t.Parallel()

	cases := []struct {
		name        string
		lease       []byte
		at          string
		config      runtime.ReplayConfig
		wantOutcome string
		wantTarget  int
		wantCalls   runtime.ReplayCallCounts
		wantOrder   []runtime.ReplayStep
	}{
		{
			name:        "day approved fill",
			lease:       leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}}),
			at:          "2026-08-10T09:00:00+08:00",
			config:      replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1),
			wantOutcome: "reconciled", wantTarget: 1,
			wantCalls: runtime.ReplayCallCounts{Market: 1, Signals: 1, Portfolio: 1, Risk: 1, Submit: 1, Reconcile: 1},
			wantOrder: []runtime.ReplayStep{runtime.ReplayMarket, runtime.ReplaySignals, runtime.ReplayPortfolio, runtime.ReplayRisk, runtime.ReplaySubmit, runtime.ReplayReconcile},
		},
		{
			name:        "night explicit no trade",
			lease:       leaseJSON(t, "night", true, 0, nil),
			at:          "2026-08-10T20:00:00+08:00",
			config:      replayConfig("night", nil, false, 0),
			wantOutcome: "no_trade", wantTarget: 0,
			wantCalls: runtime.ReplayCallCounts{Reconcile: 1},
			wantOrder: []runtime.ReplayStep{runtime.ReplayReconcile},
		},
		{
			name:        "cross midnight risk reject",
			lease:       leaseJSON(t, "cross_midnight", false, 1, []allocation{{"alpha", "1", 10000}}),
			at:          "2026-08-10T23:30:00+08:00",
			config:      replayConfig("cross_midnight", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: -1}}, false, -1),
			wantOutcome: "risk_rejected", wantTarget: -1,
			wantCalls: runtime.ReplayCallCounts{Market: 1, Signals: 1, Portfolio: 1, Risk: 1, Reconcile: 1},
			wantOrder: []runtime.ReplayStep{runtime.ReplayMarket, runtime.ReplaySignals, runtime.ReplayPortfolio, runtime.ReplayRisk, runtime.ReplayReconcile},
		},
		{
			name:        "weighted conflict becomes cash",
			lease:       leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 5000}, {"beta", "1", 5000}}),
			at:          "2026-08-10T09:00:00+08:00",
			config:      replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}, {StrategyID: "beta", StrategyVersion: "1", Direction: -1}}, true, 0),
			wantOutcome: "no_trade", wantTarget: 0,
			wantCalls: runtime.ReplayCallCounts{Market: 1, Signals: 1, Portfolio: 1, Reconcile: 1},
			wantOrder: []runtime.ReplayStep{runtime.ReplayMarket, runtime.ReplaySignals, runtime.ReplayPortfolio, runtime.ReplayReconcile},
		},
	}
	cases[2].config.Reconciliation.ActualPosition = 0

	for _, tc := range cases {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			replay := runtime.NewReplayAdapter(tc.config)
			result, err := runtime.Run(context.Background(), runtime.RunInput{
				CycleID:      "cycle-" + tc.name,
				At:           mustParse(t, tc.at),
				LeaseJSON:    tc.lease,
				EvidencePath: tc.name + ".json",
				Ports:        replay.Ports(),
				Evidence:     runtime.NewMemoryEvidencePublisher(),
			})
			if err != nil {
				t.Fatalf("Run() error = %v", err)
			}
			if result.Outcome != tc.wantOutcome || result.Target != tc.wantTarget {
				t.Fatalf("result = %#v", result)
			}
			if result.Cycle.State != "completed" {
				t.Fatalf("cycle state = %q", result.Cycle.State)
			}
			if got := replay.CallCounts(); got != tc.wantCalls {
				t.Fatalf("calls = %#v, want %#v", got, tc.wantCalls)
			}
			if got := replay.CallOrder(); !reflect.DeepEqual(got, tc.wantOrder) {
				t.Fatalf("order=%v want=%v", got, tc.wantOrder)
			}
			order := replay.CallOrder()
			if len(order) > 0 {
				order[0] = "mutated"
			}
			if got := replay.CallOrder(); !reflect.DeepEqual(got, tc.wantOrder) {
				t.Fatalf("CallOrder leaked mutable state: %v", got)
			}
			if !containsEvent(result.Cycle.Events, "reconciled") || result.Reconciliation == nil {
				t.Fatalf("reconciliation missing: %#v", result)
			}
			if result.RuntimeMode != "offline_rehearsal" || result.OperationalEffect != "none" || result.NewRisk || result.RiskAccess || result.BrokerAccess || result.CanaryEligible {
				t.Fatalf("offline assertions missing: %#v", result)
			}
		})
	}
}

func TestRunFailsClosedBeforeExecution(t *testing.T) {
	t.Parallel()
	baseLease := leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}})
	cases := []struct {
		name   string
		at     string
		config runtime.ReplayConfig
		lease  []byte
		ports  runtime.ReplayCallCounts
	}{
		{"expired lease", "2026-08-11T00:30:00+08:00", replayConfig("day", nil, true, 1), baseLease, runtime.ReplayCallCounts{}},
		{"risk bypass protection", "2026-08-10T09:00:00+08:00", replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1), leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}}), runtime.ReplayCallCounts{Market: 1, Signals: 1, Portfolio: 1}},
		{"receipt mismatch", "2026-08-10T09:00:00+08:00", replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1), baseLease, runtime.ReplayCallCounts{Market: 1, Signals: 1, Portfolio: 1, Risk: 1, Submit: 1}},
	}
	cases[1].config.TargetOverride = intPtr(-1)
	cases[2].config.Receipt.FilledContracts = 0

	for _, tc := range cases {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			replay := runtime.NewReplayAdapter(tc.config)
			result, err := runtime.Run(context.Background(), runtime.RunInput{CycleID: "failure-" + tc.name, At: mustParse(t, tc.at), LeaseJSON: tc.lease, EvidencePath: "failure.json", Ports: replay.Ports(), Evidence: runtime.NewMemoryEvidencePublisher()})
			if err == nil {
				t.Fatal("Run() error = nil")
			}
			if result.Cycle.State != "failed" {
				t.Fatalf("cycle state = %q", result.Cycle.State)
			}
			if got := replay.CallCounts(); got != tc.ports {
				t.Fatalf("calls = %#v, want %#v", got, tc.ports)
			}
		})
	}
}

func TestRunHandlesSinkFailureAndImmutableReplay(t *testing.T) {
	t.Parallel()
	lease := leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}})
	input := func(publisher runtime.EvidencePublisher) runtime.RunInput {
		replay := runtime.NewReplayAdapter(replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1))
		return runtime.RunInput{CycleID: "immutable", At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: lease, EvidencePath: "same.json", Ports: replay.Ports(), Evidence: publisher}
	}
	if result, err := runtime.Run(context.Background(), input(runtime.NewFailingMemoryEvidencePublisher(errors.New("sink unavailable")))); err == nil || result.Cycle.State != "reconciled" || !result.GovernancePending {
		t.Fatalf("sink failure result=%#v err=%v", result, err)
	}

	memory := runtime.NewMemoryEvidencePublisher()
	first, err := runtime.Run(context.Background(), input(memory))
	if err != nil || first.Evidence.Replayed {
		t.Fatalf("first result=%#v err=%v", first, err)
	}
	second, err := runtime.Run(context.Background(), input(memory))
	if err != nil || !second.Evidence.Replayed {
		t.Fatalf("replay result=%#v err=%v", second, err)
	}
	different := input(memory)
	different.CycleID = "different-cycle"
	if _, err := runtime.Run(context.Background(), different); err == nil {
		t.Fatal("conflicting immutable replay succeeded")
	}
}

func TestImmutableEvidencePublisherRejectsNonTemporaryDirectRun(t *testing.T) {
	t.Parallel()
	path := filepath.Join(repoRoot, "phase-1a-forbidden-evidence-test.json")
	if _, err := os.Lstat(path); err == nil {
		t.Skip("保留既有檔案，不以測試覆寫")
	}
	replay := runtime.NewReplayAdapter(replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1))
	result, err := runtime.Run(context.Background(), runtime.RunInput{CycleID: "forbidden-evidence", At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}}), EvidencePath: path, Ports: replay.Ports(), Evidence: runtime.ImmutableEvidencePublisher{}})
	if err == nil || result.Cycle.State != "reconciled" || !result.GovernancePending {
		t.Fatalf("result=%#v err=%v", result, err)
	}
	if _, err := os.Lstat(path); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("forbidden artifact state: %v", err)
	}
}

func TestImmutableEvidenceMatchesCompletedAuditSnapshot(t *testing.T) {
	t.Parallel()
	path := filepath.Join(t.TempDir(), "evidence.json")
	replay := runtime.NewReplayAdapter(replayConfig("day", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}, true, 1))
	result, err := runtime.Run(context.Background(), runtime.RunInput{CycleID: "audit-cycle", At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}}), EvidencePath: path, Ports: replay.Ports(), Evidence: runtime.ImmutableEvidencePublisher{}})
	if err != nil {
		t.Fatal(err)
	}
	content, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var document map[string]any
	if err := json.Unmarshal(content, &document); err != nil {
		t.Fatal(err)
	}
	value := document["result"].(map[string]any)
	if value["at"] != result.At || value["reconciliation"].(map[string]any)["actual_position"].(float64) != float64(result.Reconciliation.ActualPosition) {
		t.Fatalf("audit value=%#v result=%#v", value, result)
	}
	cycle := value["cycle"].(map[string]any)
	if cycle["state"] != result.Cycle.State {
		t.Fatalf("cycle=%#v", cycle)
	}
	events := cycle["events"].([]any)
	if len(events) != len(result.Cycle.Events) {
		t.Fatalf("events=%#v", events)
	}
	for index, raw := range events {
		if raw.(map[string]any)["sequence"].(float64) != float64(index+1) {
			t.Fatalf("sequence=%#v", raw)
		}
	}
}

func TestRunRejectsInvalidSignalsCancellationAndDependencyFailure(t *testing.T) {
	t.Parallel()
	lease := leaseJSON(t, "day", false, 1, []allocation{{"alpha", "1", 10000}})
	invalid := []struct {
		name    string
		signals []runtime.StrategySignal
	}{
		{"missing", nil},
		{"duplicate", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 1}, {StrategyID: "alpha", StrategyVersion: "1", Direction: 1}}},
		{"unexpected", []runtime.StrategySignal{{StrategyID: "beta", StrategyVersion: "1", Direction: 1}}},
		{"direction outside range", []runtime.StrategySignal{{StrategyID: "alpha", StrategyVersion: "1", Direction: 2}}},
	}
	for _, tc := range invalid {
		tc := tc
		t.Run(tc.name, func(t *testing.T) {
			replay := runtime.NewReplayAdapter(replayConfig("day", tc.signals, true, 1))
			result, err := runtime.Run(context.Background(), runtime.RunInput{CycleID: "invalid-" + tc.name, At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: lease, EvidencePath: "invalid.json", Ports: replay.Ports(), Evidence: runtime.NewMemoryEvidencePublisher()})
			if err == nil || result.Cycle.State != "failed" {
				t.Fatalf("result=%#v err=%v", result, err)
			}
			if calls := replay.CallCounts(); calls.Submit != 0 || calls.Reconcile != 0 || calls.Risk != 0 {
				t.Fatalf("downstream calls=%#v", calls)
			}
		})
	}

	t.Run("cancelled context", func(t *testing.T) {
		replay := runtime.NewReplayAdapter(replayConfig("day", nil, true, 1))
		ctx, cancel := context.WithCancel(context.Background())
		cancel()
		result, err := runtime.Run(ctx, runtime.RunInput{CycleID: "cancelled", At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: lease, EvidencePath: "cancelled.json", Ports: replay.Ports(), Evidence: runtime.NewMemoryEvidencePublisher()})
		if err == nil || result.Cycle.State != "failed" || replay.CallCounts() != (runtime.ReplayCallCounts{}) {
			t.Fatalf("result=%#v err=%v calls=%#v", result, err, replay.CallCounts())
		}
	})

	t.Run("market dependency failure", func(t *testing.T) {
		replay := runtime.NewReplayAdapter(replayConfig("day", nil, true, 1))
		replay = runtime.NewReplayAdapter(runtime.ReplayConfig{Market: runtime.MarketFrame{FrameID: "frame-day", Session: "day"}, Failures: map[runtime.ReplayStep]error{runtime.ReplayMarket: errors.New("market unavailable")}})
		result, err := runtime.Run(context.Background(), runtime.RunInput{CycleID: "dependency", At: mustParse(t, "2026-08-10T09:00:00+08:00"), LeaseJSON: lease, EvidencePath: "dependency.json", Ports: replay.Ports(), Evidence: runtime.NewMemoryEvidencePublisher()})
		if err == nil || result.Cycle.State != "failed" || replay.CallCounts() != (runtime.ReplayCallCounts{Market: 1}) {
			t.Fatalf("result=%#v err=%v calls=%#v", result, err, replay.CallCounts())
		}
	})
}

type allocation struct {
	ID, Version string
	Weight      int
}

func leaseJSON(t *testing.T, session string, noTrade bool, max int, allocations []allocation) []byte {
	t.Helper()
	items := make([]map[string]any, 0, len(allocations))
	for _, a := range allocations {
		items = append(items, map[string]any{"strategy_id": a.ID, "strategy_version": a.Version, "weight_bps": a.Weight})
	}
	value := map[string]any{
		"schema_version": 1, "lease_id": "lease-" + session, "lease_version": "1", "issued_at": "2026-08-10T00:00:00+08:00", "expires_at": "2026-08-11T00:00:00+08:00", "session": session,
		"strategy_allocations": items, "risk_budget": map[string]any{"max_contracts": max}, "no_trade": noTrade,
		"invalidation_conditions": []map[string]any{{"code": "always", "description": "test"}},
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}

func replayConfig(session string, signals []runtime.StrategySignal, allowed bool, fill int) runtime.ReplayConfig {
	return runtime.ReplayConfig{Market: runtime.MarketFrame{FrameID: "frame-" + session, Session: session}, Signals: signals, Risk: runtime.RiskDecision{Allowed: allowed, ReasonCode: "offline_test"}, Receipt: runtime.ExecutionReceipt{OrderID: "order-1", Target: fill, FilledContracts: fill, ReasonCode: "offline_fill"}, Reconciliation: runtime.ReconciliationResult{ActualPosition: fill, Reconciled: true, ReasonCode: "offline_reconciled"}}
}
func containsEvent(events []runtime.CycleEvent, eventType string) bool {
	for _, event := range events {
		if event.Type == eventType {
			return true
		}
	}
	return false
}
func mustParse(t *testing.T, value string) time.Time {
	t.Helper()
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		t.Fatal(err)
	}
	return parsed
}
func intPtr(v int) *int { return &v }
