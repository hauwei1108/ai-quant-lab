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
		Environment: "operational",
		DBPath:      filepath.Join(directory, "runtime.sqlite3"),
		HealthPath:  healthPath,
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
	for range 100 {
		content, readErr := os.ReadFile(healthPath)
		if readErr == nil {
			if err = json.Unmarshal(content, &health); err != nil {
				t.Fatal(err)
			}
			break
		}
		time.Sleep(time.Millisecond)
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
	host, err := New(Config{Environment: "development", DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json")})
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

func TestNewRejectsUnknownEnvironmentAndMissingPaths(t *testing.T) {
	for _, config := range []Config{
		{Environment: "live", DBPath: "runtime.sqlite3", HealthPath: "health.json"},
		{Environment: "development", HealthPath: "health.json"},
		{Environment: "operational", DBPath: "runtime.sqlite3"},
	} {
		if _, err := New(config); err == nil {
			t.Fatalf("accepted config: %+v", config)
		}
	}
}
