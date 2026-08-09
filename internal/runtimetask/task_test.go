package runtimetask

import (
	"context"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/scheduler"
)

func TestRunLoadsOnceRunsAllRequiredSessionsAndSuppressesTerminalRestart(t *testing.T) {
	base := mustTime("2026-08-10T09:00:00+08:00")
	dbPath := filepath.Join(t.TempDir(), "runtime.db")
	seedRelease(t, dbPath, "runtime-release")
	manifestPath := writeManifest(t, `{"schema_version":1,"release_id":"runtime-release","trading_date":"2026-08-10","jobs":[`+
		`{"schedule_id":"day","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"day.json","evidence_path":"C:/temp/day.json"},`+
		`{"schedule_id":"night","session":"night","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"night.json","evidence_path":"C:/temp/night.json"},`+
		`{"schedule_id":"cross","session":"cross_midnight","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"cross.json","evidence_path":"C:/temp/cross.json"}]}`)
	executor := &fakeExecutor{}
	config := Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: t.TempDir(), Clock: fixedClock{base}, Timer: immediateTimer{}, Executor: executor}
	first, err := New(config)
	if err != nil {
		t.Fatal(err)
	}
	if err = first.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if executor.calls != 3 {
		t.Fatalf("calls = %d", executor.calls)
	}
	second, err := New(config)
	if err != nil {
		t.Fatal(err)
	}
	if err = second.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if executor.calls != 3 {
		t.Fatalf("terminal jobs repeated: calls = %d", executor.calls)
	}
}

func TestRunDoesNotReloadManifestBetweenTimedJobs(t *testing.T) {
	base := mustTime("2026-08-10T09:00:00+08:00")
	dbPath := filepath.Join(t.TempDir(), "runtime.db")
	seedRelease(t, dbPath, "runtime-release")
	manifestPath := writeManifest(t, `{"schema_version":1,"release_id":"runtime-release","trading_date":"2026-08-10","jobs":[`+
		`{"schedule_id":"first","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"first.json","evidence_path":"C:/temp/first.json"},`+
		`{"schedule_id":"second","session":"night","scheduled_at":"2026-08-10T09:01:00+08:00","lease_seconds":60,"input_path":"second.json","evidence_path":"C:/temp/second.json"}]}`)
	executor := &fakeExecutor{}
	task, err := New(Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: t.TempDir(), Clock: fixedClock{base.Add(time.Minute)}, Timer: &corruptingTimer{path: manifestPath}, Executor: executor})
	if err != nil {
		t.Fatal(err)
	}
	if err = task.Run(context.Background()); err != nil {
		t.Fatal(err)
	}
	if executor.calls != 2 {
		t.Fatalf("manifest was reloaded between jobs: calls = %d", executor.calls)
	}
}

func TestRunFailsClosedForActiveAndExpiredClaim(t *testing.T) {
	base := mustTime("2026-08-10T09:00:00+08:00")
	for _, state := range []string{"active", "expired"} {
		t.Run(state, func(t *testing.T) {
			dbPath := filepath.Join(t.TempDir(), "runtime.db")
			seedRelease(t, dbPath, "runtime-release")
			store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
			if err != nil {
				t.Fatal(err)
			}
			cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "runtime-release", TradingDate: "2026-08-10", At: base})
			if err != nil {
				t.Fatal(err)
			}
			lease := time.Minute
			if state == "expired" {
				lease = 15 * time.Second
			}
			if _, err = store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Claimant: "test", Attempt: 1, ScheduledAt: base, At: base, Lease: lease}); err != nil {
				t.Fatal(err)
			}
			if err = store.Close(); err != nil {
				t.Fatal(err)
			}
			manifestPath := writeManifest(t, `{"schema_version":1,"release_id":"runtime-release","trading_date":"2026-08-10","jobs":[{"schedule_id":"day","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"day.json","evidence_path":"C:/temp/day.json"}]}`)
			task, err := New(Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: t.TempDir(), Clock: fixedClock{base.Add(time.Minute)}, Timer: immediateTimer{}, Executor: &fakeExecutor{}})
			if err != nil {
				t.Fatal(err)
			}
			if err = task.Run(context.Background()); err == nil {
				t.Fatal("active or expired claim was accepted")
			}
		})
	}
}

func TestRunFailsClosedWhenRecoveredEventChainIsInvalid(t *testing.T) {
	base := mustTime("2026-08-10T09:00:00+08:00")
	dbPath := filepath.Join(t.TempDir(), "runtime.db")
	seedRelease(t, dbPath, "runtime-release")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "runtime-release", TradingDate: "2026-08-10", At: base}); err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("DROP TRIGGER runtime_events_no_update"); err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("UPDATE runtime_events SET event_hash='corrupt'"); err != nil {
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	manifestPath := writeManifest(t, `{"schema_version":1,"release_id":"runtime-release","trading_date":"2026-08-10","jobs":[{"schedule_id":"day","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"day.json","evidence_path":"C:/temp/day.json"}]}`)
	task, err := New(Config{ManifestPath: manifestPath, DBPath: dbPath, RepositoryRoot: t.TempDir(), Clock: fixedClock{base}, Timer: immediateTimer{}, Executor: &fakeExecutor{}})
	if err != nil {
		t.Fatal(err)
	}
	if err = task.Run(context.Background()); err == nil {
		t.Fatal("corrupt event chain was accepted")
	}
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }

type immediateTimer struct{}

func (immediateTimer) Wait(context.Context, time.Time) error { return nil }

type corruptingTimer struct {
	path  string
	calls int
}

func (t *corruptingTimer) Wait(context.Context, time.Time) error {
	t.calls++
	if t.calls == 1 {
		return os.WriteFile(t.path, []byte(`{"invalid":true}`), 0o600)
	}
	return nil
}

type fakeExecutor struct{ calls int }

func (f *fakeExecutor) Execute(context.Context, scheduler.Execution) (scheduler.TerminalResult, error) {
	f.calls++
	return scheduler.TerminalResult{Outcome: "no_trade", TransactionState: "transaction_safe", GovernanceState: "development"}, nil
}
func writeManifest(t *testing.T, content string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "manifest.json")
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}
func seedRelease(t *testing.T, dbPath, releaseID string) {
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
	timestamp := "2026-08-10T08:00:00+08:00"
	if _, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, releaseID, "offline", "offline.yaml", strings.Repeat("0", 64), strings.Repeat("0", 64), timestamp, timestamp); err != nil {
		t.Fatal(err)
	}
}
func mustTime(value string) time.Time {
	result, err := time.Parse(time.RFC3339, value)
	if err != nil {
		panic(fmt.Sprintf("%v", err))
	}
	return result
}
