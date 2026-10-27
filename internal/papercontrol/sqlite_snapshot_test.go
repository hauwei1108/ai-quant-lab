package papercontrol

import (
	"bytes"
	"context"
	"database/sql"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// snapshotOwnership records ownership instead of applying it, as the host
// fixture does, so the tests run without root.
func snapshotOwnership(t *testing.T) {
	chown, fchown := hostChown, hostFchown
	hostChown = func(string, int, int) error { return nil }
	hostFchown = func(*os.File, int, int) error { return nil }
	t.Cleanup(func() { hostChown, hostFchown = chown, fchown })
}

func TestCanonicalSnapshotCarriesUncheckpointedWALAndLeavesTheCanonicalBytes(t *testing.T) {
	snapshotOwnership(t)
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
	snapshotOwnership(t)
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

func TestCanonicalSnapshotRemovesOnlyStaleSnapshots(t *testing.T) {
	snapshotOwnership(t)
	root := t.TempDir()
	canonical := filepath.Join(root, "runtime.sqlite3")
	canonicalWAL(t, canonical)
	stale, fresh := filepath.Join(root, "sqlite-snapshots", "snapshot-stale"), filepath.Join(root, "sqlite-snapshots", "snapshot-fresh")
	for _, dir := range []string{stale, fresh} {
		if err := os.MkdirAll(dir, 0o750); err != nil {
			t.Fatal(err)
		}
	}
	old := time.Now().Add(-snapshotMaxAge - time.Minute)
	if err := os.Chtimes(stale, old, old); err != nil {
		t.Fatal(err)
	}
	_, release, err := canonicalSnapshot(context.Background(), root, canonical)
	if err != nil {
		t.Fatal(err)
	}
	release()
	if _, err := os.Lstat(stale); !os.IsNotExist(err) {
		t.Fatal("stale snapshot kept")
	}
	if _, err := os.Lstat(fresh); err != nil {
		t.Fatal("a snapshot a running container may read was removed")
	}
}
