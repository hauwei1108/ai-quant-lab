package schedulertest

import (
	"context"
	"database/sql"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
)

func TestRunExecutesDueRequiredSessionsOnceAndFailsClosedWhenLeaseExpires(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "scheduler.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "scheduler-release")
	base := mustTime("2026-08-10T09:00:00+08:00")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "scheduler-release", TradingDate: "2026-08-10", At: base})
	if err != nil {
		t.Fatal(err)
	}
	clock := &testClock{value: base}
	executor := &testExecutor{clock: clock}
	runner, err := scheduler.New(store, clock, executor)
	if err != nil {
		t.Fatal(err)
	}
	jobs := []scheduler.Job{
		{CycleID: cycle.CycleID, ScheduleID: "day", Session: "day", ScheduledAt: base, Lease: time.Minute},
		{CycleID: cycle.CycleID, ScheduleID: "night", Session: "night", ScheduledAt: base, Lease: time.Minute},
		{CycleID: cycle.CycleID, ScheduleID: "cross", Session: "cross_midnight", ScheduledAt: base, Lease: time.Minute},
		{CycleID: cycle.CycleID, ScheduleID: "future", Session: "day", ScheduledAt: base.Add(time.Minute), Lease: time.Minute},
	}
	first, err := runner.Run(context.Background(), jobs)
	if err != nil {
		t.Fatal(err)
	}
	if first.Executed != 3 || first.NotDue != 1 || executor.calls != 3 {
		t.Fatalf("first = %#v calls=%d", first, executor.calls)
	}
	second, err := runner.Run(context.Background(), jobs)
	if err != nil {
		t.Fatal(err)
	}
	if second.Duplicate != 3 || executor.calls != 3 {
		t.Fatalf("second = %#v calls=%d", second, executor.calls)
	}

	clock.value = base.Add(2 * time.Minute)
	executor.advance = 2 * time.Minute
	expiring := scheduler.Job{CycleID: cycle.CycleID, ScheduleID: "expired", Session: "day", ScheduledAt: base, Lease: time.Minute}
	result, err := runner.Run(context.Background(), []scheduler.Job{expiring})
	if !errors.Is(err, opsruntime.ErrExpired) || result.Expired != 1 {
		t.Fatalf("result=%#v err=%v", result, err)
	}
}

func seedEligibleRelease(t *testing.T, dbPath, releaseID string) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	timestamp := "2026-08-10T08:00:00+08:00"
	if _, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, releaseID, "offline-test", "offline-test.yaml", strings.Repeat("0", 64), strings.Repeat("0", 64), timestamp, timestamp); err != nil {
		t.Fatal(err)
	}
}

type testClock struct{ value time.Time }

func (c *testClock) Now() time.Time { return c.value }

type testExecutor struct {
	calls   int
	advance time.Duration
	clock   *testClock
}

func (e *testExecutor) Execute(_ context.Context, _ scheduler.Execution) (scheduler.TerminalResult, error) {
	e.calls++
	e.clock.value = e.clock.value.Add(e.advance)
	return scheduler.TerminalResult{Outcome: "no_trade", TransactionState: "transaction_safe", GovernanceState: "development"}, nil
}
func mustTime(value string) time.Time {
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		panic(err)
	}
	return parsed
}
