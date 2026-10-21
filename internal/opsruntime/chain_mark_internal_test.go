package opsruntime

import (
	"context"
	"database/sql"
	"errors"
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

// A store that finds its chain invalid but cannot write the record (a full
// disk, exhausted inodes, a read-only mount) must still report a definitive
// failure: the error wraps ErrEventChainInvalid so the container host treats
// it like a recorded finding, the valid mark is left alone, and the next pass
// that can write records the same finding.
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
	if mark, found, readErr := ReadChainMark(dbPath); readErr != nil || !found || mark.Invalid {
		t.Fatalf("the valid mark stays until a record can be written: %+v found=%v err=%v", mark, found, readErr)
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
