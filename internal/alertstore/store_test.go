package alertstore_test

import (
	"context"
	"errors"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertstore"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestQueuePersistsOneImmutablePendingAlertInRuntimeSQLite(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	prepareRuntimeDatabase(t, ctx, dbPath)

	store, err := alertstore.Open(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	input := alertstore.QueueInput{
		AlertID:            "alert-4e2f1cf98ee33d27a1ab",
		TaskID:             "paper-runtime-20260810",
		Severity:           "critical",
		Category:           "service_failure",
		Summary:            "runtime unavailable",
		Details:            []string{"zero orders submitted"},
		RecommendedAction:  "keep service stopped",
		DeduplicationKey:   "service-failure-20260810",
		DeliveryAuthorized: true,
		OccurredAt:         time.Date(2026, 8, 10, 12, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
		CreatedAt:          time.Date(2026, 8, 10, 12, 1, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
	}
	record, replay, err := store.Queue(ctx, input)
	if err != nil {
		t.Fatal(err)
	}
	if replay || record.Status != alertstore.StatusPending || record.AlertID != input.AlertID {
		t.Fatalf("record=%+v replay=%v", record, replay)
	}

	replayed, replay, err := store.Queue(ctx, input)
	if err != nil {
		t.Fatal(err)
	}
	if !replay || replayed != record {
		t.Fatalf("record=%+v replayed=%+v replay=%v", record, replayed, replay)
	}

	conflict := input
	conflict.Summary = "different content"
	if _, _, err = store.Queue(ctx, conflict); !errors.Is(err, alertstore.ErrConflict) {
		t.Fatalf("error=%v", err)
	}

	loaded, err := store.Get(ctx, input.AlertID)
	if err != nil {
		t.Fatal(err)
	}
	if loaded != record {
		t.Fatalf("loaded=%+v record=%+v", loaded, record)
	}
}

func TestUnknownDeliveryIsAppendOnlyAndNeverAutomaticallyReclaimed(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	prepareRuntimeDatabase(t, ctx, dbPath)
	store, err := alertstore.Open(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	input := queueInput("alert-unknown", "unknown-delivery")
	if _, _, err = store.Queue(ctx, input); err != nil {
		t.Fatal(err)
	}
	claim, err := store.ClaimDelivery(ctx, input.AlertID, input.CreatedAt.Add(time.Minute))
	if err != nil {
		t.Fatal(err)
	}
	if claim.Attempt != 1 || claim.AlertID != input.AlertID || len(claim.Payload) == 0 {
		t.Fatalf("claim=%+v", claim)
	}

	outcome := alertstore.DeliveryOutcome{
		AlertID:      input.AlertID,
		Attempt:      claim.Attempt,
		Status:       alertstore.StatusUnknown,
		FailureClass: "provider_response_timeout",
		OccurredAt:   input.CreatedAt.Add(2 * time.Minute),
	}
	record, replay, err := store.RecordDelivery(ctx, outcome)
	if err != nil {
		t.Fatal(err)
	}
	if replay || record.Status != alertstore.StatusUnknown {
		t.Fatalf("record=%+v replay=%v", record, replay)
	}
	replayed, replay, err := store.RecordDelivery(ctx, outcome)
	if err != nil {
		t.Fatal(err)
	}
	if !replay || replayed != record {
		t.Fatalf("record=%+v replayed=%+v replay=%v", record, replayed, replay)
	}
	if _, err = store.ClaimDelivery(ctx, input.AlertID, input.CreatedAt.Add(3*time.Minute)); !errors.Is(err, alertstore.ErrNotDispatchable) {
		t.Fatalf("error=%v", err)
	}
	summary, err := store.GetDelivery(ctx, input.AlertID)
	if err != nil {
		t.Fatal(err)
	}
	if summary.Status != alertstore.StatusUnknown || summary.Attempt != 1 || summary.FailureClass != "provider_response_timeout" {
		t.Fatalf("summary=%+v", summary)
	}
}

func TestUnauthorizedAlertReceiptReportsAwaitingAuthorization(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	prepareRuntimeDatabase(t, ctx, dbPath)
	store, err := alertstore.Open(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()

	input := queueInput("alert-awaiting-authorization", "awaiting-authorization")
	input.DeliveryAuthorized = false
	if _, _, err = store.Queue(ctx, input); err != nil {
		t.Fatal(err)
	}

	summary, err := store.GetDelivery(ctx, input.AlertID)
	if err != nil {
		t.Fatal(err)
	}
	if summary.Status != alertstore.StatusAwaitingAuthorization || summary.Attempt != 0 {
		t.Fatalf("summary=%+v", summary)
	}
}

func queueInput(alertID, dedup string) alertstore.QueueInput {
	return alertstore.QueueInput{
		AlertID:            alertID,
		TaskID:             "paper-runtime-20260810",
		Severity:           "critical",
		Category:           "service_failure",
		Summary:            "runtime unavailable",
		Details:            []string{"zero orders submitted"},
		RecommendedAction:  "keep service stopped",
		DeduplicationKey:   dedup,
		DeliveryAuthorized: true,
		OccurredAt:         time.Date(2026, 8, 10, 12, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
		CreatedAt:          time.Date(2026, 8, 10, 12, 1, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
	}
}

func prepareRuntimeDatabase(t *testing.T, ctx context.Context, path string) {
	t.Helper()
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
}
