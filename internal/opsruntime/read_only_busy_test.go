package opsruntime

import (
	"context"
	"database/sql"
	"path/filepath"
	"testing"
	"time"
)

// A read-only reader that meets a writer's brief exclusive lock (the WAL
// checkpoint a closing tick runs, or WAL recovery) waits it out like the
// writer does instead of failing with SQLITE_BUSY. The healthcheck, the entry
// guard, the manual close and the Dashboard all read through OpenReadOnly.
func TestOpenReadOnlyWaitsOutABriefExclusiveLock(t *testing.T) {
	ctx := context.Background()
	path := filepath.Join(t.TempDir(), "runtime.sqlite3")
	store, err := Open(ctx, OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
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
	released := make(chan struct{})
	go func() {
		time.Sleep(300 * time.Millisecond)
		_ = locker.Close()
		close(released)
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
	<-released
}
