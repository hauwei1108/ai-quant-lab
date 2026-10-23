package opsruntime

import (
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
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
	var payload string
	if err := store.db.QueryRow(`SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=?`, agentPaperNotificationEventType, key).Scan(&payload); err != nil || !strings.Contains(payload, `"delivery":"local_recorded"`) {
		t.Fatalf("receipt payload %q %v", payload, err)
	}
}

const testSHA256 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"

func TestControlSmokeExecutesIsolatedLifecycleAndArchivesNativeChecks(t *testing.T) {
	ctx := context.Background()
	directory := t.TempDir()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(directory, "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if _, err := store.RecordAgentPaperControlSmoke(ctx, "repair-candidate", testSHA256, time.Now()); err != nil {
		t.Fatal(err)
	}
	var raw string
	if err := store.db.QueryRow(`SELECT payload_json FROM runtime_events WHERE event_type='paper.agent_control_smoke'`).Scan(&raw); err != nil {
		t.Fatal(err)
	}
	var payload struct {
		Schema int              `json:"agent_paper_control_smoke_schema_version"`
		Checks map[string]bool  `json:"control_checks"`
		Trace  []map[string]any `json:"control_trace"`
	}
	if err := json.Unmarshal([]byte(raw), &payload); err != nil {
		t.Fatal(err)
	}
	if payload.Schema != 2 {
		t.Fatalf("smoke schema=%d, no lifecycle proof", payload.Schema)
	}
	for _, name := range []string{"cycle_created", "claim_acquired", "duplicate_claim_rejected", "invalid_token_rejected", "heartbeat_recorded", "terminal_recorded", "terminal_replay_idempotent", "terminal_conflict_rejected", "terminal_readback", "event_chain_valid"} {
		if !payload.Checks[name] {
			t.Fatalf("missing executed check %s", name)
		}
	}
	if len(payload.Trace) < 4 {
		t.Fatal("missing native trace")
	}
	var decoded map[string]any
	if err := json.Unmarshal([]byte(raw), &decoded); err != nil {
		t.Fatal(err)
	}
	canonicalTrace, err := canonicalJSON(decoded["control_trace"])
	if err != nil || digest(canonicalTrace) != decoded["control_trace_sha256"] {
		t.Fatal("trace hash does not survive canonical JSON decoding")
	}
	var cycles, schedules int
	if err := store.db.QueryRow("SELECT COUNT(*) FROM cycles").Scan(&cycles); err != nil {
		t.Fatal(err)
	}
	if err := store.db.QueryRow("SELECT COUNT(*) FROM schedule_runs").Scan(&schedules); err != nil {
		t.Fatal(err)
	}
	if cycles != 0 || schedules != 0 {
		t.Fatal("rehearsal polluted operational cycles")
	}
	leftovers, err := filepath.Glob(filepath.Join(directory, ".agent-paper-control-*"))
	if err != nil || len(leftovers) != 0 {
		t.Fatalf("temporary rehearsal remained: %v %v", leftovers, err)
	}
}

func TestControlSmokeFailsWhenCanonicalEvidenceCannotBeWritten(t *testing.T) {
	ctx := context.Background()
	directory := t.TempDir()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(directory, "runtime.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	if _, err := store.db.ExecContext(ctx, "PRAGMA query_only = ON"); err != nil {
		t.Fatal(err)
	}
	if _, err := store.RecordAgentPaperControlSmoke(ctx, "repair-candidate", testSHA256, time.Now()); err == nil {
		t.Fatal("read-only canonical store reported success")
	}
	var count int
	if err := store.db.QueryRow("SELECT COUNT(*) FROM runtime_events").Scan(&count); err != nil || count != 0 {
		t.Fatalf("unexpected recorded success: count=%d err=%v", count, err)
	}
	leftovers, err := filepath.Glob(filepath.Join(directory, ".agent-paper-control-*"))
	if err != nil || len(leftovers) != 0 {
		t.Fatalf("temporary files remained: %v %v", leftovers, err)
	}
}
