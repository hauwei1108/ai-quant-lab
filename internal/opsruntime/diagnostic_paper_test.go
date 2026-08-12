package opsruntime

import (
	"context"
	"errors"
	"path/filepath"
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
	if err = store.RecordDiagnosticPaperState(ctx, DiagnosticPaperStateChange{CycleID: pending.CycleID, State: DiagnosticPaperCompleted, Details: map[string]any{"position": 0, "reconciled": true}, At: at.Add(5 * time.Hour)}); err != nil {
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

func openTestStore(t *testing.T, ctx context.Context) *Store {
	t.Helper()
	root := t.TempDir()
	store, err := open(ctx, OpenConfig{Path: filepath.Join(root, "runtime.sqlite3")}, filepath.Join("..", "..", "tools", "ops", "migrations"))
	if err != nil {
		t.Fatal(err)
	}
	return store
}
