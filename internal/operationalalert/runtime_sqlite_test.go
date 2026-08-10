package operationalalert_test

import (
	"context"
	"errors"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
	"github.com/hauwei1108/ai-quant-lab/internal/alertstore"
	"github.com/hauwei1108/ai-quant-lab/internal/operationalalert"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestRuntimeRecordsDeliveredReceiptInSQLiteAndSuppressesDuplicateSend(t *testing.T) {
	ctx := context.Background()
	store := openAlertStore(t, ctx)
	defer store.Close()
	queued := queueAlert(t, ctx, store, "alert-delivered", "delivery-dedup")
	transport := &recordingTransport{receipt: alertdelivery.ProviderReceipt{MessageID: "message-1", ThreadID: "thread-1"}}
	runtime, err := operationalalert.NewRuntime(store, transport, fixedClock{at: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}

	record, err := runtime.Dispatch(ctx, queued.AlertID)
	if err != nil || record.Status != alertstore.StatusDelivered || transport.calls != 1 {
		t.Fatalf("record=%+v err=%v calls=%d", record, err, transport.calls)
	}
	loaded, err := store.Get(ctx, queued.AlertID)
	if err != nil || loaded.Status != alertstore.StatusDelivered {
		t.Fatalf("loaded=%+v err=%v", loaded, err)
	}
	if _, err = runtime.Dispatch(ctx, queued.AlertID); !errors.Is(err, alertstore.ErrNotDispatchable) || transport.calls != 1 {
		t.Fatalf("error=%v calls=%d", err, transport.calls)
	}
}

func TestRuntimeRecordsAmbiguousSendAsUnknownAndNeverRetries(t *testing.T) {
	ctx := context.Background()
	store := openAlertStore(t, ctx)
	defer store.Close()
	queued := queueAlert(t, ctx, store, "alert-unknown", "unknown-dedup")
	transport := &recordingTransport{err: alertdelivery.ErrDeliveryOutcomeUnknown}
	runtime, err := operationalalert.NewRuntime(store, transport, fixedClock{at: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}

	record, err := runtime.Dispatch(ctx, queued.AlertID)
	if err == nil || record.Status != alertstore.StatusUnknown || transport.calls != 1 {
		t.Fatalf("record=%+v err=%v calls=%d", record, err, transport.calls)
	}
	if _, err = runtime.Dispatch(ctx, queued.AlertID); !errors.Is(err, alertstore.ErrNotDispatchable) || transport.calls != 1 {
		t.Fatalf("error=%v calls=%d", err, transport.calls)
	}
}

func TestRuntimeRetriesOnlyDefiniteFailureAndThenRecordsDelivery(t *testing.T) {
	ctx := context.Background()
	store := openAlertStore(t, ctx)
	defer store.Close()
	queued := queueAlert(t, ctx, store, "alert-retry", "retry-dedup")
	transport := &recordingTransport{err: errors.New("provider rejected request")}
	runtime, err := operationalalert.NewRuntime(store, transport, fixedClock{at: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}
	failed, err := runtime.Dispatch(ctx, queued.AlertID)
	if err == nil || failed.Status != alertstore.StatusFailed || transport.calls != 1 {
		t.Fatalf("record=%+v err=%v calls=%d", failed, err, transport.calls)
	}
	transport.err = nil
	transport.receipt = alertdelivery.ProviderReceipt{MessageID: "message-2", ThreadID: "thread-2"}
	delivered, err := runtime.Dispatch(ctx, queued.AlertID)
	if err != nil || delivered.Status != alertstore.StatusDelivered || transport.calls != 2 {
		t.Fatalf("record=%+v err=%v calls=%d", delivered, err, transport.calls)
	}
}

func openAlertStore(t *testing.T, ctx context.Context) *alertstore.Store {
	t.Helper()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	ops, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err = ops.Close(); err != nil {
		t.Fatal(err)
	}
	store, err := alertstore.Open(ctx, dbPath)
	if err != nil {
		t.Fatal(err)
	}
	return store
}

func queueAlert(t *testing.T, ctx context.Context, store *alertstore.Store, alertID, dedup string) alertstore.Record {
	t.Helper()
	record, _, err := store.Queue(ctx, alertstore.QueueInput{
		AlertID: alertID, TaskID: "paper-runtime-20260810", Severity: "critical", Category: "service_failure",
		Summary: "runtime unavailable", Details: []string{"zero orders submitted"}, RecommendedAction: "keep service stopped", DeduplicationKey: dedup,
		DeliveryAuthorized: true,
		OccurredAt:         time.Date(2026, 8, 10, 11, 59, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)), CreatedAt: time.Date(2026, 8, 10, 12, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60)),
	})
	if err != nil {
		t.Fatal(err)
	}
	return record
}

type recordingTransport struct {
	receipt alertdelivery.ProviderReceipt
	err     error
	calls   int
}

func (t *recordingTransport) Send(context.Context, alertdelivery.Alert) (alertdelivery.ProviderReceipt, error) {
	t.calls++
	return t.receipt, t.err
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }
