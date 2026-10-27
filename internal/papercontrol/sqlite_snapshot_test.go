package papercontrol

import (
	"bytes"
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"testing"
)

func TestCanonicalSnapshotCarriesUncheckpointedWALAndLeavesTheCanonicalBytes(t *testing.T) {
	root := t.TempDir()
	canonical := filepath.Join(root, "runtime.sqlite3")
	canonicalWAL(t, canonical)
	// A writer that still holds rows only in its WAL, as a running Paper does.
	writer, err := sql.Open("sqlite", "file:"+canonical+"?_pragma=wal_autocheckpoint(0)")
	if err != nil {
		t.Fatal(err)
	}
	defer writer.Close()
	if _, err = writer.Exec("INSERT INTO runtime_events VALUES (2)"); err != nil {
		t.Fatal(err)
	}
	before, err := os.ReadFile(canonical)
	if err != nil {
		t.Fatal(err)
	}
	directory, release, err := canonicalSnapshot(context.Background(), root, canonical)
	if err != nil {
		t.Fatal(err)
	}
	if got := snapshotJournal(t, []string{"--mount", "type=bind,source=" + directory + ",target=/snapshot,readonly"}, "/snapshot"); got != "rollback:2" {
		t.Fatalf("snapshot=%s", got)
	}
	info, err := os.Stat(filepath.Join(directory, "runtime.sqlite3"))
	if err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("snapshot mode=%v err=%v", info, err)
	}
	after, err := os.ReadFile(canonical)
	if err != nil || !bytes.Equal(before, after) {
		t.Fatal("canonical database changed")
	}
	release()
	if snapshotsLeft(t, root) != 0 {
		t.Fatal("snapshot kept after release")
	}
}

func TestCanonicalSnapshotRefusesALinkedCanonicalAndLeavesNothing(t *testing.T) {
	root := t.TempDir()
	real := filepath.Join(root, "real.sqlite3")
	canonicalWAL(t, real)
	linked := filepath.Join(root, "runtime.sqlite3")
	if err := os.Symlink(real, linked); err != nil {
		t.Fatal(err)
	}
	if _, _, err := canonicalSnapshot(context.Background(), root, linked); err == nil || snapshotsLeft(t, root) != 0 {
		t.Fatalf("err=%v", err)
	}
}
