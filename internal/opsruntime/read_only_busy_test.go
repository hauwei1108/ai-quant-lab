package opsruntime

import (
	"context"
	"database/sql"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// lockExclusively opens a second connection that holds an exclusive lock on
// the database, as a closing process does while it checkpoints the WAL.
func lockExclusively(t *testing.T, ctx context.Context, path string) *sql.DB {
	t.Helper()
	locker, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	locker.SetMaxOpenConns(1)
	for _, statement := range []string{"PRAGMA locking_mode = EXCLUSIVE", "BEGIN EXCLUSIVE", "COMMIT"} {
		if _, err = locker.ExecContext(ctx, statement); err != nil {
			t.Fatal(statement, err)
		}
	}
	// A reader without a busy timeout fails at once: the lock is held now.
	probe, err := sql.Open("sqlite", "file:"+filepath.ToSlash(path)+"?mode=ro")
	if err != nil {
		t.Fatal(err)
	}
	defer probe.Close()
	var tables int
	if err = probe.QueryRowContext(ctx, "SELECT count(*) FROM sqlite_master").Scan(&tables); err == nil || !strings.Contains(err.Error(), "SQLITE_BUSY") {
		t.Fatalf("the exclusive lock is not held: %v", err)
	}
	return locker
}

func readOnlyFixture(t *testing.T, ctx context.Context) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := Open(ctx, OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	return path
}

// A read-only reader that meets a writer's brief exclusive lock (the WAL
// checkpoint a closing tick runs, or WAL recovery) waits it out like the
// writer does instead of failing with SQLITE_BUSY. The entry guard, the flat
// proof, status and the Paper session API all read through OpenReadOnly.
func TestOpenReadOnlyWaitsOutABriefExclusiveLock(t *testing.T) {
	ctx := context.Background()
	path := readOnlyFixture(t, ctx)
	locker := lockExclusively(t, ctx, path)
	held := time.Now()
	go func() {
		time.Sleep(300 * time.Millisecond)
		_ = locker.Close()
	}()
	reader, err := OpenReadOnly(ctx, path)
	if err != nil {
		t.Fatalf("open beside a brief exclusive lock: %v", err)
	}
	defer reader.Close()
	var tables int
	if err = reader.db.QueryRowContext(ctx, "SELECT count(*) FROM sqlite_master").Scan(&tables); err != nil || tables == 0 {
		t.Fatalf("read beside a brief exclusive lock: tables=%d err=%v", tables, err)
	}
	if waited := time.Since(held); waited < 250*time.Millisecond {
		t.Fatalf("the read did not wait for the lock: %v", waited)
	}
}

// A lock that outlasts the timeout still fails the reader, so every caller
// keeps refusing on it.
func TestOpenReadOnlyStillFailsBesideALockThatOutlastsTheTimeout(t *testing.T) {
	if testing.Short() {
		t.Skip("waits for the 5 s busy timeout")
	}
	ctx := context.Background()
	path := readOnlyFixture(t, ctx)
	locker := lockExclusively(t, ctx, path)
	defer locker.Close()
	started := time.Now()
	reader, err := OpenReadOnly(ctx, path)
	if err == nil {
		defer reader.Close()
		var tables int
		err = reader.db.QueryRowContext(ctx, "SELECT count(*) FROM sqlite_master").Scan(&tables)
	}
	if err == nil || !strings.Contains(err.Error(), "SQLITE_BUSY") {
		t.Fatalf("a read beside a lock that outlasts the timeout succeeded: %v", err)
	}
	if waited := time.Since(started); waited < 4*time.Second {
		t.Fatalf("the reader gave up before its timeout: %v", waited)
	}
}
