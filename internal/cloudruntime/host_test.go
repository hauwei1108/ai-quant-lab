package cloudruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	_ "modernc.org/sqlite"
)

func TestHostRunsWithVerifiedSQLiteAndNoTransactionAuthority(t *testing.T) {
	directory := t.TempDir()
	healthPath := filepath.Join(directory, "run", "health.json")
	host, err := New(Config{
		Environment:         EnvironmentPaper,
		DBPath:              filepath.Join(directory, "runtime.sqlite3"),
		HealthPath:          healthPath,
		InitializeIfMissing: true,
		Now: func() time.Time {
			return time.Date(2026, 8, 11, 12, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
		},
	})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- host.Run(ctx) }()

	var health Health
	for range 500 {
		content, readErr := os.ReadFile(healthPath)
		if readErr == nil {
			if err = json.Unmarshal(content, &health); err != nil {
				t.Fatal(err)
			}
			break
		}
		time.Sleep(10 * time.Millisecond)
	}
	if health.State != "ready" || health.SQLiteIntegrity != "verified" {
		t.Fatalf("unexpected health: %+v", health)
	}
	if health.TransactionAuthority || health.LiveEffect != "none" {
		t.Fatalf("cloud host expanded authority: %+v", health)
	}
	if health.CheckedAt != "2026-08-11T04:00:00Z" {
		t.Fatalf("checked_at=%q", health.CheckedAt)
	}
	cancel()
	if err = <-done; err != nil {
		t.Fatal(err)
	}
}

func TestCheckFailsClosedForCorruptEventChain(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json"), InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	timestamp := "2026-08-11T00:00:00Z"
	_, err = db.Exec(`INSERT INTO runtime_events(event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES('event-1','test','{}',NULL,?,?)`, "bad-event-hash", timestamp)
	if closeErr := db.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		t.Fatal(err)
	}
	_, err = host.Check(context.Background())
	if !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity", err)
	}
}

func TestCheckFailsClosedWhenDatabaseIsMissing(t *testing.T) {
	directory := t.TempDir()
	host, err := New(Config{
		Environment: EnvironmentPaper,
		DBPath:      filepath.Join(directory, "runtime.sqlite3"),
		HealthPath:  filepath.Join(directory, "health.json"),
	})
	if err != nil {
		t.Fatal(err)
	}
	_, err = host.Check(context.Background())
	if !errors.Is(err, ErrMissingDatabase) {
		t.Fatalf("err=%v, want ErrMissingDatabase", err)
	}
	if _, statErr := os.Stat(filepath.Join(directory, "runtime.sqlite3")); !errors.Is(statErr, os.ErrNotExist) {
		t.Fatalf("missing database was created: %v", statErr)
	}
}

func TestLiveHealthNeverGrantsTransactionAuthority(t *testing.T) {
	directory := t.TempDir()
	host, err := New(Config{
		Environment:         EnvironmentLive,
		DBPath:              filepath.Join(directory, "runtime.sqlite3"),
		HealthPath:          filepath.Join(directory, "health.json"),
		InitializeIfMissing: true,
	})
	if err != nil {
		t.Fatal(err)
	}
	health, err := host.Check(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if health.Environment != EnvironmentLive || health.TransactionAuthority || health.LiveEffect != "none" {
		t.Fatalf("live skeleton expanded authority: %+v", health)
	}
}

func TestLegacyOperationalContainerIdentityNormalizesToPaper(t *testing.T) {
	host, err := New(Config{
		Environment:         environmentOperational,
		DBPath:              filepath.Join(t.TempDir(), "runtime.sqlite3"),
		HealthPath:          filepath.Join(t.TempDir(), "health.json"),
		InitializeIfMissing: true,
	})
	if err != nil {
		t.Fatal(err)
	}
	health, err := host.Check(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if health.Environment != EnvironmentPaper || health.TransactionAuthority || health.LiveEffect != "none" {
		t.Fatalf("legacy Paper identity expanded authority: %+v", health)
	}
}

func TestCheckFailsClosedForCorruptSQLiteFile(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	if err := os.WriteFile(dbPath, []byte("not a sqlite database"), 0o600); err != nil {
		t.Fatal(err)
	}
	host, err := New(Config{Environment: EnvironmentPaper, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json")})
	if err != nil {
		t.Fatal(err)
	}
	_, err = host.Check(context.Background())
	if !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity", err)
	}
}

func TestCheckFailsClosedForEmptyOrUninitializedSQLite(t *testing.T) {
	for _, initializeHeader := range []bool{false, true} {
		directory := t.TempDir()
		dbPath := filepath.Join(directory, "runtime.sqlite3")
		if initializeHeader {
			db, err := sql.Open("sqlite", dbPath)
			if err != nil {
				t.Fatal(err)
			}
			if _, err = db.Exec("PRAGMA user_version=1"); err != nil {
				t.Fatal(err)
			}
			if err = db.Close(); err != nil {
				t.Fatal(err)
			}
		} else if err := os.WriteFile(dbPath, nil, 0o600); err != nil {
			t.Fatal(err)
		}
		host, err := New(Config{Environment: EnvironmentPaper, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json")})
		if err != nil {
			t.Fatal(err)
		}
		_, err = host.Check(context.Background())
		if !errors.Is(err, ErrUninitializedDatabase) {
			t.Fatalf("initializeHeader=%v err=%v, want ErrUninitializedDatabase", initializeHeader, err)
		}
	}
}

func TestNewRejectsUnknownEnvironmentAndMissingPaths(t *testing.T) {
	for _, config := range []Config{
		{Environment: "unknown", DBPath: "runtime.sqlite3", HealthPath: "health.json"},
		{Environment: EnvironmentDevelopment, HealthPath: "health.json"},
		{Environment: EnvironmentPaper, DBPath: "runtime.sqlite3"},
	} {
		if _, err := New(config); err == nil {
			t.Fatalf("accepted config: %+v", config)
		}
	}
}
