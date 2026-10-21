package cloudruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func seedChainEvents(t *testing.T, dbPath string) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	timestamp := "2026-08-10T08:00:00+08:00"
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, "offline-release", "offline-test", "offline-test.yaml", strings.Repeat("0", 64), strings.Repeat("0", 64), timestamp, timestamp)
	if closeErr := db.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	at := time.Date(2026, 8, 10, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	opened, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "offline-host", ScheduledAt: at, At: at, Lease: time.Minute}); err != nil {
		t.Fatal(err)
	}
}

func execChainSQL(t *testing.T, dbPath string, statements ...string) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err = db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

func waitForHealth(t *testing.T, healthPath string, want func(Health) bool, why string) Health {
	t.Helper()
	var health Health
	for range 500 {
		content, readErr := os.ReadFile(healthPath)
		if readErr == nil && json.Unmarshal(content, &health) == nil && want(health) {
			return health
		}
		time.Sleep(10 * time.Millisecond)
	}
	t.Fatalf("%s: last health %+v", why, health)
	return health
}

func TestCheckFailsClosedWhenTheRecordedMarkDoesNotMatchTheChain(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json"), InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	seedChainEvents(t, dbPath)
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	mark, found, err := opsruntime.ReadChainMark(dbPath)
	if err != nil || !found || mark.Sequence != 2 {
		t.Fatalf("check did not record the verified mark: %+v found=%v err=%v", mark, found, err)
	}
	drifted := `{"schema_version":1,"event_sequence":2,"event_hash":"` + strings.Repeat("f", 64) + `","event_count":2,"verified_at":"2026-10-21T00:00:00Z"}`
	if err = os.WriteFile(opsruntime.ChainMarkPath(dbPath), []byte(drifted), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity for a drifted mark", err)
	}
	// The writable check recorded the finding, so the check keeps failing even
	// after the drifted mark itself is gone.
	if record, found, _ := opsruntime.ReadChainMark(dbPath); !found || !record.Invalid {
		t.Fatalf("a drifted mark must be recorded as a definitive failure: %+v found=%v", record, found)
	}
	if err = os.Remove(opsruntime.ChainMarkPath(dbPath)); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity while the record stands", err)
	}
}

// A definitive failure is recorded beside the database; the health file is
// observability only, so a stale health record never passes or fails the check
// on its own.
func TestCheckFailsClosedUnderAnInvalidRecordUntilAnOperatorRemovesIt(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	healthPath := filepath.Join(directory, "health.json")
	host, err := New(Config{Environment: EnvironmentPaper, DBPath: dbPath, HealthPath: healthPath, InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err = opsruntime.InvalidateChainMark(dbPath, "integrity_check reported a damaged index"); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity under an invalid record", err)
	}
	if err = os.Remove(opsruntime.ChainInvalidPath(dbPath)); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatalf("the check must verify again once the operator removed the record: %v", err)
	}
	if err = writeHealth(healthPath, Health{SchemaVersion: healthSchemaVersion, Environment: EnvironmentPaper, State: "integrity_failed", CheckedAt: "2026-10-21T05:30:00Z", SQLiteIntegrity: "invalid", LiveEffect: "none"}); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatalf("a stale health record is not the fail-closed channel: %v", err)
	}
}

// Only a definitive result (an integrity_check output row, an invalid chain)
// is recorded beside the database; a transient error is not.
func TestRecordDefinitiveFailureIgnoresTransientErrors(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json"), InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	seedChainEvents(t, dbPath)
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err = host.recordDefinitiveFailure(fmt.Errorf("%w: %v", ErrIntegrity, errors.New("database is locked"))); err != nil {
		t.Fatal(err)
	}
	if mark, found, _ := opsruntime.ReadChainMark(dbPath); !found || mark.Invalid {
		t.Fatalf("a transient error must not invalidate the store: %+v found=%v", mark, found)
	}
	if err = host.recordDefinitiveFailure(fmt.Errorf("%w: %w: %s", ErrIntegrity, errIntegrityResult, "row 7 missing from index")); err != nil {
		t.Fatal(err)
	}
	if mark, found, _ := opsruntime.ReadChainMark(dbPath); !found || !mark.Invalid || !strings.Contains(mark.Reason, "row 7 missing from index") {
		t.Fatalf("an integrity_check result must be recorded: %+v found=%v", mark, found)
	}
}

func TestRunRepeatsFullVerificationAndRecordsAFailureForTheHealthCheck(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	healthPath := filepath.Join(directory, "run", "health.json")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: healthPath, InitializeIfMissing: true, fullVerifyEvery: 20 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- host.Run(ctx) }()
	waitForHealth(t, healthPath, func(h Health) bool { return h.State == "ready" && h.SQLiteIntegrity == "verified" }, "startup verification")
	execChainSQL(t, dbPath, `INSERT INTO runtime_events(event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES('event-1','test','{}',NULL,'bad-event-hash','2026-08-11T00:00:00Z')`)
	waitForHealth(t, healthPath, func(h Health) bool { return h.State == "integrity_failed" && h.SQLiteIntegrity == "invalid" }, "daily verification must record the failure")
	if _, err = host.Check(ctx); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("health check err=%v, want ErrIntegrity", err)
	}
	if mark, found, markErr := opsruntime.ReadChainMark(dbPath); markErr != nil || !found || !mark.Invalid {
		t.Fatalf("the daily failure must be recorded beside the database: %+v found=%v err=%v", mark, found, markErr)
	}
	cancel()
	if err = <-done; err != nil {
		t.Fatalf("run must stop cleanly on cancel even after a recorded failure: %v", err)
	}
}

// Corruption inside the prefix the mark vouches for passes the incremental
// check by design; the daily full verification finds it, records it, and from
// then on the incremental check fails closed too.
func TestRunRecordsAPrefixCorruptionTheIncrementalCheckTrusted(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	healthPath := filepath.Join(directory, "health.json")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: healthPath, InitializeIfMissing: true, fullVerifyEvery: 20 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	seedChainEvents(t, dbPath)
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	execChainSQL(t, dbPath, "DROP TRIGGER runtime_events_no_update", `UPDATE runtime_events SET payload_json='{"tampered":true}' WHERE event_sequence=1`)
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatalf("the incremental check trusts the verified prefix by design: %v", err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- host.Run(ctx) }()
	waitForHealth(t, healthPath, func(h Health) bool { return h.State == "integrity_failed" && h.SQLiteIntegrity == "invalid" }, "the full verification must find the prefix corruption")
	if _, err = host.Check(ctx); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("health check err=%v, want ErrIntegrity once the corruption is recorded", err)
	}
	if mark, found, _ := opsruntime.ReadChainMark(dbPath); !found || !mark.Invalid || !strings.Contains(mark.Reason, "row 1") {
		t.Fatalf("record=%+v found=%v", mark, found)
	}
	cancel()
	if err = <-done; err != nil {
		t.Fatalf("run must stop cleanly on cancel: %v", err)
	}
}

// A definitive failure at start keeps the host up with a failing health check,
// so cancel, flatten, Snapshot and Reconcile can still reach the container; any
// other startup error still stops the host so the restart re-verifies.
func TestRunStaysUpOnADefinitiveStartupFailure(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	healthPath := filepath.Join(directory, "health.json")
	host, err := New(Config{Environment: EnvironmentPaper, DBPath: dbPath, HealthPath: healthPath, InitializeIfMissing: true, fullVerifyEvery: time.Hour})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	seedChainEvents(t, dbPath)
	if err = opsruntime.InvalidateChainMark(dbPath, "integrity_check reported a damaged index"); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- host.Run(ctx) }()
	waitForHealth(t, healthPath, func(h Health) bool { return h.State == "integrity_failed" && h.SQLiteIntegrity == "invalid" }, "startup must report the recorded failure")
	if _, err = host.Check(ctx); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("health check err=%v, want ErrIntegrity", err)
	}
	select {
	case err = <-done:
		t.Fatalf("the host stopped on a definitive startup failure: %v", err)
	case <-time.After(150 * time.Millisecond):
	}
	cancel()
	if err = <-done; err != nil {
		t.Fatalf("run must stop cleanly on cancel: %v", err)
	}
	missing, err := New(Config{Environment: EnvironmentPaper, DBPath: filepath.Join(directory, "absent.sqlite3"), HealthPath: filepath.Join(directory, "absent-health.json")})
	if err != nil {
		t.Fatal(err)
	}
	if err = missing.Run(context.Background()); !errors.Is(err, ErrMissingDatabase) {
		t.Fatalf("a non-definitive startup error must still stop the host: %v", err)
	}
}

func TestNextFullVerificationIsTheNextFiveThirtyTaipei(t *testing.T) {
	cases := map[string]string{
		"2026-10-21T05:29:00+08:00": "2026-10-21T05:30:00+08:00",
		"2026-10-21T05:30:00+08:00": "2026-10-22T05:30:00+08:00",
		"2026-10-21T13:45:00+08:00": "2026-10-22T05:30:00+08:00",
	}
	for now, want := range cases {
		current, _ := time.Parse(time.RFC3339, now)
		expected, _ := time.Parse(time.RFC3339, want)
		host := &Host{config: Config{Now: func() time.Time { return current }}}
		if got := host.untilNextFullVerification(); got != expected.Sub(current) {
			t.Fatalf("now=%s next=%v want %v", now, got, expected.Sub(current))
		}
	}
}

// A chain failure the store could not record (its sidecar write failed) wraps
// the store's sentinel, so the host treats it as definitive: it records the
// finding itself when it can and, when that fails too, Run stops instead of
// running on with a failure nobody can see.
func TestAStoreChainFailureWithoutARecordIsDefinitiveAndStopsWhenUnrecordable(t *testing.T) {
	storeErr := fmt.Errorf("recover cloud runtime store: %w", fmt.Errorf("%w (event chain: row 1 does not match its hash or its predecessor); the invalid record was not written: %w", opsruntime.ErrEventChainInvalid, errors.New("no space left on device")))
	if !definitiveFailure(storeErr) {
		t.Fatal("a chain failure whose record was not written must still be definitive")
	}
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json"), InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if err = host.recordDefinitiveFailure(storeErr); err != nil {
		t.Fatalf("the host records the finding when it can: %v", err)
	}
	if mark, found, _ := opsruntime.ReadChainMark(dbPath); !found || !mark.Invalid || !strings.Contains(mark.Reason, "row 1") {
		t.Fatalf("record=%+v found=%v", mark, found)
	}
	unwritable, err := New(Config{Environment: EnvironmentDevelopment, DBPath: filepath.Join(directory, "missing", "runtime.sqlite3"), HealthPath: filepath.Join(directory, "health.json")})
	if err != nil {
		t.Fatal(err)
	}
	if err = unwritable.recordDefinitiveFailure(storeErr); err == nil {
		t.Fatal("a record that cannot be written must be reported so Run stops the host")
	}
}
