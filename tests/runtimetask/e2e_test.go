package runtimetasktest

import (
	"context"
	"database/sql"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeexecutor"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimetask"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
)

func TestFiniteManifestRunsRealIntegratedRuntimeForDayNightAndCrossMidnight(t *testing.T) {
	root := repositoryRoot(t)
	temp := t.TempDir()
	dbPath := filepath.Join(temp, "runtime.db")
	seedEligibleRelease(t, dbPath, "e2e-release")
	base, err := time.Parse(time.RFC3339, "2026-08-10T09:00:00+08:00")
	if err != nil {
		t.Fatal(err)
	}
	jobs := make([]map[string]any, 0, 3)
	for _, session := range []string{"day", "night", "cross_midnight"} {
		input := filepath.Join(temp, session+".json")
		if err = os.WriteFile(input, integratedFixture(session), 0o600); err != nil {
			t.Fatal(err)
		}
		jobs = append(jobs, map[string]any{"schedule_id": session, "session": session, "scheduled_at": base.Format(time.RFC3339), "lease_seconds": 60, "input_path": input, "evidence_path": filepath.Join(temp, session+"-evidence.json")})
	}
	encoded, err := json.Marshal(map[string]any{"schema_version": 1, "release_id": "e2e-release", "trading_date": "2026-08-10", "jobs": jobs})
	if err != nil {
		t.Fatal(err)
	}
	manifestPath := filepath.Join(temp, "schedule.json")
	if err = os.WriteFile(manifestPath, encoded, 0o600); err != nil {
		t.Fatal(err)
	}
	production, err := runtimeexecutor.New(runtimeexecutor.ProductionRunner{}, root)
	if err != nil {
		t.Fatal(err)
	}
	cross, err := runtimeexecutor.New(crossEngineRunner{}, root)
	if err != nil {
		t.Fatal(err)
	}
	task, err := runtimetask.New(runtimetask.Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: root, Clock: fixedClock{base}, Timer: immediateTimer{}, Executor: routingExecutor{production: production, cross: cross}})
	if err != nil {
		t.Fatal(err)
	}
	if err = task.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, session := range []string{"day", "night", "cross_midnight"} {
		wantOutcome := "no_trade"
		if session == "cross_midnight" {
			wantOutcome = "signal"
		}
		var state, outcome, artifactPath, artifactSHA string
		if err = db.QueryRow(`SELECT state,outcome,artifact_path,artifact_sha256 FROM schedule_runs WHERE schedule_id=?`, session).Scan(&state, &outcome, &artifactPath, &artifactSHA); err != nil {
			t.Fatal(err)
		}
		if state != "terminal" || outcome != wantOutcome || len(artifactSHA) != 64 {
			t.Fatalf("%s state=%s outcome=%s artifact=%s", session, state, outcome, artifactSHA)
		}
		content, readErr := os.ReadFile(artifactPath)
		if readErr != nil {
			t.Fatal(readErr)
		}
		var evidence struct {
			Result struct {
				Market  map[string]any   `json:"market"`
				Signals []map[string]any `json:"signals"`
			} `json:"result"`
		}
		if err = json.Unmarshal(content, &evidence); err != nil {
			t.Fatal(err)
		}
		if evidence.Result.Market == nil || len(evidence.Result.Signals) != 1 {
			t.Fatalf("%s did not execute the real market and strategy engine path: %#v", session, evidence.Result)
		}
	}
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }

type immediateTimer struct{}

func (immediateTimer) Wait(context.Context, time.Time) error { return nil }

type routingExecutor struct {
	production scheduler.Executor
	cross      scheduler.Executor
}

func (e routingExecutor) Execute(ctx context.Context, execution scheduler.Execution) (scheduler.TerminalResult, error) {
	if execution.Job.Session == "cross_midnight" {
		return e.cross.Execute(ctx, execution)
	}
	return e.production.Execute(ctx, execution)
}

// crossEngineRunner 使用實際 Go Strategy Engine 的固定跨午夜輸入，避開目前仍為
// backtested 的正式策略生命週期；它不改寫 Strategy State 或放寬 Gate。
type crossEngineRunner struct{}

func (crossEngineRunner) Run(ctx context.Context, request integratedruntime.Request) (runtime.RunResult, error) {
	strategyResult, err := strategyengine.New().Evaluate(ctx, crossEngineRequest())
	if err != nil {
		return runtime.RunResult{}, err
	}
	direction := 0
	if strategyResult.Signal.RawSignal == "long" {
		direction = 1
	} else if strategyResult.Signal.RawSignal == "short" {
		direction = -1
	}
	if direction == 0 {
		return runtime.RunResult{}, fmt.Errorf("cross-session fixture did not produce a signal")
	}
	at, err := time.Parse(time.RFC3339, "2026-08-10T23:30:00+08:00")
	if err != nil {
		return runtime.RunResult{}, err
	}
	lease, err := json.Marshal(map[string]any{
		"schema_version": 1, "lease_id": "cross-e2e-lease", "lease_version": "1",
		"issued_at": "2026-08-10T00:00:00+08:00", "expires_at": "2026-08-11T00:00:00+08:00",
		"session": "cross_midnight", "strategy_allocations": []map[string]any{{"strategy_id": "cross-engine", "strategy_version": "1", "weight_bps": 10000}},
		"risk_budget": map[string]any{"max_contracts": 1}, "no_trade": false,
		"invalidation_conditions": []map[string]any{{"code": "offline", "description": "test"}},
	})
	if err != nil {
		return runtime.RunResult{}, err
	}
	target := direction
	replay := runtime.NewReplayAdapter(runtime.ReplayConfig{
		Market:         runtime.MarketFrame{FrameID: "cross-engine-market", Product: "TMF", Session: "cross_midnight", AsOf: strategyResult.AsOf},
		Signals:        []runtime.StrategySignal{{StrategyID: "cross-engine", StrategyVersion: "1", Direction: direction, RawSignal: strategyResult.Signal.RawSignal, EffectiveSignal: strategyResult.Signal.RawSignal}},
		Risk:           runtime.RiskDecision{Allowed: true, ReasonCode: "offline_cross_engine"},
		Receipt:        runtime.ExecutionReceipt{OrderID: "cross-engine-order", Target: target, FilledContracts: target, ReasonCode: "offline_fill"},
		Reconciliation: runtime.ReconciliationResult{ActualPosition: target, Reconciled: true, ReasonCode: "offline_reconciled"},
		TargetOverride: &target,
	})
	return runtime.Run(ctx, runtime.RunInput{CycleID: "cross-engine-runtime", At: at, LeaseJSON: lease, EvidencePath: request.EvidencePath, Ports: replay.Ports(), Evidence: runtime.ImmutableEvidencePublisher{}})
}

func crossEngineRequest() strategyengine.Request {
	returns := []float64{0.001, -0.001, 0.002, -0.002, 0.001, 0.050}
	observations := make([]strategyengine.Observation, 0, len(returns))
	for index, dailyReturn := range returns {
		openPrice := 1000.0
		closePrice := openPrice * (1 + dailyReturn)
		highPrice := math.Max(openPrice, closePrice) + 2
		lowPrice := math.Min(openPrice, closePrice) - 2
		nearContract := "202001"
		openInterest := 5000.0
		expiry := 20
		lastTradingDay := "2020-02-20"
		observations = append(observations, strategyengine.Observation{Date: fmt.Sprintf("2020-01-%02d", index+1), Complete: true, NearContract: &nearContract, NearOpenInterest: &openInterest, VerifiedLastTradingDay: &lastTradingDay, TradingDaysToLastTradingDay: &expiry, OpenByContract: map[string]float64{nearContract: openPrice}, HighByContract: map[string]float64{nearContract: highPrice}, LowByContract: map[string]float64{nearContract: lowPrice}, CloseByContract: map[string]float64{nearContract: closePrice}, RegimeDirection: "Sideway", RegimeVolatility: "Normal"})
	}
	nextDayTrading := true
	return strategyengine.Request{EngineID: strategyengine.DayPriceShockCrossSessionEngineID, AsOf: observations[len(observations)-1].Date, Inputs: strategyengine.StrategyInputs{TermStructure: strategyengine.TermStructureEvidence{Observations: observations}, Regime: strategyengine.RegimeEvidence{Eligibility: []strategyengine.RegimeRule{{Direction: "Sideway", Volatility: []string{"Normal"}, AllowedPositions: []string{"long", "short"}}}}, Session: strategyengine.SessionEvidence{NextCalendarDayTrading: &nextDayTrading}, Details: strategyengine.StrategyDetails{PriceShock: &strategyengine.PriceShockParameters{ReferenceObservations: 5, MinimumReferenceObservations: 3, ShockPercentile: 0.8, ATRLookback: 3, MinimumTrueRangeATRRatio: 0.5, MinimumTradingDaysToLastTradingDay: 1}}}}
}

func integratedFixture(session string) []byte {
	allocations := []any{}
	configurations := []any{}
	maxContracts, noTrade := 0, true
	if session == "day" {
		allocations = []any{map[string]any{"strategy_id": "tmf-prior-day-price-shock-intraday-reversal", "strategy_version": "0.1.0", "weight_bps": 10000}}
		configurations = []any{map[string]any{"id": "tmf-prior-day-price-shock-intraday-reversal", "version": "0.1.0", "definition_path": "strategies/library/tmf-prior-day-price-shock-intraday-reversal/0.1.0.yaml", "config_path": "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml"}}
		maxContracts, noTrade = 1, false
	}
	if session == "night" {
		allocations = []any{map[string]any{"strategy_id": "tmf-day-price-shock-night-reversal", "strategy_version": "0.1.0", "weight_bps": 10000}}
		configurations = []any{map[string]any{"id": "tmf-day-price-shock-night-reversal", "version": "0.1.0", "definition_path": "strategies/library/tmf-day-price-shock-night-reversal/0.1.0.yaml", "config_path": "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml"}}
		maxContracts, noTrade = 1, false
	}
	if session == "cross_midnight" {
		allocations = []any{map[string]any{"strategy_id": "tmf-day-price-shock-cross-session-reversal", "strategy_version": "0.1.0", "weight_bps": 10000}}
		configurations = []any{map[string]any{"id": "tmf-day-price-shock-cross-session-reversal", "version": "0.1.0", "definition_path": "strategies/library/tmf-day-price-shock-cross-session-reversal/0.1.0.yaml", "config_path": "workspace/research/cycles/research-20260730-nightly/tmf-sideway-high-price-shock-baseline.yaml"}}
		maxContracts, noTrade = 1, false
	}
	value := map[string]any{"cycle_id": "runtime-" + session, "at": "2026-07-30T20:00:00+08:00", "policy_lease": map[string]any{"schema_version": 1, "lease_id": "lease-" + session, "lease_version": "1", "issued_at": "2026-07-30T00:00:00+08:00", "expires_at": "2026-07-31T00:00:00+08:00", "session": session, "strategy_allocations": allocations, "risk_budget": map[string]any{"max_contracts": maxContracts}, "no_trade": noTrade, "invalidation_conditions": []map[string]any{{"code": "offline", "description": "test"}}}, "product": "TMF", "strategy_configurations": configurations, "replay": map[string]any{"portfolio_target": 0, "risk_decision": map[string]any{"allowed": true, "reason_code": "offline"}, "simulated_receipt": map[string]any{"order_id": "order-" + session, "target": 0, "filled_contracts": 0, "reason_code": "offline"}, "simulated_reconciliation": map[string]any{"actual_position": 0, "reconciled": true, "reason_code": "offline"}}}
	encoded, _ := json.Marshal(value)
	return encoded
}
func seedEligibleRelease(t *testing.T, dbPath, releaseID string) {
	t.Helper()
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, releaseID, "offline", "offline.yaml", strings.Repeat("0", 64), strings.Repeat("0", 64), "2026-08-10T08:00:00+08:00", "2026-08-10T08:00:00+08:00")
	if err != nil {
		t.Fatal(err)
	}
}
func repositoryRoot(t *testing.T) string {
	t.Helper()
	current, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for {
		if _, err = os.Stat(filepath.Join(current, "go.mod")); err == nil {
			return current
		}
		parent := filepath.Dir(current)
		if parent == current {
			t.Fatal("repository root not found")
		}
		current = parent
	}
}
