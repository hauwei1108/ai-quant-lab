package papercontrol

import (
	"context"
	"database/sql"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"time"

	_ "modernc.org/sqlite"
)

// snapshotMaxAge outlasts the longest container run that reads a snapshot.
const snapshotMaxAge = 6 * time.Hour

// snapshotSQLite copies the canonical SQLite into directory/runtime.sqlite3 as
// one consistent rollback-journal file, readable by the Runtime user only. A
// WAL database whose writer closed cleanly has no -shm, and SQLite cannot open
// it from a read-only mount; the snapshot needs neither. The canonical file is
// opened read-only and never changes. Every container that reads the canonical
// SQLite without the right to write it reads such a snapshot.
func snapshotSQLite(ctx context.Context, canonical, directory string) error {
	before, err := os.Lstat(canonical)
	if err != nil || !before.Mode().IsRegular() {
		return errors.New("canonical SQLite is not a regular file")
	}
	absolute, err := filepath.Abs(canonical)
	if err != nil {
		return err
	}
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(absolute), RawQuery: "mode=ro&_pragma=busy_timeout(5000)", OmitHost: true}
	db, err := sql.Open("sqlite", u.String())
	if err != nil {
		return err
	}
	defer db.Close()
	target := filepath.Join(directory, "runtime.sqlite3")
	if _, err = db.ExecContext(ctx, "VACUUM INTO ?", target); err != nil {
		return err
	}
	if err = db.Close(); err != nil {
		return err
	}
	// The Runtime user owns the canonical directory; a file it swapped in for
	// the one checked above is not the canonical SQLite.
	if after, err := os.Lstat(canonical); err != nil || !os.SameFile(before, after) {
		return errors.New("canonical SQLite changed during the snapshot")
	}
	return publishOwned(target, 0o440, 0, runtimeImageUID)
}

// canonicalSnapshot writes a snapshot of canonical into a new directory under
// <root>/sqlite-snapshots, readable by the Runtime user only, for one
// read-only container mount; release removes it after the run. The directory
// is named by the host, never by a release, so it cannot meet a candidate.
func canonicalSnapshot(ctx context.Context, root, canonical string) (string, func(), error) {
	parent := filepath.Join(root, "sqlite-snapshots")
	if err := ownedDirectory(root, parent, 0o755, 0, 0); err != nil {
		return "", nil, err
	}
	// A snapshot a killed controller left behind is removed once it is older
	// than any run that could still be reading it.
	if entries, err := os.ReadDir(parent); err == nil {
		for _, entry := range entries {
			if info, err := entry.Info(); err == nil && time.Since(info.ModTime()) > snapshotMaxAge {
				_ = os.RemoveAll(filepath.Join(parent, entry.Name()))
			}
		}
	}
	directory, err := os.MkdirTemp(parent, "snapshot-")
	if err != nil {
		return "", nil, err
	}
	release := func() { _ = os.RemoveAll(directory) }
	if err = hostChown(directory, 0, runtimeImageUID); err == nil {
		err = os.Chmod(directory, 0o750)
	}
	if err == nil {
		err = snapshotSQLite(ctx, canonical, directory)
	}
	if err != nil {
		release()
		return "", nil, err
	}
	return directory, release, nil
}
