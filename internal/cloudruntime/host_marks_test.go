package cloudruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func seedChainEvents(t *testing.T, dbPath string) {
	t.Helper()
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	timestamp := "2026-08-10T08:00:00+08:00"
	_, err = db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, "offline-release", "offline-test", "offline-test.yaml", strings.Repeat("0", 64), strings.Repeat("0", 64), timestamp, timestamp)
	if closeErr := db.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	at := time.Date(2026, 8, 10, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	opened, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "offline-host", ScheduledAt: at, At: at, Lease: time.Minute}); err != nil {
		t.Fatal(err)
	}
}

func TestCheckFailsClosedWhenTheRecordedMarkDoesNotMatchTheChain(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: filepath.Join(directory, "health.json"), InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	seedChainEvents(t, dbPath)
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	var sequence int64
	if err = db.QueryRow("SELECT event_sequence FROM runtime_event_chain_marks WHERE mark_id=1").Scan(&sequence); err != nil || sequence != 2 {
		t.Fatalf("check did not record the verified mark: sequence=%d err=%v", sequence, err)
	}
	_, err = db.Exec("UPDATE runtime_event_chain_marks SET event_hash=? WHERE mark_id=1", strings.Repeat("f", 64))
	if closeErr := db.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity for a drifted mark", err)
	}
}

func TestCheckFailsClosedAfterARecordedFullVerificationFailure(t *testing.T) {
	directory := t.TempDir()
	healthPath := filepath.Join(directory, "health.json")
	host, err := New(Config{Environment: EnvironmentPaper, DBPath: filepath.Join(directory, "runtime.sqlite3"), HealthPath: healthPath, InitializeIfMissing: true})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatal(err)
	}
	write := func(integrity string) {
		t.Helper()
		if err := writeHealth(healthPath, Health{SchemaVersion: healthSchemaVersion, Environment: EnvironmentPaper, State: "integrity_failed", CheckedAt: "2026-10-21T05:30:00Z", SQLiteIntegrity: integrity, LiveEffect: "none"}); err != nil {
			t.Fatal(err)
		}
	}
	write("invalid")
	if _, err = host.Check(context.Background()); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("err=%v, want ErrIntegrity after a recorded full verification failure", err)
	}
	write("verified")
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatalf("a verified record must not fail the check: %v", err)
	}
	if err = os.WriteFile(healthPath, []byte("not json"), 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err = host.Check(context.Background()); err != nil {
		t.Fatalf("an unreadable health file is not a recorded failure: %v", err)
	}
}

func TestRunRepeatsFullVerificationAndRecordsAFailureForTheHealthCheck(t *testing.T) {
	directory := t.TempDir()
	dbPath := filepath.Join(directory, "runtime.sqlite3")
	healthPath := filepath.Join(directory, "run", "health.json")
	host, err := New(Config{Environment: EnvironmentDevelopment, DBPath: dbPath, HealthPath: healthPath, InitializeIfMissing: true, fullVerifyEvery: 20 * time.Millisecond})
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan error, 1)
	go func() { done <- host.Run(ctx) }()
	waitHealth := func(want func(Health) bool, why string) Health {
		t.Helper()
		var health Health
		for range 500 {
			content, readErr := os.ReadFile(healthPath)
			if readErr == nil && json.Unmarshal(content, &health) == nil && want(health) {
				return health
			}
			time.Sleep(10 * time.Millisecond)
		}
		t.Fatalf("%s: last health %+v", why, health)
		return health
	}
	waitHealth(func(h Health) bool { return h.State == "ready" && h.SQLiteIntegrity == "verified" }, "startup verification")
	db, err := sql.Open("sqlite", dbPath)
	if err != nil {
		t.Fatal(err)
	}
	_, err = db.Exec(`INSERT INTO runtime_events(event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES('event-1','test','{}',NULL,?,?)`, "bad-event-hash", "2026-08-11T00:00:00Z")
	if closeErr := db.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		t.Fatal(err)
	}
	waitHealth(func(h Health) bool { return h.State == "integrity_failed" && h.SQLiteIntegrity == "invalid" }, "daily verification must record the failure")
	if _, err = host.Check(ctx); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("health check err=%v, want ErrIntegrity", err)
	}
	cancel()
	if err = <-done; err != nil {
		t.Fatalf("run must stop cleanly on cancel even after a recorded failure: %v", err)
	}
}

func TestNextFullVerificationIsTheNextFiveThirtyTaipei(t *testing.T) {
	cases := map[string]string{
		"2026-10-21T05:29:00+08:00": "2026-10-21T05:30:00+08:00",
		"2026-10-21T05:30:00+08:00": "2026-10-22T05:30:00+08:00",
		"2026-10-21T13:45:00+08:00": "2026-10-22T05:30:00+08:00",
	}
	for now, want := range cases {
		current, _ := time.Parse(time.RFC3339, now)
		expected, _ := time.Parse(time.RFC3339, want)
		host := &Host{config: Config{Now: func() time.Time { return current }}}
		if got := host.untilNextFullVerification(); got != expected.Sub(current) {
			t.Fatalf("now=%s next=%v want %v", now, got, expected.Sub(current))
		}
	}
}
