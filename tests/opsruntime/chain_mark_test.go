package opsruntimetest

import (
	"context"
	"database/sql"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

type recordedMark struct {
	sequence   int64
	hash       string
	count      int
	verifiedAt string
}

func readMark(t *testing.T, dbPath string) (recordedMark, bool) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var mark recordedMark
	err = db.QueryRow("SELECT event_sequence,event_hash,event_count,verified_at FROM runtime_event_chain_marks WHERE mark_id=1").Scan(&mark.sequence, &mark.hash, &mark.count, &mark.verifiedAt)
	if err == sql.ErrNoRows {
		return recordedMark{}, false
	}
	if err != nil {
		t.Fatal(err)
	}
	return mark, true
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
	if !found || mark.sequence != 2 || mark.count != 2 || len(mark.hash) != 64 {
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
	if advanced.sequence != 3 || advanced.count != 3 || advanced.hash == mark.hash {
		t.Fatalf("mark did not advance: %+v", advanced)
	}
	full, err := store.RecoverFull(context.Background())
	if err != nil || !full.IntegrityVerified || full.EventCount != 3 {
		t.Fatalf("full recovery=%+v err=%v", full, err)
	}
}

func TestRecoverFailsClosedWhenTheMarkedRowChangedOrDisappeared(t *testing.T) {
	store, dbPath := twoEventStore(t)
	if _, err := store.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	execRaw(t, dbPath, "DROP TRIGGER runtime_events_no_update", "UPDATE runtime_events SET event_hash='"+strings.Repeat("f", 64)+"' WHERE event_sequence=2")
	recovery, err := store.Recover(context.Background())
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("changed marked row must fail closed: %+v err=%v", recovery, err)
	}
	full, err := store.RecoverFull(context.Background())
	if err != nil || full.IntegrityVerified {
		t.Fatalf("full verification must also fail: %+v err=%v", full, err)
	}

	store2, dbPath2 := twoEventStore(t)
	if _, err := store2.Recover(context.Background()); err != nil {
		t.Fatal(err)
	}
	execRaw(t, dbPath2, "DROP TRIGGER runtime_events_no_delete", "DELETE FROM runtime_events WHERE event_sequence=2")
	recovery, err = store2.Recover(context.Background())
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("missing marked row must fail closed: %+v err=%v", recovery, err)
	}
	// A full verification re-establishes the mark from the rows that exist.
	full, err = store2.RecoverFull(context.Background())
	if err != nil || !full.IntegrityVerified || full.EventCount != 1 {
		t.Fatalf("full verification of the remaining rows=%+v err=%v", full, err)
	}
	mark, _ := readMark(t, dbPath2)
	if mark.sequence != 1 || mark.count != 1 {
		t.Fatalf("mark was not rebuilt: %+v", mark)
	}
	recovery, err = store2.Recover(context.Background())
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != 1 {
		t.Fatalf("recovery after rebuild=%+v err=%v", recovery, err)
	}
}

func TestRecoverFullIgnoresTheMarkAndDetectsATamperedVerifiedPrefix(t *testing.T) {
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
