package opsruntime

import (
	"context"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestDiagnosticPaperQueuePermitsOneRecoverableCycleAndThenExpires(t *testing.T) {
	ctx := context.Background()
	store := openTestStore(t, ctx)
	defer store.Close()
	at := time.Date(2026, 8, 13, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	request := []byte(`{"diagnostic_paper_schema_version":1,"cycle_id":"diagnostic-20260813"}`)

	if err := store.SubmitDiagnosticPaper(ctx, DiagnosticPaperSubmission{CycleID: "diagnostic-20260813", RequestJSON: request, At: at}); err != nil {
		t.Fatal(err)
	}
	if err := store.SubmitDiagnosticPaper(ctx, DiagnosticPaperSubmission{CycleID: "diagnostic-20260813", RequestJSON: request, At: at.Add(time.Second)}); err != nil {
		t.Fatalf("same request must be idempotent: %v", err)
	}
	pending, err := store.PendingDiagnosticPaper(ctx)
	if err != nil || pending.CycleID != "diagnostic-20260813" || string(pending.RequestJSON) != string(request) || pending.State != DiagnosticPaperSubmitted {
		t.Fatalf("unexpected pending cycle: %#v %v", pending, err)
	}
	if err = store.RecordDiagnosticPaperState(ctx, DiagnosticPaperStateChange{CycleID: pending.CycleID, State: DiagnosticPaperEntryReconciled, Details: map[string]any{"position": 1}, At: at.Add(time.Minute)}); err != nil {
		t.Fatal(err)
	}
	recovered, err := store.PendingDiagnosticPaper(ctx)
	if err != nil || recovered.State != DiagnosticPaperEntryReconciled {
		t.Fatalf("latest durable state must be recoverable: %#v %v", recovered, err)
	}
	verifiedStates := []DiagnosticPaperStateChange{
		{CycleID: pending.CycleID, State: DiagnosticPaperRiskApproved, Details: map[string]any{"reason_code": "approved"}, At: at.Add(2 * time.Minute)},
		{CycleID: pending.CycleID, State: DiagnosticPaperEntrySubmitted, Details: map[string]any{"client_order_id": pending.CycleID + "-entry"}, At: at.Add(3 * time.Minute)},
		{CycleID: pending.CycleID, State: DiagnosticPaperEntryReconciled, Details: map[string]any{"client_order_id": pending.CycleID + "-entry", "external_verified": true, "request_sha256": strings.Repeat("a", 64), "last_event_sha256": strings.Repeat("b", 64)}, At: at.Add(4 * time.Minute)},
		{CycleID: pending.CycleID, State: DiagnosticPaperExitSubmitted, Details: map[string]any{"client_order_id": pending.CycleID + "-exit"}, At: at.Add(5 * time.Minute)},
		{CycleID: pending.CycleID, State: DiagnosticPaperExitReconciled, Details: map[string]any{"client_order_id": pending.CycleID + "-exit", "external_verified": true, "request_sha256": strings.Repeat("c", 64), "last_event_sha256": strings.Repeat("d", 64)}, At: at.Add(6 * time.Minute)},
	}
	for _, state := range verifiedStates {
		if err = store.RecordDiagnosticPaperState(ctx, state); err != nil {
			t.Fatal(err)
		}
	}
	if err = store.RecordDiagnosticPaperState(ctx, DiagnosticPaperStateChange{CycleID: pending.CycleID, State: DiagnosticPaperCompleted, Details: map[string]any{"position": 0, "reconciled": true, "execution_integrity": "passed", "edge_qualification": "UNKNOWN", "review_present": true}, At: at.Add(5 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if _, err = store.PendingDiagnosticPaper(ctx); !errors.Is(err, ErrNoPendingDiagnosticPaper) {
		t.Fatalf("completed cycle must not remain pending: %v", err)
	}
	if err = store.SubmitDiagnosticPaper(ctx, DiagnosticPaperSubmission{CycleID: "diagnostic-20260814", RequestJSON: []byte(`{"diagnostic_paper_schema_version":1,"cycle_id":"diagnostic-20260814"}`), At: at.Add(24 * time.Hour)}); !errors.Is(err, ErrDiagnosticPaperExpired) {
		t.Fatalf("one successful cycle must permanently expire diagnostic mode: %v", err)
	}
}

func TestDiagnosticPaperQueueRejectsCompetingOrChangedSubmission(t *testing.T) {
	ctx := context.Background()
	store := openTestStore(t, ctx)
	defer store.Close()
	at := time.Date(2026, 8, 13, 8, 15, 0, 0, time.UTC)
	first := DiagnosticPaperSubmission{CycleID: "diagnostic-20260813", RequestJSON: []byte(`{"diagnostic_paper_schema_version":1,"cycle_id":"diagnostic-20260813"}`), At: at}
	if err := store.SubmitDiagnosticPaper(ctx, first); err != nil {
		t.Fatal(err)
	}
	changed := first
	changed.RequestJSON = []byte(`{"diagnostic_paper_schema_version":1,"cycle_id":"diagnostic-20260813","changed":true}`)
	if err := store.SubmitDiagnosticPaper(ctx, changed); !errors.Is(err, ErrConflict) {
		t.Fatalf("changed replay must conflict: %v", err)
	}
	competing := DiagnosticPaperSubmission{CycleID: "diagnostic-20260814", RequestJSON: []byte(`{"diagnostic_paper_schema_version":1,"cycle_id":"diagnostic-20260814"}`), At: at}
	if err := store.SubmitDiagnosticPaper(ctx, competing); !errors.Is(err, ErrConflict) {
		t.Fatalf("only one active diagnostic cycle is allowed: %v", err)
	}
}

func TestDiagnosticPaperCompletionRequiresVerifiedRoundTripAndReview(t *testing.T) {
	ctx := context.Background()
	store := openTestStore(t, ctx)
	defer store.Close()
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	cycleID := "diagnostic-20260813"
	releaseID := "diagnostic-paper-release"
	if _, err := store.db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'operational_ready',?,?,?,?,?)`, releaseID, "1.0.0", "workspace/releases/diagnostic.yaml", strings.Repeat("a", 64), strings.Repeat("b", 64), stamp(at), stamp(at)); err != nil {
		t.Fatal(err)
	}
	operationalCycle, err := store.OpenDiagnosticCycle(ctx, CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-13", At: at})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(ctx, ClaimInput{CycleID: operationalCycle.CycleID, ScheduleID: "one-time-aws-diagnostic-paper", Claimant: "aws-systemd", Attempt: 1, ScheduledAt: at, At: at, Lease: 15 * time.Minute}); err != nil {
		t.Fatal(err)
	}
	request := []byte(`{"diagnostic_paper_schema_version":2,"cycle_id":"diagnostic-20260813","operational_release_id":"diagnostic-paper-release"}`)
	if err := store.SubmitDiagnosticPaper(ctx, DiagnosticPaperSubmission{CycleID: cycleID, RequestJSON: request, At: at}); err != nil {
		t.Fatal(err)
	}
	completed := DiagnosticPaperStateChange{CycleID: cycleID, State: DiagnosticPaperCompleted, Details: map[string]any{
		"position": 0, "reconciled": true, "execution_integrity": "passed",
		"edge_qualification": "UNKNOWN", "review_present": true,
	}, At: at.Add(time.Minute)}
	if err := store.RecordDiagnosticPaperState(ctx, completed); err == nil {
		t.Fatal("completion without a verified entry and exit chain must be rejected")
	}
	states := []DiagnosticPaperStateChange{
		{CycleID: cycleID, State: DiagnosticPaperRiskApproved, Details: map[string]any{"reason_code": "approved"}, At: at.Add(time.Second)},
		{CycleID: cycleID, State: DiagnosticPaperEntrySubmitted, Details: map[string]any{"client_order_id": cycleID + "-entry"}, At: at.Add(2 * time.Second)},
		{CycleID: cycleID, State: DiagnosticPaperEntryReconciled, Details: map[string]any{"client_order_id": cycleID + "-entry", "external_verified": true, "request_sha256": strings.Repeat("a", 64), "last_event_sha256": strings.Repeat("b", 64)}, At: at.Add(3 * time.Second)},
		{CycleID: cycleID, State: DiagnosticPaperExitSubmitted, Details: map[string]any{"client_order_id": cycleID + "-exit"}, At: at.Add(4 * time.Second)},
		{CycleID: cycleID, State: DiagnosticPaperExitReconciled, Details: map[string]any{"client_order_id": cycleID + "-exit", "external_verified": true, "request_sha256": strings.Repeat("c", 64), "last_event_sha256": strings.Repeat("d", 64)}, At: at.Add(5 * time.Second)},
	}
	for _, state := range states {
		if err := store.RecordDiagnosticPaperState(ctx, state); err != nil {
			t.Fatalf("record %s: %v", state.State, err)
		}
	}
	completed.At = at.Add(6 * time.Second)
	if err := store.RecordDiagnosticPaperState(ctx, completed); err != nil {
		t.Fatalf("verified round trip completion rejected: %v", err)
	}
}

func TestDiagnosticPaperScheduleRequiresOperationalReleaseAndUniqueClaim(t *testing.T) {
	ctx := context.Background()
	store := openTestStore(t, ctx)
	defer store.Close()
	at := time.Date(2026, 8, 13, 8, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	releaseID := "diagnostic-paper-release"
	if _, err := store.db.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,'frozen',?,?,?,?,?)`, releaseID, "1.0.0", "workspace/releases/diagnostic.yaml", strings.Repeat("a", 64), strings.Repeat("b", 64), stamp(at), stamp(at)); err != nil {
		t.Fatal(err)
	}
	if _, err := store.OpenDiagnosticCycle(ctx, CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-13", At: at}); err == nil {
		t.Fatal("a frozen but not operational-ready release must not open the diagnostic cycle")
	}
	if _, err := store.db.ExecContext(ctx, "UPDATE releases SET state='operational_ready' WHERE release_id=?", releaseID); err != nil {
		t.Fatal(err)
	}
	cycle, err := store.OpenDiagnosticCycle(ctx, CycleInput{ReleaseID: releaseID, TradingDate: "2026-08-13", At: at})
	if err != nil {
		t.Fatal(err)
	}
	claimInput := ClaimInput{CycleID: cycle.CycleID, ScheduleID: "one-time-aws-diagnostic-paper", Claimant: "aws-systemd", Attempt: 1, ScheduledAt: at, At: at, Lease: 15 * time.Minute}
	if _, err = store.Claim(ctx, claimInput); err != nil {
		t.Fatal(err)
	}
	if _, err = store.Claim(ctx, claimInput); !errors.Is(err, ErrConflict) {
		t.Fatalf("duplicate claim must fail closed: %v", err)
	}
}

func openTestStore(t *testing.T, ctx context.Context) *Store {
	t.Helper()
	root := t.TempDir()
	store, err := open(ctx, OpenConfig{Path: filepath.Join(root, "runtime.sqlite3")}, filepath.Join("..", "..", "tools", "ops", "migrations"))
	if err != nil {
		t.Fatal(err)
	}
	return store
}
