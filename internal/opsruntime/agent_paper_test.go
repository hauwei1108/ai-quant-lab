package opsruntime

import (
	"context"
	"path/filepath"
	"testing"
	"time"
)

func TestOpenAgentPaperCycleAcceptsCanaryRelease(t *testing.T) {
	ctx := context.Background()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })

	now := time.Date(2026, 8, 21, 8, 30, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	if _, err = store.db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`,
		"agent-paper-canary-release", "1.0.0", "canary", "workspace/releases/agent-paper.yaml", testSHA256, testSHA256, stamp(now), stamp(now)); err != nil {
		t.Fatal(err)
	}

	cycle, err := store.OpenAgentPaperCycle(ctx, CycleInput{ReleaseID: "agent-paper-canary-release", TradingDate: "2026-08-21", At: now})
	if err != nil {
		t.Fatalf("canary release must be able to open its formal Paper cycle: %v", err)
	}
	if cycle.State != "running" || cycle.ReleaseID != "agent-paper-canary-release" {
		t.Fatalf("unexpected cycle: %+v", cycle)
	}
	if err = store.RecordAgentPaperState(ctx, AgentPaperStateInput{ReleaseID: cycle.ReleaseID, CycleID: "agent-paper-20260821", State: "opening_window_reached", Details: map[string]any{"action": "cash"}, At: now}); err != nil {
		t.Fatal(err)
	}
	states, err := store.AgentPaperStates(ctx, cycle.ReleaseID, "2026-08-21")
	if err != nil || len(states) != 1 || states[0].State != "opening_window_reached" {
		t.Fatalf("states=%+v err=%v", states, err)
	}
}

func TestAgentPaperControlSmokeAllowsUnreleasedZeroTransactionDiagnostic(t *testing.T) {
	ctx := context.Background()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	now := time.Date(2026, 8, 20, 13, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	status, err := store.RecordAgentPaperControlSmoke(ctx, "agent-paper-candidate-release", testSHA256, now)
	if err != nil {
		t.Fatal(err)
	}
	if status.ReleaseState != "unreleased" || !status.IntegrityValid || status.EventCount != 1 || status.PendingArtifacts != 1 || status.DayResultCount != 0 {
		t.Fatalf("unexpected diagnostic status: %+v", status)
	}
}

func TestAgentPaperControlSmokeAllowsDraftLightweightEntryRehearsal(t *testing.T) {
	ctx := context.Background()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	now := time.Date(2026, 8, 20, 21, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	if _, err = store.db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`,
		"agent-paper-draft-release", "1.0.0", "draft", "workspace/automation/runtime-control/releases/agent-paper.yaml", testSHA256, testSHA256, stamp(now), stamp(now)); err != nil {
		t.Fatal(err)
	}
	status, err := store.RecordAgentPaperControlSmoke(ctx, "agent-paper-draft-release", testSHA256, now)
	if err != nil {
		t.Fatal(err)
	}
	if status.ReleaseState != "draft" || !status.IntegrityValid || status.EventCount != 1 || status.PendingArtifacts != 1 || status.DayResultCount != 0 {
		t.Fatalf("unexpected draft rehearsal status: %+v", status)
	}
}

func TestAgentPaperNotificationDeliveryIsAppendOnlyAndIdempotent(t *testing.T) {
	ctx := context.Background()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = store.Close() })
	key := "2026-08-25-premarket-codex"
	if delivered, err := store.AgentPaperNotificationDelivered(ctx, key); err != nil || delivered {
		t.Fatalf("delivered=%v err=%v", delivered, err)
	}
	if replay, err := store.RecordAgentPaperNotificationDelivered(ctx, key, time.Now()); err != nil || replay {
		t.Fatalf("replay=%v err=%v", replay, err)
	}
	if replay, err := store.RecordAgentPaperNotificationDelivered(ctx, key, time.Now()); err != nil || !replay {
		t.Fatalf("replay=%v err=%v", replay, err)
	}
}

const testSHA256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
