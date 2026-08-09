package opsruntime

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestOpenRejectsUnexpectedOrModifiedMigration(t *testing.T) {
	migrations := copyMigrations(t)
	if err := os.WriteFile(filepath.Join(migrations, "003_unapproved.sql"), []byte("SELECT 1;"), 0o644); err != nil {
		t.Fatal(err)
	}
	if store, err := open(context.Background(), OpenConfig{Path: filepath.Join(t.TempDir(), "drift.db")}, migrations); err == nil {
		_ = store.Close()
		t.Fatal("unexpected migration was accepted")
	}
	if err := os.Remove(filepath.Join(migrations, "003_unapproved.sql")); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(migrations, "001_initial.sql"), []byte("SELECT 1;"), 0o644); err != nil {
		t.Fatal(err)
	}
	if store, err := open(context.Background(), OpenConfig{Path: filepath.Join(t.TempDir(), "modified.db")}, migrations); err == nil {
		_ = store.Close()
		t.Fatal("modified migration was accepted")
	}
}

func TestOpenRejectsRenamedMigrationWithMatchingContent(t *testing.T) {
	migrations := copyMigrations(t)
	if err := os.Rename(filepath.Join(migrations, "001_initial.sql"), filepath.Join(migrations, "001_renamed.sql")); err != nil {
		t.Fatal(err)
	}
	if store, err := open(context.Background(), OpenConfig{Path: filepath.Join(t.TempDir(), "renamed.db")}, migrations); err == nil {
		_ = store.Close()
		t.Fatal("renamed migration was accepted")
	}
}

func copyMigrations(t *testing.T) string {
	t.Helper()
	root, err := defaultMigrationsDir()
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(t.TempDir(), "migrations")
	if err = os.MkdirAll(target, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"001_initial.sql", "002_operational_qa_gate.sql"} {
		content, readErr := os.ReadFile(filepath.Join(root, name))
		if readErr != nil {
			t.Fatal(readErr)
		}
		if writeErr := os.WriteFile(filepath.Join(target, name), content, 0o644); writeErr != nil {
			t.Fatal(writeErr)
		}
	}
	return target
}
