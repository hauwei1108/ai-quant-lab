package opsruntime

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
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
