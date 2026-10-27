package opsruntimetest

import (
	"context"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// readMark reads the recorded state the store keeps beside its database file:
// the invalid record when one exists, otherwise the verification mark.
func readMark(t *testing.T, dbPath string) (opsruntime.ChainMark, bool) {
	t.Helper()
	mark, found, err := opsruntime.ReadChainMark(dbPath)
	if err != nil {
		t.Fatal(err)
	}
	return mark, found
}

// readMarkFile decodes the verification mark file itself, whatever the invalid
// record says.
func readMarkFile(t *testing.T, dbPath string) opsruntime.ChainMark {
	t.Helper()
	content, err := os.ReadFile(opsruntime.ChainMarkPath(dbPath))
	if err != nil {
		t.Fatal(err)
	}
	var mark opsruntime.ChainMark
	if err = json.Unmarshal(content, &mark); err != nil {
		t.Fatal(err)
	}
	return mark
}

func execRaw(t *testing.T, dbPath string, statements ...string) {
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

// twoEventStore opens a store with one cycle and one claim recorded, which is
// two chained runtime events.
func twoEventStore(t *testing.T) (*opsruntime.Store, string) {
	t.Helper()
	dbPath := filepath.Join(t.TempDir(), "marks.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	seedEligibleRelease(t, dbPath, "offline-release")
	opened, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at("2026-08-10T08:45:00+08:00")})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "offline-host", ScheduledAt: at("2026-08-10T09:00:00+08:00"), At: at("2026-08-10T09:00:00+08:00"), Lease: time.Minute}); err != nil {
		t.Fatal(err)
	}
	return store, dbPath
}

func TestRecoverRecordsTheVerifiedMarkAndAdvancesItWithNewEvents(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, found := readMark(t, dbPath); found {
		t.Fatal("a mark must come from a verification, not from recording events")
	}
	recovery, err := store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 2 {
		t.Fatalf("recovery=%+v err=%v", recovery, err)
	}
	mark, found := readMark(t, dbPath)
	if !found || mark.Sequence != 2 || mark.Count != 2 || len(mark.Hash) != 64 || mark.VerifiedAt == "" || mark.Invalid {
		t.Fatalf("mark=%+v found=%v", mark, found)
	}
	if _, err = store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-11", At: at("2026-08-11T08:45:00+08:00")}); err != nil {
		t.Fatal(err)
	}
	recovery, err = store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 3 {
		t.Fatalf("recovery after append=%+v err=%v", recovery, err)
	}
	advanced, _ := readMark(t, dbPath)
	if advanced.Sequence != 3 || advanced.Count != 3 || advanced.Hash == mark.Hash {
		t.Fatalf("mark did not advance: %+v", advanced)
	}
	full, err := store.RecoverFull(context.Background())
	if err != nil || !full.IntegrityVerified || full.EventCount != 3 {
		t.Fatalf("full recovery=%+v err=%v", full, err)
	}
	if _, err = os.Stat(opsruntime.ChainInvalidPath(dbPath)); !os.IsNotExist(err) {
		t.Fatalf("a valid store must not carry an invalid record: %v", err)
	}
}

// The mark is a cache beside the database, not a schema change: the migration
// set stays the one an older image verifies, so a rollback to that image still
// opens a store this version has verified.
func TestTheMarkLeavesTheSchemaAndMigrationsUntouched(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var migrations, tables int
	if err = db.QueryRow("SELECT COUNT(*) FROM schema_migrations").Scan(&migrations); err != nil || migrations != 3 {
		t.Fatalf("schema_migrations rows=%d err=%v, want the three migrations an older image knows", migrations, err)
	}
	if err = db.QueryRow("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name LIKE '%chain_mark%'").Scan(&tables); err != nil || tables != 0 {
		t.Fatalf("chain mark tables=%d err=%v", tables, err)
	}
	if _, err = os.Stat(opsruntime.ChainMarkPath(dbPath)); err != nil {
		t.Fatalf("the mark must live beside the database: %v", err)
	}
}

// A marked row that disappeared or was rewritten means the verified prefix was
// truncated or changed. Both passes fail closed, the failure is recorded beside
// the database, and the mark file keeps what had been verified, so a rebuilt
// container re-verifying whatever rows remain cannot make the store valid.
func TestRecoverFailsClosedWhenTheMarkedRowChangedOrDisappeared(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	marked := readMarkFile(t, dbPath)
	execRaw(t, dbPath, "DROP TRIGGER runtime_events_no_update", "UPDATE runtime_events SET event_hash='"+strings.Repeat("f", 64)+"' WHERE event_sequence=2")
	recovery, err := store.Recover(context.Background())
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("changed marked row must fail closed: %+v err=%v", recovery, err)
	}
	record, found := readMark(t, dbPath)
	if !found || !record.Invalid || !strings.Contains(record.Reason, "verified row 2") {
		t.Fatalf("the failure must be recorded: %+v found=%v", record, found)
	}
	full, err := store.RecoverFull(context.Background())
	if err != nil || full.IntegrityVerified {
		t.Fatalf("full verification must also fail: %+v err=%v", full, err)
	}
	if after := readMarkFile(t, dbPath); after != marked {
		t.Fatalf("a failing pass must not rewrite the mark: %+v -> %+v", marked, after)
	}

	store2, dbPath2 := twoEventStore(t)
	if _, err := store2.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	marked2 := readMarkFile(t, dbPath2)
	execRaw(t, dbPath2, "DROP TRIGGER runtime_events_no_delete", "DELETE FROM runtime_events WHERE event_sequence=2")
	recovery, err = store2.Recover(context.Background())
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("missing marked row must fail closed: %+v err=%v", recovery, err)
	}
	full, err = store2.RecoverFull(context.Background())
	if err != nil || full.IntegrityVerified {
		t.Fatalf("full verification of a truncated chain=%+v err=%v", full, err)
	}
	if record, _ := readMark(t, dbPath2); !record.Invalid {
		t.Fatalf("the truncation must be recorded: %+v", record)
	}
	if after := readMarkFile(t, dbPath2); after != marked2 {
		t.Fatalf("the mark of a truncated chain must stay: %+v -> %+v", marked2, after)
	}
}

// Corruption inside the prefix the mark vouched for is only visible to a full
// pass. The full pass records it, and from then on the incremental pass fails
// closed too instead of trusting the stale mark until the next day.
func TestRecoverFullRecordsAPrefixCorruptionTheIncrementalPassTrusted(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	execRaw(t, dbPath, "DROP TRIGGER runtime_events_no_update", `UPDATE runtime_events SET payload_json='{"tampered":true}' WHERE event_sequence=1`)
	incremental, err := store.Recover(context.Background())
	if err != nil || !incremental.IntegrityVerified {
		t.Fatalf("the incremental pass trusts the verified prefix by design: %+v err=%v", incremental, err)
	}
	full, err := store.RecoverFull(context.Background())
	if err != nil || full.IntegrityVerified {
		t.Fatalf("the full pass must detect the tampered prefix: %+v err=%v", full, err)
	}
	record, found := readMark(t, dbPath)
	if !found || !record.Invalid || !strings.Contains(record.Reason, "row 1") {
		t.Fatalf("the prefix corruption must be recorded: %+v found=%v", record, found)
	}
	incremental, err = store.Recover(context.Background())
	if err != nil || incremental.IntegrityVerified {
		t.Fatalf("incremental pass after the record=%+v err=%v", incremental, err)
	}
}

func TestAnInvalidRecordFailsEveryPassUntilAnOperatorRemovesIt(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := store.InvalidateChainMark("integrity_check reported a damaged index"); err != nil {
		t.Fatal(err)
	}
	record, found := readMark(t, dbPath)
	if !found || !record.Invalid || record.Reason == "" || record.RecordedAt == "" {
		t.Fatalf("invalid record=%+v found=%v", record, found)
	}
	for name, verify := range map[string]func(context.Context) (opsruntime.Recovery, error){"incremental": store.Recover, "full": store.RecoverFull} {
		recovery, err := verify(context.Background())
		if err != nil || recovery.IntegrityVerified {
			t.Fatalf("%s pass under an invalid record=%+v err=%v", name, recovery, err)
		}
	}
	// The first record is kept as written; a later finding does not rewrite it.
	if err := store.InvalidateChainMark("a later finding"); err != nil {
		t.Fatal(err)
	}
	if after, _ := readMark(t, dbPath); after != record {
		t.Fatalf("the first record must be kept: %+v -> %+v", record, after)
	}
	// A record that was damaged on disk still reads as invalid.
	if err := os.WriteFile(opsruntime.ChainInvalidPath(dbPath), []byte("not json"), 0o644); err != nil {
		t.Fatal(err)
	}
	if damaged, found := readMark(t, dbPath); !found || !damaged.Invalid {
		t.Fatalf("a malformed record must still read as invalid: %+v found=%v", damaged, found)
	}
	if err := os.Remove(opsruntime.ChainInvalidPath(dbPath)); err != nil {
		t.Fatal(err)
	}
	recovery, err := store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 2 {
		t.Fatalf("recovery after the operator removed the record=%+v err=%v", recovery, err)
	}
}

func TestReadOnlyStoreVerifiesFromTheMarkWithoutWritingIt(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}
	before, _ := readMark(t, dbPath)
	time.Sleep(1100 * time.Millisecond)
	readOnly, err := opsruntime.OpenReadOnly(context.Background(), dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer readOnly.Close()
	recovery, err := readOnly.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 2 {
		t.Fatalf("read-only recovery=%+v err=%v", recovery, err)
	}
	after, _ := readMark(t, dbPath)
	if after != before {
		t.Fatalf("read-only store rewrote the mark: %+v -> %+v", before, after)
	}
	// Nor does a read-only store record an invalid record, even when it finds
	// a definitive failure: it reports the failure and leaves the file system
	// to the writable Runtime.
	if err = readOnly.InvalidateChainMark("read-only"); err != nil {
		t.Fatal(err)
	}
	if after, _ = readMark(t, dbPath); after != before {
		t.Fatal("read-only store wrote an invalid record")
	}
	execRaw(t, dbPath, "DROP TRIGGER runtime_events_no_update", "UPDATE runtime_events SET event_hash='"+strings.Repeat("f", 64)+"' WHERE event_sequence=2")
	recovery, err = readOnly.Recover(context.Background())
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("read-only recovery of a rewritten marked row=%+v err=%v", recovery, err)
	}
	if _, err = os.Stat(opsruntime.ChainInvalidPath(dbPath)); !os.IsNotExist(err) {
		t.Fatalf("read-only store must not write the invalid record: %v", err)
	}
}

// Before BEGIN IMMEDIATE, a mutation that read its state inside a deferred
// transaction while another process held the write lock failed with
// SQLITE_BUSY_SNAPSHOT as soon as it tried to write. Now the transaction waits
// for the writer within the busy timeout and then succeeds.
func TestMutationsWaitForAConcurrentWriterInsteadOfFailingClosed(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "concurrent.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	seedEligibleRelease(t, dbPath, "offline-release")
	writer, err := sql.Open("sqlite", "file:"+filepath.ToSlash(dbPath)+"?_txlock=immediate")
	if err != nil {
		t.Fatal(err)
	}
	defer writer.Close()
	writer.SetMaxOpenConns(1)
	if _, err = writer.Exec("CREATE TABLE IF NOT EXISTS scratch(x INTEGER)"); err != nil {
		t.Fatal(err)
	}
	held := make(chan struct{})
	done := make(chan error, 1)
	go func() {
		tx, err := writer.BeginTx(context.Background(), nil)
		if err != nil {
			done <- err
			return
		}
		if _, err = tx.Exec("INSERT INTO scratch(x) VALUES(1)"); err != nil {
			done <- err
			return
		}
		close(held)
		time.Sleep(400 * time.Millisecond)
		done <- tx.Commit()
	}()
	<-held
	started := time.Now()
	if _, err = store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at("2026-08-10T08:45:00+08:00")}); err != nil {
		t.Fatalf("mutation under a concurrent writer failed: %v", err)
	}
	if time.Since(started) < 150*time.Millisecond {
		t.Fatal("the mutation did not wait for the concurrent writer")
	}
	if err = <-done; err != nil {
		t.Fatal(err)
	}
	recovery, err := store.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 1 {
		t.Fatalf("recovery=%+v err=%v", recovery, err)
	}
}
