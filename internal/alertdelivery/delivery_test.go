package alertdelivery

import (
	"context"
	"errors"
	"testing"
	"time"
)

func TestDeliveryRecordsSuccessFailureUnknownAndDeduplicatesWithoutRecipientData(t *testing.T) {
	clock := fixedClock{at: time.Date(2026, 8, 10, 4, 0, 0, 0, time.UTC)}
	service, err := New(&recordingTransport{}, NewMemoryDeduplicator(), clock)
	if err != nil {
		t.Fatal(err)
	}
	success, err := service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("service smoke failed")})
	if err != nil || success.Status != StatusDelivered {
		t.Fatalf("receipt=%#v err=%v", success, err)
	}
	repeat, err := service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("service smoke failed")})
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

func mustDelivery(t *testing.T, transportErr error) (Receipt, error) {
	t.Helper()
	service, err := New(&recordingTransport{err: transportErr}, NewMemoryDeduplicator(), fixedClock{at: time.Date(2026, 8, 10, 4, 1, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}
	return service.Deliver(context.Background(), Alert{ID: "service-smoke-failed", Payload: []byte("failure")})
}

type recordingTransport struct{ err error }

func (t *recordingTransport) Send(context.Context, Alert) error { return t.err }

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }
