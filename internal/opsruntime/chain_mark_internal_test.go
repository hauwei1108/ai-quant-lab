package opsruntime

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// A mark writer that read an older valid mark before a failure was recorded
// must not be able to undo the record: the two live in different files and the
// writer only ever touches the mark.
func TestWriteChainMarkNeverTouchesTheInvalidRecord(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store := &Store{path: dbPath}
	if err := store.writeChainMark(ChainMark{Sequence: 2, Hash: strings.Repeat("a", 64), Count: 2}); err != nil {
		t.Fatal(err)
	}
	if err := InvalidateChainMark(dbPath, "integrity_check reported a damaged index"); err != nil {
		t.Fatal(err)
	}
	if err := store.writeChainMark(ChainMark{Sequence: 3, Hash: strings.Repeat("b", 64), Count: 3}); err != nil {
		t.Fatal(err)
	}
	mark, found, err := ReadChainMark(dbPath)
	if err != nil || !found || !mark.Invalid || mark.Reason != "integrity_check reported a damaged index" {
		t.Fatalf("the invalid record must survive a later mark write: %+v found=%v err=%v", mark, found, err)
	}
	if err = os.Remove(ChainInvalidPath(dbPath)); err != nil {
		t.Fatal(err)
	}
	mark, found, err = ReadChainMark(dbPath)
	if err != nil || !found || mark.Invalid || mark.Sequence != 3 {
		t.Fatalf("the advanced mark must be intact once the record is gone: %+v found=%v err=%v", mark, found, err)
	}
	readOnly := &Store{path: dbPath, readOnly: true}
	if err = readOnly.InvalidateChainMark("read-only"); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(ChainInvalidPath(dbPath)); !os.IsNotExist(err) {
		t.Fatalf("a read-only store must not record: %v", err)
	}
}

func seededStore(t *testing.T, dbPath string) *Store {
	t.Helper()
	store, err := Open(context.Background(), OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	rawExec(t, dbPath, "INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES('offline-release','offline-test','frozen','offline-test.yaml','"+strings.Repeat("0", 64)+"','"+strings.Repeat("0", 64)+"','2026-08-10T08:00:00+08:00','2026-08-10T08:00:00+08:00')")
	at := time.Date(2026, 8, 10, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	opened, err := store.OpenCycle(context.Background(), CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(context.Background(), ClaimInput{CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "offline-host", ScheduledAt: at, At: at, Lease: time.Minute}); err != nil {
		t.Fatal(err)
	}
	return store
}

func rawExec(t *testing.T, dbPath string, statements ...string) {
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

// A store that finds a hash mismatch but cannot write the record (a full disk,
// exhausted inodes, a read-only mount) must still report a definitive failure:
// the error wraps ErrEventChainInvalid so the container host treats it like a
// recorded finding, the mark is removed so every later pass verifies the whole
// chain and finds the mismatch again, and the next pass that can write records
// the finding.
func TestAnUnwritableInvalidRecordIsStillADefinitiveFailure(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store := seededStore(t, dbPath)
	if recovery, err := store.RecoverFull(ctx); err != nil || !recovery.IntegrityVerified {
		t.Fatalf("recovery=%+v err=%v", recovery, err)
	}
	rawExec(t, dbPath, "DROP TRIGGER runtime_events_no_update", "UPDATE runtime_events SET payload_json='{\"tampered\":true}' WHERE event_sequence=1")
	original := createSidecarTemp
	createSidecarTemp = func(string) (*os.File, error) { return nil, errors.New("no space left on device") }
	t.Cleanup(func() { createSidecarTemp = original })
	recovery, err := store.RecoverFull(ctx)
	if !errors.Is(err, ErrEventChainInvalid) || recovery.IntegrityVerified {
		t.Fatalf("an unwritable record must still fail definitively: recovery=%+v err=%v", recovery, err)
	}
	if !strings.Contains(err.Error(), "row 1") || !strings.Contains(err.Error(), "no space left on device") {
		t.Fatalf("the error must carry the finding and the write failure: %v", err)
	}
	if _, statErr := os.Stat(ChainInvalidPath(dbPath)); !os.IsNotExist(statErr) {
		t.Fatalf("no record could have been written: %v", statErr)
	}
	// Without a record the mark is removed, so every incremental reader falls
	// back to the whole chain and keeps finding the corruption.
	if mark, found, readErr := ReadChainMark(dbPath); readErr != nil || found {
		t.Fatalf("the mark must be removed when the record cannot be written: %+v found=%v err=%v", mark, found, readErr)
	}
	recovery, err = store.Recover(ctx)
	if !errors.Is(err, ErrEventChainInvalid) || recovery.IntegrityVerified {
		t.Fatalf("an incremental pass without a mark must verify the whole chain and fail: recovery=%+v err=%v", recovery, err)
	}
	readOnly, err := OpenReadOnly(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	recovery, err = readOnly.Recover(ctx)
	_ = readOnly.Close()
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("a read-only reader must see the corruption as well: recovery=%+v err=%v", recovery, err)
	}
	createSidecarTemp = original
	recovery, err = store.RecoverFull(ctx)
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("the next pass records the finding: recovery=%+v err=%v", recovery, err)
	}
	if mark, found, readErr := ReadChainMark(dbPath); readErr != nil || !found || !mark.Invalid || !strings.Contains(mark.Reason, "row 1") {
		t.Fatalf("record=%+v found=%v err=%v", mark, found, readErr)
	}
}

// A pass that read a valid mark and finds its tail intact must not write the
// mark back if another pass removed it meanwhile: that removal means a
// definitive failure the other pass could not record, and re-creating the mark
// would hide it from every incremental reader.
func TestAMarkRemovedDuringAPassIsNotRecreated(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store := seededStore(t, dbPath)
	if _, err := store.RecoverFull(ctx); err != nil {
		t.Fatal(err)
	}
	// A new event makes the incremental pass want to advance the mark.
	at := time.Date(2026, 8, 11, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	if _, err := store.OpenCycle(ctx, CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-11", At: at}); err != nil {
		t.Fatal(err)
	}
	beforeMarkWrite = func() { _ = os.Remove(ChainMarkPath(dbPath)) }
	t.Cleanup(func() { beforeMarkWrite = nil })
	recovery, err := store.Recover(ctx)
	if !errors.Is(err, ErrEventChainInvalid) || recovery.IntegrityVerified {
		t.Fatalf("a pass must not re-create a mark removed under it: recovery=%+v err=%v", recovery, err)
	}
	if _, found, readErr := ReadChainMark(dbPath); readErr != nil || found {
		t.Fatalf("the mark must stay removed: found=%v err=%v", found, readErr)
	}
	beforeMarkWrite = nil
	if recovery, err = store.Recover(ctx); err != nil || !recovery.IntegrityVerified {
		t.Fatalf("the next pass verifies the whole chain and marks it again: recovery=%+v err=%v", recovery, err)
	}
	mark, found, readErr := ReadChainMark(dbPath)
	if readErr != nil || !found || mark.Invalid || mark.Count != 3 {
		t.Fatalf("mark=%+v found=%v err=%v", mark, found, readErr)
	}
	// A full pass has verified every row itself: a mark removed under it (an
	// operator clearing the cache, say) is simply written again, never recorded
	// as a failure.
	beforeMarkWrite = func() { _ = os.Remove(ChainMarkPath(dbPath)) }
	if recovery, err = store.RecoverFull(ctx); err != nil || !recovery.IntegrityVerified {
		t.Fatalf("a full pass keeps its own result: recovery=%+v err=%v", recovery, err)
	}
	beforeMarkWrite = nil
	if mark, found, readErr = ReadChainMark(dbPath); readErr != nil || !found || mark.Invalid || mark.Count != 3 {
		t.Fatalf("the full pass must write the mark again: %+v found=%v err=%v", mark, found, readErr)
	}
}

// A marked row that disappeared (a lost WAL, a database replaced by an older
// copy) leaves a chain that verifies clean on its own; the mark is the only
// witness. When the record cannot be written the mark must stay, so every
// later pass, incremental, full or read-only, keeps failing on the missing row
// until a record can be written.
func TestATruncationBehindTheMarkStaysInvalidWhenTheRecordCannotBeWritten(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store := seededStore(t, dbPath)
	if recovery, err := store.RecoverFull(ctx); err != nil || !recovery.IntegrityVerified || recovery.EventCount != 2 {
		t.Fatalf("recovery=%+v err=%v", recovery, err)
	}
	rawExec(t, dbPath, "DROP TRIGGER runtime_events_no_delete", "DELETE FROM runtime_events WHERE event_sequence=2")
	original := createSidecarTemp
	createSidecarTemp = func(string) (*os.File, error) { return nil, errors.New("no space left on device") }
	t.Cleanup(func() { createSidecarTemp = original })
	for name, pass := range map[string]func() (Recovery, error){
		"incremental": func() (Recovery, error) { return store.Recover(ctx) },
		"full":        func() (Recovery, error) { return store.RecoverFull(ctx) },
	} {
		recovery, err := pass()
		if !errors.Is(err, ErrEventChainInvalid) || recovery.IntegrityVerified || !strings.Contains(err.Error(), "verified row 2 is missing or rewritten") {
			t.Fatalf("%s pass must keep failing on the missing marked row: recovery=%+v err=%v", name, recovery, err)
		}
		if mark, found, readErr := ReadChainMark(dbPath); readErr != nil || !found || mark.Invalid || mark.Sequence != 2 {
			t.Fatalf("%s pass must leave the witness mark in place: %+v found=%v err=%v", name, mark, found, readErr)
		}
	}
	readOnly, err := OpenReadOnly(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	recovery, err := readOnly.Recover(ctx)
	_ = readOnly.Close()
	if err != nil || recovery.IntegrityVerified {
		t.Fatalf("a read-only reader must see the truncation: recovery=%+v err=%v", recovery, err)
	}
	createSidecarTemp = original
	if recovery, err = store.Recover(ctx); err != nil || recovery.IntegrityVerified {
		t.Fatalf("the next pass records the finding: recovery=%+v err=%v", recovery, err)
	}
	if mark, found, readErr := ReadChainMark(dbPath); readErr != nil || !found || !mark.Invalid || !strings.Contains(mark.Reason, "verified row 2") {
		t.Fatalf("record=%+v found=%v err=%v", mark, found, readErr)
	}
}

func TestEvidenceRefusalCodeSeparatesInvalidEvidenceFromAnUnverifiableStore(t *testing.T) {
	if code := EvidenceRefusalCode(fmt.Errorf("entry: %w", ErrEventChainInvalid)); code != "runtime_evidence_invalid" {
		t.Fatalf("invalid chain: %s", code)
	}
	if code := EvidenceRefusalCode(errors.New("unable to open database file")); code != "runtime_evidence_unverified" {
		t.Fatalf("unreadable store: %s", code)
	}
}
