package alertdelivery

import (
	"context"
	"errors"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func TestDeliveryRecordsSuccessFailureUnknownAndDeduplicatesWithoutRecipientData(t *testing.T) {
	clock := fixedClock{at: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	service, err := New(&recordingTransport{receipt: ProviderReceipt{MessageID: "gmail-message-1", ThreadID: "gmail-thread-1"}}, NewMemoryDeduplicator(), clock)
	if err != nil {
		t.Fatal(err)
	}
	success, err := service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("service smoke failed"), ReportGateVerified: true})
	if err != nil || success.Status != StatusDelivered {
		t.Fatalf("receipt=%#v err=%v", success, err)
	}
	repeat, err := service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("service smoke failed"), ReportGateVerified: true})
	if err != nil || repeat.Status != StatusDeduplicated {
		t.Fatalf("receipt=%#v err=%v", repeat, err)
	}
	failure, err := mustDelivery(t, errors.New("transport failure"))
	if err == nil || failure.Status != StatusFailed {
		t.Fatalf("receipt=%#v err=%v", failure, err)
	}
	unknown, err := mustDelivery(t, ErrDeliveryOutcomeUnknown)
	if err == nil || unknown.Status != StatusUnknown {
		t.Fatalf("receipt=%#v err=%v", unknown, err)
	}
}

func TestDeliveryClaimsBeforeSendSoConcurrentCallsSendOnce(t *testing.T) {
	transport := &recordingTransport{receipt: ProviderReceipt{MessageID: "message", ThreadID: "thread"}}
	service, err := New(transport, NewMemoryDeduplicator(), fixedClock{at: time.Now()})
	if err != nil {
		t.Fatal(err)
	}
	alert := Alert{ID: "concurrent", Payload: []byte("deidentified"), ReportGateVerified: true}
	var wait sync.WaitGroup
	wait.Add(2)
	for range 2 {
		go func() {
			defer wait.Done()
			_, _ = service.Deliver(context.Background(), alert)
		}()
	}
	wait.Wait()
	if transport.Calls() != 1 {
		t.Fatalf("provider sends=%d want=1", transport.Calls())
	}
}

func TestPersistentDeduplicatorPersistsMultipleUniqueClaimsOnWindows(t *testing.T) {
	path := filepath.Join(t.TempDir(), "alert-dedup.json")
	dedup, err := NewPersistentDeduplicator(path)
	if err != nil {
		t.Fatal(err)
	}
	defer dedup.Close()
	for _, key := range []string{hash("first"), hash("second")} {
		claimed, claimErr := dedup.Claim(key)
		if claimErr != nil || !claimed {
			t.Fatalf("key=%s claimed=%v err=%v", key, claimed, claimErr)
		}
	}
	restarted, err := NewPersistentDeduplicator(path)
	if err != nil {
		t.Fatal(err)
	}
	defer restarted.Close()
	claimed, err := restarted.Claim(hash("second"))
	if err != nil || claimed {
		t.Fatalf("restarted duplicate claimed=%v err=%v", claimed, err)
	}
}

func TestPersistentDeduplicatorRejectsSameAlertAfterRestart(t *testing.T) {
	path := filepath.Join(t.TempDir(), "alert-dedup.json")
	first, err := NewPersistentDeduplicator(path)
	if err != nil {
		t.Fatal(err)
	}
	defer first.Close()
	service, err := New(&recordingTransport{receipt: ProviderReceipt{MessageID: "message", ThreadID: "thread"}}, first, fixedClock{at: time.Now()})
	if err != nil {
		t.Fatal(err)
	}
	alert := Alert{ID: "same-major-anomaly", Payload: []byte("deidentified"), ReportGateVerified: true}
	if _, err = service.Deliver(context.Background(), alert); err != nil {
		t.Fatal(err)
	}
	restarted, err := NewPersistentDeduplicator(path)
	if err != nil {
		t.Fatal(err)
	}
	defer restarted.Close()
	service, err = New(&recordingTransport{receipt: ProviderReceipt{MessageID: "new-message", ThreadID: "new-thread"}}, restarted, fixedClock{at: time.Now()})
	if err != nil {
		t.Fatal(err)
	}
	receipt, err := service.Deliver(context.Background(), alert)
	if err != nil || receipt.Status != StatusDeduplicated {
		t.Fatalf("receipt=%+v err=%v", receipt, err)
	}
}

func mustDelivery(t *testing.T, transportErr error) (Receipt, error) {
	t.Helper()
	service, err := New(&recordingTransport{err: transportErr}, NewMemoryDeduplicator(), fixedClock{at: time.Date(2026, 8, 10, 4, 1, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}
	return service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("failure"), ReportGateVerified: true})
}

type recordingTransport struct {
	mu      sync.Mutex
	err     error
	receipt ProviderReceipt
	calls   int
}

func (t *recordingTransport) Send(context.Context, Alert) (ProviderReceipt, error) {
	t.mu.Lock()
	defer t.mu.Unlock()
	t.calls++
	return t.receipt, t.err
}

func (t *recordingTransport) Calls() int {
	t.mu.Lock()
	defer t.mu.Unlock()
	return t.calls
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }
