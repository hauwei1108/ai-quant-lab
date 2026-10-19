package opsruntime

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestPaperDecisionWorkerReceiptRejectsDuplicateAndForeignCompletion(t *testing.T) {
	ctx := context.Background()
	store, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "worker.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	at := time.Date(2026, 10, 19, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	if err = store.InitializePortfolioRehearsalRelease(ctx, PortfolioRehearsalReleaseInput{ReleaseID: "portfolio-rehearsal-worker-test", ContextPath: "workspace/context/test.json", ContextSHA256: strings.Repeat("a", 64), At: at}); err != nil {
		t.Fatal(err)
	}
	request := PaperWorkerReceipt{ReleaseID: "portfolio-rehearsal-worker-test", TradingDate: "2026-10-19", Phase: "premarket", ContextSHA256: strings.Repeat("a", 64), ProgramSHA256: strings.Repeat("b", 64), ImageDigest: "example.invalid/runtime@sha256:" + strings.Repeat("c", 64), InvocationID: strings.Repeat("d", 32), ScheduledAt: at, StartedAt: at, DeadlineAt: at.Add(20 * time.Minute)}
	started, err := store.StartPaperWorker(ctx, request)
	if err != nil || !started {
		t.Fatalf("start=%t %v", started, err)
	}
	duplicate := request
	duplicate.InvocationID = strings.Repeat("e", 32)
	if started, err = store.StartPaperWorker(ctx, duplicate); err != nil || started {
		t.Fatalf("duplicate created another worker: %t %v", started, err)
	}
	duplicate.Status, duplicate.Reason, duplicate.ExitCode, duplicate.CompletedAt = "failed", "worker_interrupted", 1, at.Add(time.Minute)
	if err = store.FinishPaperWorker(ctx, duplicate); err == nil {
		t.Fatal("foreign invocation completed another worker")
	}
	request.Status, request.Reason, request.CompletedAt = "succeeded", "decision_accepted", at.Add(time.Minute)
	if err = store.FinishPaperWorker(ctx, request); err != nil {
		t.Fatal(err)
	}
	if err = store.FinishPaperWorker(ctx, request); err != nil {
		t.Fatalf("identical completion not idempotent: %v", err)
	}
	observed, found, err := store.PaperWorker(ctx, request.ReleaseID, request.TradingDate, request.Phase)
	if err != nil || !found || observed.Status != "succeeded" || observed.InvocationID != request.InvocationID {
		t.Fatalf("receipt=%+v found=%t %v", observed, found, err)
	}
	request.Reason = "different_result"
	if err = store.FinishPaperWorker(ctx, request); err == nil {
		t.Fatal("immutable terminal result changed")
	}
}
