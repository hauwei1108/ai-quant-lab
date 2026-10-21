package agentpaperexecution

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func TestRecordAgentSessionSchedulePersistsReadOnlyTimingEvidence(t *testing.T) {
	at := time.Date(2026, 9, 3, 8, 35, 0, 0, taipei())
	trace := &recordingOperationLog{}
	decision := agentpaper.Decision{CycleID: "agent-paper-20260903", TradingDate: "2026-09-03", Strategy: agentpaper.StrategyBinding{ID: "strategy", Version: "1.0.0"}, Limits: agentpaper.Limits{MaximumContracts: 1, MaximumPlannedLossTWD: 4000}}
	recordAgentSessionSchedule(AgentSessionConfig{OperationLog: trace}, decision, at.Add(12*time.Minute), at.Add(2*time.Hour+45*time.Minute), at.Add(5*time.Hour+8*time.Minute), at)

	event := operationEvent(t, trace.events, "runtime.session_schedule")
	if event.Component != "runtime" || event.Details["eod_flat_at"] != "2026-09-03T13:43:00+08:00" || event.Details["maximum_contracts"] != 1 || event.Details["maximum_planned_loss_twd"] != float64(4000) {
		t.Fatalf("schedule event=%+v", event)
	}
	if _, err := operationlog.Normalize(event); err != nil {
		t.Fatalf("schedule evidence invalid: %v", err)
	}
}

func TestTerminalMissingAgentPaperRuntimeRecordsSafeCashPrimarySchedule(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })

	now := time.Date(2026, 8, 21, 8, 35, 0, 0, agentTaipei())
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	const releaseID = "agent-paper-safe-cash-test"
	const sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	stamp := now.Format(time.RFC3339Nano)
	if _, err = db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`,
		releaseID, "1.0.0", "canary", "workspace/releases/agent-paper.yaml", sha, sha, stamp, stamp); err != nil {
		_ = db.Close()
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}

	cycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-21", At: now})
	if err != nil {
		t.Fatal(err)
	}
	plan := loadAgentPaperPlan(t)
	if err = terminalMissingAgentPaperRuntime(ctx, store, plan, cycle, AgentEODSafetyResult{}, false, now); err != nil {
		t.Fatal(err)
	}
	status, err := store.ScheduleStatus(ctx, opsruntime.ScheduleStatusInput{CycleID: cycle.CycleID, ScheduleID: "agent-paper-aws-runtime", At: now})
	if err != nil || status.State != "terminal" {
		t.Fatalf("status=%+v err=%v", status, err)
	}
	// A repeated failure-safety trigger must remain idempotent.
	if err = terminalMissingAgentPaperRuntime(ctx, store, plan, cycle, AgentEODSafetyResult{}, false, now.Add(time.Second)); err != nil {
		t.Fatal(err)
	}

	query, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer query.Close()
	var outcome, transactionState string
	if err = query.QueryRowContext(ctx, `SELECT outcome,transaction_state FROM schedule_runs WHERE cycle_id=? AND schedule_id='agent-paper-aws-runtime'`, cycle.CycleID).Scan(&outcome, &transactionState); err != nil {
		t.Fatal(err)
	}
	if outcome != "safe_cash" || transactionState != "safe_cash" {
		t.Fatalf("outcome=%q transaction_state=%q", outcome, transactionState)
	}
}

func TestRecordAgentEODSafetyEvidenceTerminalsFailedBrokerAttempt(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 8, 21, 8, 35, 0, 0, agentTaipei())
	config, dbPath := newFailedSafetyConfig(t, now)
	safetyErr := errors.New("broker state unknown")
	if err := recordAgentEODSafetyEvidence(ctx, config, loadAgentPaperPlan(t), "agent-paper-20260821", "daily-selection", now, &AgentEODSafetyResult{TradingDate: "2026-08-21", Simulation: true, LiveEffect: "none"}, &deferredAgentJournal{}, safetyErr); err != nil {
		t.Fatal(err)
	}

	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, scheduleID := range []string{"agent-paper-failure-safety", "agent-paper-aws-runtime"} {
		var state, outcome, transactionState string
		if err = db.QueryRowContext(ctx, `SELECT state,outcome,transaction_state FROM schedule_runs WHERE schedule_id=?`, scheduleID).Scan(&state, &outcome, &transactionState); err != nil {
			t.Fatal(err)
		}
		if state != "terminal" || outcome != "failed_closed" || transactionState != "unsafe_or_unknown" {
			t.Fatalf("schedule=%s state=%q outcome=%q transaction_state=%q", scheduleID, state, outcome, transactionState)
		}
	}
}

func TestRepeatedSafetyArchivesNewEvidenceWithoutRewritingPriorTerminal(t *testing.T) {
	ctx := context.Background()
	now := time.Date(2026, 8, 21, 13, 44, 0, 0, agentTaipei())
	config, dbPath := newFailedSafetyConfig(t, now)
	for attempt := 0; attempt < 2; attempt++ {
		at := now.Add(time.Duration(attempt) * time.Minute)
		journal := &deferredAgentJournal{}
		if err := journal.Record(ctx, "agent_execution_evidence_archived", map[string]any{"attempt": attempt}, at); err != nil {
			t.Fatal(err)
		}
		result := AgentEODSafetyResult{TradingDate: "2026-08-21", Reconciled: attempt == 1, Simulation: true, LiveEffect: "none"}
		var safetyErr error
		if attempt == 0 {
			safetyErr = errors.New("first safety attempt failed")
		}
		if err := recordAgentEODSafetyEvidence(ctx, config, loadAgentPaperPlan(t), "agent-paper-20260821", "daily-selection", at, &result, journal, safetyErr); err != nil {
			t.Fatal(err)
		}
		if result.ExecutionCleanupReady != (attempt == 1) {
			t.Fatalf("attempt=%d cleanup=%v", attempt, result.ExecutionCleanupReady)
		}
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var count int
	if err := db.QueryRow(`SELECT COUNT(*) FROM runtime_events WHERE json_extract(payload_json, '$.state')='agent_execution_evidence_archived'`).Scan(&count); err != nil || count != 2 {
		t.Fatalf("count=%d err=%v", count, err)
	}
	var outcome string
	if err := db.QueryRow(`SELECT outcome FROM schedule_runs WHERE schedule_id='agent-paper-failure-safety'`).Scan(&outcome); err != nil || outcome != "failed_closed" {
		t.Fatalf("historical outcome=%s err=%v", outcome, err)
	}
}

func TestRunAgentEODSafetyPreservesEachSafetyStageFailureAndTerminalsEvidence(t *testing.T) {
	previousDelay := brokerSnapshotRetryDelay
	previousStateDelay := brokerStateRetryDelay
	brokerSnapshotRetryDelay = time.Millisecond
	brokerStateRetryDelay = time.Millisecond
	t.Cleanup(func() {
		brokerSnapshotRetryDelay = previousDelay
		brokerStateRetryDelay = previousStateDelay
	})
	for _, stage := range []string{"broker_create", "recovery", "snapshot", "close", "reconcile"} {
		t.Run(stage, func(t *testing.T) {
			now := time.Date(2026, 8, 21, 8, 35, 0, 0, agentTaipei())
			config, dbPath := newFailedSafetyConfig(t, now)
			sentinel := errors.New(stage + " failed")
			config.Now = func() time.Time { return now }
			config.newSafetyBroker = func(ShioajiBrokerConfig) (agentSafetyBroker, error) {
				if stage == "broker_create" {
					return nil, sentinel
				}
				return &ownedSafetyBroker{agentSafetyBroker: &failingAgentSafetyBroker{stage: stage, sentinel: sentinel, now: now}, owner: dailyExecutionOwner(t, config, now)}, nil
			}
			if _, err := RunAgentEODSafety(context.Background(), config); !errors.Is(err, sentinel) {
				t.Fatalf("error=%v, want preserved %v", err, sentinel)
			}
			db, err := sql.Open("sqlite", dbPath)
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()
			for _, scheduleID := range []string{"agent-paper-failure-safety", "agent-paper-aws-runtime"} {
				var state, outcome, transactionState string
				if err = db.QueryRow(`SELECT state,outcome,transaction_state FROM schedule_runs WHERE schedule_id=?`, scheduleID).Scan(&state, &outcome, &transactionState); err != nil {
					t.Fatal(err)
				}
				if state != "terminal" || outcome != "failed_closed" || transactionState != "unsafe_or_unknown" {
					t.Fatalf("schedule=%s state=%q outcome=%q transaction_state=%q", scheduleID, state, outcome, transactionState)
				}
			}
		})
	}
}

func TestAgentEODSafetyErrorPreservesSafetyAndAllEvidenceFailures(t *testing.T) {
	safetyErr := errors.New("safety failed")
	journalErr := errors.New("journal failed")
	safetyTerminalErr := errors.New("safety terminal failed")
	mainTerminalErr := errors.New("main terminal failed")
	err := agentEODSafetyError(safetyErr, errors.Join(journalErr, safetyTerminalErr, mainTerminalErr))
	for _, want := range []error{safetyErr, journalErr, safetyTerminalErr, mainTerminalErr} {
		if !errors.Is(err, want) {
			t.Fatalf("error=%v, want preserved %v", err, want)
		}
	}
}

func TestPerformAgentEODSafetyAcceptsSnapshotCapturedAfterInvocationStart(t *testing.T) {
	started := time.Date(2026, 8, 24, 12, 40, 0, 0, agentTaipei())
	snapshotAt := started.Add(2 * time.Second)
	config := AgentSessionConfig{
		RepositoryRoot: "test-repository",
		WorkspaceRoot:  "test-workspace",
		Now:            func() time.Time { return snapshotAt.Add(time.Second) },
		newSafetyBroker: func(ShioajiBrokerConfig) (agentSafetyBroker, error) {
			return &failingAgentSafetyBroker{now: snapshotAt}, nil
		},
	}
	result := AgentEODSafetyResult{TradingDate: "2026-08-24", Simulation: true, LiveEffect: "none"}
	plan := loadAgentPaperPlan(t)
	err := performAgentEODSafetyActions(context.Background(), config, plan, "agent-paper-20260824", "tmf-agent-paper-canary-operational-release", plan.Strategy.ID, plan.Strategy.Version, plan.Strategy.RequiredStage, started, &result, &deferredAgentJournal{})
	if err != nil {
		t.Fatalf("fresh snapshot captured after invocation start was rejected: %v", err)
	}
	if !result.Reconciled || result.WasOpen || result.Flattened {
		t.Fatalf("unexpected safety result: %+v", result)
	}
}

// The no-Context failure safety builds its Broker from this identity; an empty
// or malformed value would silently disable the only flatten path that works
// after recovery removed the Context.
func TestContextUnavailableIdentityIsABrokerExecutionOwner(t *testing.T) {
	// tools/broker/bin/broker.py (execution-submit) accepts an execution owner
	// matching this rule; the Risk side only requires a non-empty identity and
	// is exercised by TestFailureSafetyClosesVerifiedStalePositionWithoutActiveContext.
	if owner := regexp.MustCompile(`^[A-Za-z0-9._:-]{1,127}$`); !owner.MatchString(contextUnavailableTaskID) {
		t.Fatalf("task id %q is not a Broker execution owner", contextUnavailableTaskID)
	}
	if contextUnavailableStrategyID == "" || contextUnavailableStrategyVersion == "" || contextUnavailableStrategyStage != "paper" {
		t.Fatalf("strategy identity %q@%q stage %q", contextUnavailableStrategyID, contextUnavailableStrategyVersion, contextUnavailableStrategyStage)
	}
	root := t.TempDir()
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260824", TaskID: contextUnavailableTaskID, HostTool: &fakeHostTool{}})
	if err != nil {
		t.Fatal(err)
	}
	if broker.ExecutionTaskID() != contextUnavailableTaskID {
		t.Fatalf("task id=%q", broker.ExecutionTaskID())
	}
}

func TestSessionEntryGuardRefusesOnlyWhileTheEvidenceIsInvalid(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	store.Close()
	guard := sessionEntryGuard(dbPath)
	if err := guard(ctx); err != nil {
		t.Fatalf("a verified chain must admit the entry: %v", err)
	}
	if err := opsruntime.InvalidateChainMark(dbPath, "test: recorded invalid"); err != nil {
		t.Fatal(err)
	}
	if err := guard(ctx); !errors.Is(err, opsruntime.ErrEventChainInvalid) {
		t.Fatalf("a recorded invalid chain must refuse the entry as invalid evidence: %v", err)
	}
	if err := sessionEntryGuard(filepath.Join(t.TempDir(), "missing.sqlite3"))(ctx); err == nil || errors.Is(err, opsruntime.ErrEventChainInvalid) {
		t.Fatalf("an unreadable database must refuse the entry without claiming the evidence is invalid: %v", err)
	}
}

func TestFailureSafetyClosesVerifiedStalePositionWithoutActiveContext(t *testing.T) {
	now := time.Date(2026, 9, 7, 10, 31, 0, 0, agentTaipei())
	repositoryRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	broker := &recordingBroker{snapshots: []AccountSnapshot{
		snapshotFixture(now, -1, 0),
		snapshotFixture(now, -1, 0),
		snapshotFixture(now, -1, 0),
		snapshotFixture(now, 0, 0),
		snapshotFixture(now, 0, 0),
	}}
	trace := &recordingOperationLog{}
	config := AgentSessionConfig{
		RepositoryRoot:     repositoryRoot,
		WorkspaceRoot:      filepath.Join(repositoryRoot, "workspace"),
		DBPath:             filepath.Join(t.TempDir(), "runtime.sqlite3"),
		TaskContextPath:    filepath.Join(t.TempDir(), "missing-runtime-context.json"),
		RunningImageDigest: "test.invalid/aiql@sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
		FailureTriggered:   true,
		OperationLog:       trace,
		OperationMode:      "paper",
		Now:                func() time.Time { return now },
		newSafetyBroker: func(ShioajiBrokerConfig) (agentSafetyBroker, error) {
			return broker, nil
		},
	}

	result, runErr := RunAgentEODSafety(context.Background(), config)
	if runErr == nil {
		t.Fatal("missing Context must still make formal Evidence fail closed")
	}
	if !result.WasOpen || !result.Flattened || !result.Reconciled {
		t.Fatalf("stale position was not safely closed: result=%+v err=%v", result, runErr)
	}
	if len(broker.orders) != 1 {
		t.Fatalf("orders=%+v, want one risk-reducing close", broker.orders)
	}
	closeOrder := broker.orders[0]
	if closeOrder.PositionEffect != Close || closeOrder.Side != Buy || closeOrder.Quantity != 1 || closeOrder.PriceType != "MKT" || closeOrder.TimeInForce != "IOC" {
		t.Fatalf("unexpected recovery close: %+v", closeOrder)
	}
	if event := operationEvent(t, trace.events, "broker.snapshot.final"); event.Status != "succeeded" || event.Details["position"] != 0 {
		t.Fatalf("missing final-flat Operation Log Evidence: %+v", event)
	}
}

func TestFailureSafetyStillReducesRiskAfterDailyDeadline(t *testing.T) {
	for _, missingContext := range []bool{false, true} {
		t.Run(fmt.Sprint(missingContext), func(t *testing.T) {
			now := time.Date(2026, 9, 9, 15, 32, 0, 0, agentTaipei())
			config, _ := newFailedSafetyConfig(t, now)
			config.WorkspaceRoot = t.TempDir()
			config.Now = func() time.Time { return now }
			if missingContext {
				config.TaskContextPath = filepath.Join(t.TempDir(), "missing.json")
			}
			broker := &recordingBroker{snapshots: []AccountSnapshot{snapshotFixture(now, -1, 0), snapshotFixture(now, -1, 0), snapshotFixture(now, -1, 0), snapshotFixture(now, 0, 0), snapshotFixture(now, 0, 0)}}
			var safetyBroker agentSafetyBroker = broker
			if !missingContext {
				// A valid daily Context attributes the verified position to the
				// execution owner the Broker recorded for it.
				safetyBroker = &ownedSafetyBroker{agentSafetyBroker: broker, owner: dailyExecutionOwner(t, config, now)}
			}
			config.newSafetyBroker = func(ShioajiBrokerConfig) (agentSafetyBroker, error) { return safetyBroker, nil }
			result, err := RunAgentEODSafety(context.Background(), config)
			if !result.Flattened || !result.Reconciled || len(broker.orders) != 1 || broker.orders[0].PositionEffect != Close {
				t.Fatalf("result=%+v orders=%+v err=%v", result, broker.orders, err)
			}
			if missingContext && err == nil {
				t.Fatal("missing context must not grant formal completion")
			}
		})
	}
}

func TestEODSafetyCanFollowDailyStatusWithoutContextConflict(t *testing.T) {
	now := time.Date(2026, 9, 7, 13, 44, 11, 0, agentTaipei())
	config, _ := newFailedSafetyConfig(t, now)
	config.WorkspaceRoot = filepath.Join(t.TempDir(), "workspace")
	config.FailureTriggered = false
	config.Now = func() time.Time { return now }
	daily, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: config.RepositoryRoot, WorkspaceRoot: config.WorkspaceRoot, CycleID: "agent-paper-20260907", TaskID: "tmf-agent-paper-canary-operational-release", Now: config.Now, HostTool: &fakeHostTool{}})
	if err != nil {
		t.Fatal(err)
	}
	dailyContext, err := os.ReadFile(daily.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	config.newSafetyBroker = func(value ShioajiBrokerConfig) (agentSafetyBroker, error) {
		value.HostTool = &fakeHostTool{}
		adapter, err := NewShioajiBroker(value)
		if err != nil {
			return nil, err
		}
		return &contextSafetyBroker{failingAgentSafetyBroker: &failingAgentSafetyBroker{now: now}, adapter: adapter}, nil
	}
	result, err := RunAgentEODSafety(context.Background(), config)
	if err != nil || !result.Reconciled {
		t.Fatalf("EOD failed after a normal daily status created the shared Broker Context: result=%+v err=%v", result, err)
	}
	after, err := os.ReadFile(daily.contextPath)
	if err != nil || string(after) != string(dailyContext) {
		t.Fatalf("safety cleanup removed or changed the daily Broker Context: %v", err)
	}
}

type contextSafetyBroker struct {
	*failingAgentSafetyBroker
	adapter *ShioajiBroker
}

func (b *contextSafetyBroker) Cleanup() error { return b.adapter.Cleanup() }

type failingAgentSafetyBroker struct {
	stage         string
	sentinel      error
	now           time.Time
	snapshotCalls int
}

func (b *failingAgentSafetyBroker) ReferencePrice(context.Context, string) (float64, error) {
	return 45_000, nil
}

func (b *failingAgentSafetyBroker) OpeningObservation(context.Context, string, string) (OpeningObservation, error) {
	return OpeningObservation{}, nil
}

func (b *failingAgentSafetyBroker) Snapshot(context.Context, string) (AccountSnapshot, error) {
	b.snapshotCalls++
	switch b.stage {
	case "snapshot":
		if b.snapshotCalls == 1 {
			return AccountSnapshot{}, b.sentinel
		}
	case "close":
		if b.snapshotCalls == 3 {
			return AccountSnapshot{}, b.sentinel
		}
		return snapshotFixture(b.now, 1, 0), nil
	case "reconcile":
		if b.snapshotCalls >= 2 {
			return AccountSnapshot{}, b.sentinel
		}
	}
	return snapshotFixture(b.now, 0, 0), nil
}

func (b *failingAgentSafetyBroker) Submit(_ context.Context, order AuthorizedOrder) (OrderStatus, error) {
	return verifiedStatus(order.ClientOrderID), nil
}

func (b *failingAgentSafetyBroker) Status(_ context.Context, id string) (OrderStatus, error) {
	if b.stage == "recovery" {
		return OrderStatus{}, b.sentinel
	}
	return verifiedStatus(id), nil
}

func (b *failingAgentSafetyBroker) Reconcile(_ context.Context, id string) (OrderStatus, error) {
	return verifiedStatus(id), nil
}

func (b *failingAgentSafetyBroker) Cancel(_ context.Context, id string) (OrderStatus, error) {
	return OrderStatus{ClientOrderID: id, State: "cancelled", ExternalVerified: true}, nil
}

func (b *failingAgentSafetyBroker) KnownOrder(string) bool { return b.stage == "recovery" }
func (b *failingAgentSafetyBroker) Cleanup() error         { return nil }

func TestTerminalMissingAgentPaperRuntimeMarksUnexpectedPositionFailedClosed(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	now := time.Date(2026, 8, 21, 8, 35, 0, 0, agentTaipei())
	const releaseID = "agent-paper-unexpected-position-test"
	seedAgentPaperRelease(t, dbPath, releaseID, now)
	cycle, err := store.OpenAgentPaperCycle(ctx, opsruntime.CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-21", At: now})
	if err != nil {
		t.Fatal(err)
	}
	if err = terminalMissingAgentPaperRuntime(ctx, store, loadAgentPaperPlan(t), cycle, AgentEODSafetyResult{WasOpen: true, Flattened: true, Reconciled: true}, false, now); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var outcome, transactionState string
	if err = db.QueryRowContext(ctx, `SELECT outcome,transaction_state FROM schedule_runs WHERE cycle_id=? AND schedule_id='agent-paper-aws-runtime'`, cycle.CycleID).Scan(&outcome, &transactionState); err != nil {
		t.Fatal(err)
	}
	if outcome != "failed_closed" || transactionState != "unsafe_or_unknown" {
		t.Fatalf("outcome=%q transaction_state=%q", outcome, transactionState)
	}
}

func seedAgentPaperRelease(t *testing.T, dbPath, releaseID string, now time.Time) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	const sha = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	stamp := now.Format(time.RFC3339Nano)
	if _, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`,
		releaseID, "1.0.0", "canary", "workspace/releases/agent-paper.yaml", sha, sha, stamp, stamp); err != nil {
		t.Fatal(err)
	}
}

// newFailedSafetyConfig is a valid daily-selection Context (the shared fixture,
// with its validity window moved around now; nothing binds the Context file by
// digest) plus a canonical database that knows the Context's release, for the
// failure-safety tests that need formal Evidence after a safety attempt.
func newFailedSafetyConfig(t *testing.T, now time.Time) (AgentSessionConfig, string) {
	t.Helper()
	root, contextPath, image, _ := dailyRuntimeFixture(t)
	raw, err := os.ReadFile(contextPath)
	if err != nil {
		t.Fatal(err)
	}
	var contextValue agentpaper.DailyRuntimeContext
	if err = json.Unmarshal(raw, &contextValue); err != nil {
		t.Fatal(err)
	}
	contextValue.NotBefore, contextValue.ExpiresAt = now.Add(-time.Hour), now.Add(48*time.Hour)
	if raw, err = json.Marshal(contextValue); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(contextPath, raw, 0o600); err != nil {
		t.Fatal(err)
	}
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	seedAgentPaperRelease(t, dbPath, contextValue.OperationalReleaseID, now)
	return AgentSessionConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), DBPath: dbPath, TaskContextPath: contextPath, RunningImageDigest: image, FailureTriggered: true}, dbPath
}

func digestTestFile(t *testing.T, path string) string {
	t.Helper()
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	value := sha256.Sum256(raw)
	return hex.EncodeToString(value[:])
}

func loadAgentPaperPlan(t *testing.T) paperday.Plan {
	t.Helper()
	repositoryRoot, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	plan, _, err := paperday.LoadDaily(repositoryRoot)
	if err != nil {
		t.Fatal(err)
	}
	return plan
}

// ownedSafetyBroker reports the execution owner a real Broker would have bound
// from its execution evidence, so a valid daily Context can attribute the
// verified position to its strategy.
type ownedSafetyBroker struct {
	agentSafetyBroker
	owner string
}

func (b *ownedSafetyBroker) BindExecutionOwner(context.Context) error { return nil }
func (b *ownedSafetyBroker) ExecutionTaskID() string                  { return b.owner }

// dailyExecutionOwner is the execution task identity of the first roster
// strategy of the daily Context that config points at.
func dailyExecutionOwner(t *testing.T, config AgentSessionConfig, now time.Time) string {
	t.Helper()
	execution, _, err := agentpaper.LoadExecutionContext(config.TaskContextPath, config.RepositoryRoot, config.RunningImageDigest, now)
	if err != nil {
		t.Fatal(err)
	}
	selected, err := execution.ForDecision(agentpaper.Decision{Action: agentpaper.ActionEnter, Strategy: execution.DailyStrategies()[0].Strategy})
	if err != nil {
		t.Fatal(err)
	}
	return selected.TaskID()
}
