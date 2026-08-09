package opsruntimetest

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestOpenAppliesVerifiedMigrationsAndRecoversCycleEvidence(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "opsruntime.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	opened, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{
		ReleaseID: "offline-release", TradingDate: "2026-08-10", At: at("2026-08-10T08:45:00+08:00"),
	})
	if err != nil {
		t.Fatal(err)
	}
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{
		CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "offline-host",
		ScheduledAt: at("2026-08-10T09:00:00+08:00"), At: at("2026-08-10T09:00:00+08:00"), Lease: time.Minute,
	})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := store.Heartbeat(context.Background(), opsruntime.HeartbeatInput{
		CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token,
		At: at("2026-08-10T09:00:30+08:00"), Lease: time.Minute,
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := store.Terminal(context.Background(), opsruntime.TerminalInput{
		CycleID: opened.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token,
		Outcome: "offline_complete", TransactionState: "transaction_safe", GovernanceState: "development", At: at("2026-08-10T09:01:00+08:00"),
	}); err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}

	reopened, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer reopened.Close()
	recovery, err := reopened.Recover(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !recovery.EventChain.Valid || recovery.EventChain.Count != 4 || recovery.PendingOutbox != 4 {
		t.Fatalf("recovery = %#v", recovery)
	}
}

func TestOpenRejectsUnexpectedOrModifiedMigration(t *testing.T) {
	migrations := filepath.Join(t.TempDir(), "migrations")
	if err := os.MkdirAll(migrations, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"001_initial.sql", "002_operational_qa_gate.sql"} {
		content, err := os.ReadFile(filepath.Join(repositoryRoot(t), "tools", "ops", "migrations", name))
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(migrations, name), content, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(migrations, "003_unapproved.sql"), []byte("SELECT 1;"), 0o644); err != nil {
		t.Fatal(err)
	}
	if store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "drift.db"), MigrationsDir: migrations}); err == nil {
		_ = store.Close()
		t.Fatal("unexpected migration was accepted")
	}
	if err := os.Remove(filepath.Join(migrations, "003_unapproved.sql")); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(migrations, "001_initial.sql"), []byte("SELECT 1;"), 0o644); err != nil {
		t.Fatal(err)
	}
	if store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "modified.db"), MigrationsDir: migrations}); err == nil {
		_ = store.Close()
		t.Fatal("modified migration was accepted")
	}
}

func TestOpenRejectsRenamedMigrationWithMatchingContent(t *testing.T) {
	migrations := filepath.Join(t.TempDir(), "migrations")
	if err := os.MkdirAll(migrations, 0o755); err != nil {
		t.Fatal(err)
	}
	for source, target := range map[string]string{"001_initial.sql": "001_renamed.sql", "002_operational_qa_gate.sql": "002_operational_qa_gate.sql"} {
		content, err := os.ReadFile(filepath.Join(repositoryRoot(t), "tools", "ops", "migrations", source))
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(migrations, target), content, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	if store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "renamed.db"), MigrationsDir: migrations}); err == nil {
		_ = store.Close()
		t.Fatal("renamed migration was accepted")
	}
}

func TestLifecycleRejectsDuplicateWrongTokenAndExpiredLease(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "lease.db")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	base := at("2026-08-10T09:00:00+08:00")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "lease-release", TradingDate: "2026-08-10", At: base})
	if err != nil {
		t.Fatal(err)
	}
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute}); !errors.Is(err, opsruntime.ErrConflict) {
		t.Fatalf("duplicate err=%v", err)
	}
	if _, err := store.Heartbeat(context.Background(), opsruntime.HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: "wrong", At: base.Add(time.Second), Lease: time.Minute}); !errors.Is(err, opsruntime.ErrToken) {
		t.Fatalf("wrong token err=%v", err)
	}
	if _, err := store.Heartbeat(context.Background(), opsruntime.HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token, At: base.Add(2 * time.Minute), Lease: time.Minute}); !errors.Is(err, opsruntime.ErrExpired) {
		t.Fatalf("expired err=%v", err)
	}
}

func TestClaimAndHeartbeatRejectLeaseOutsideFifteenToThirtySixHundredSeconds(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "lease-bounds", "2026-08-10")
	defer store.Close()
	for _, lease := range []time.Duration{14 * time.Second, 3601 * time.Second} {
		if _, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "claim-bound", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: lease}); err == nil {
			t.Fatalf("Claim lease %s was accepted", lease)
		}
	}
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "heartbeat-bound", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	for _, lease := range []time.Duration{14 * time.Second, 3601 * time.Second} {
		if _, err := store.Heartbeat(context.Background(), opsruntime.HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: "heartbeat-bound", Attempt: 1, Token: claim.Token, At: base.Add(time.Second), Lease: lease}); err == nil {
			t.Fatalf("Heartbeat lease %s was accepted", lease)
		}
	}
}

func TestTerminalRejectsTimeBeforeClaim(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "terminal-time", "2026-08-10")
	defer store.Close()
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := store.Terminal(context.Background(), opsruntime.TerminalInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token, Outcome: "offline_complete", TransactionState: "transaction_safe", GovernanceState: "development", At: base.Add(-time.Second)}); err == nil {
		t.Fatal("terminal before claimed_at was accepted")
	}
}

func TestLateTerminalPersistsAtomicallyAndExactReplayIsIdempotent(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "late-terminal", "2026-08-10")
	defer store.Close()
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: 15 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	terminal := opsruntime.TerminalInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token, Outcome: "offline_complete", TransactionState: "transaction_safe", GovernanceState: "development", At: base.Add(16 * time.Second)}
	if replayed, err := store.Terminal(context.Background(), terminal); replayed || !errors.Is(err, opsruntime.ErrExpired) {
		t.Fatalf("first late terminal replayed=%v err=%v", replayed, err)
	}
	if replayed, err := store.Terminal(context.Background(), terminal); !replayed || err != nil {
		t.Fatalf("late terminal replay replayed=%v err=%v", replayed, err)
	}
	recovery, err := store.Recover(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !recovery.EventChain.Valid || recovery.EventChain.Count != 3 || recovery.PendingOutbox != 3 {
		t.Fatalf("recovery=%#v", recovery)
	}
}

func TestOpenCycleAllowsSameReleaseOnDifferentTradingDates(t *testing.T) {
	store, first, base := newStoreCycle(t, "multi-date", "2026-08-10")
	defer store.Close()
	second, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "multi-date", TradingDate: "2026-08-11", At: base.Add(24 * time.Hour)})
	if err != nil {
		t.Fatal(err)
	}
	if first.CycleID == second.CycleID || second.CycleID != "multi-date:2026-08-11" {
		t.Fatalf("first=%#v second=%#v", first, second)
	}
}

func TestOpenRejectsStoredMigrationNameMismatch(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "stored-name.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}
	command := exec.Command("python", "-B", "-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE schema_migrations SET name='001_renamed.sql' WHERE version=1\"); c.commit(); c.close()", dbPath)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("fault injection: %v output=%s", err, output)
	}
	if reopened, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath}); err == nil {
		_ = reopened.Close()
		t.Fatal("stored migration name mismatch was accepted")
	}
}

func TestHeartbeatFailsClosedForCorruptStoredTimeWithoutPanic(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "corrupt-time.db")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	base := at("2026-08-10T09:00:00+08:00")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "corrupt-time", TradingDate: "2026-08-10", At: base})
	if err != nil {
		t.Fatal(err)
	}
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if err := store.Close(); err != nil {
		t.Fatal(err)
	}
	command := exec.Command("python", "-B", "-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute(\"UPDATE schedule_runs SET claimed_at='invalid-time' WHERE schedule_id='day'\"); c.commit(); c.close()", dbPath)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("fault injection: %v output=%s", err, output)
	}
	reopened, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer reopened.Close()
	if _, err := reopened.Heartbeat(context.Background(), opsruntime.HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token, At: base.Add(time.Second), Lease: time.Minute}); err == nil {
		t.Fatal("corrupt claimed_at was accepted")
	}
}

func TestHeartbeatRejectsTimeBeforeClaim(t *testing.T) {
	store, cycle, base := newStoreCycle(t, "heartbeat-time", "2026-08-10")
	defer store.Close()
	claim, err := store.Claim(context.Background(), opsruntime.ClaimInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	if _, err := store.Heartbeat(context.Background(), opsruntime.HeartbeatInput{CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Token: claim.Token, At: base.Add(-time.Second), Lease: time.Minute}); err == nil {
		t.Fatal("heartbeat before claimed_at was accepted")
	}
}

func TestCycleAndClaimUsePythonIdentifierAndDateValidation(t *testing.T) {
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "validation.db")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	base := at("2026-08-10T09:00:00+08:00")
	for _, input := range []opsruntime.CycleInput{{ReleaseID: "bad release", TradingDate: "2026-08-10", At: base}, {ReleaseID: "valid-release", TradingDate: "2026-99-99", At: base}} {
		if _, err := store.OpenCycle(context.Background(), input); err == nil {
			t.Fatalf("cycle input %#v was accepted", input)
		}
	}
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: "valid-release", TradingDate: "2026-08-10", At: base})
	if err != nil {
		t.Fatal(err)
	}
	for _, input := range []opsruntime.ClaimInput{{CycleID: cycle.CycleID, ScheduleID: "bad schedule", Attempt: 1, Claimant: "test", ScheduledAt: base, At: base, Lease: time.Minute}, {CycleID: cycle.CycleID, ScheduleID: "day", Attempt: 1, Claimant: "bad claimant", ScheduledAt: base, At: base, Lease: time.Minute}} {
		if _, err := store.Claim(context.Background(), input); err == nil {
			t.Fatalf("claim input %#v was accepted", input)
		}
	}
}

func TestOpenAcceptsSchemaInitializedByPythonOpsOracle(t *testing.T) {
	dbPath := filepath.Join(t.TempDir(), "python-ops.db")
	command := exec.Command("python", "-B", "tools/ops/bin/ops.py", "--db", dbPath, "db", "init")
	command.Dir = repositoryRoot(t)
	if output, err := command.CombinedOutput(); err != nil {
		t.Fatalf("python ops db init: %v output=%s", err, output)
	}
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	recovery, err := store.Recover(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	if !recovery.EventChain.Valid || recovery.EventChain.Count != 0 || recovery.PendingOutbox != 0 {
		t.Fatalf("recovery = %#v", recovery)
	}
}

func at(value string) time.Time {
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		panic(err)
	}
	return parsed
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	current, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	for {
		if _, err := os.Stat(filepath.Join(current, "tools", "ops", "migrations")); err == nil {
			return current
		}
		parent := filepath.Dir(current)
		if parent == current {
			t.Fatal("repository root not found")
		}
		current = parent
	}
}

func newStoreCycle(t *testing.T, releaseID, tradingDate string) (*opsruntime.Store, opsruntime.Cycle, time.Time) {
	t.Helper()
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: filepath.Join(t.TempDir(), "ops.db")})
	if err != nil {
		t.Fatal(err)
	}
	base := at("2026-08-10T09:00:00+08:00")
	cycle, err := store.OpenCycle(context.Background(), opsruntime.CycleInput{ReleaseID: releaseID, TradingDate: tradingDate, At: base})
	if err != nil {
		_ = store.Close()
		t.Fatal(err)
	}
	return store, cycle, base
}
