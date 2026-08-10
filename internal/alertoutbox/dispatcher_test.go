package alertoutbox

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

func TestDispatcherAcceptsOnlyNativeReportOutboxAndWritesSchema2Receipt(t *testing.T) {
	root := t.TempDir()
	outboxPath := filepath.Join(root, "outbox", "alert-1.json")
	receiptPath := filepath.Join(root, "receipts", "alert-1.json")
	writeOutbox(t, outboxPath, validOutbox())
	outboxHash := fileHash(t, outboxPath)
	deliverer := &fakeDeliverer{receipt: alertdelivery.Receipt{AlertID: "alert-1", Status: alertdelivery.StatusDelivered, ProviderAcceptedAt: time.Date(2026, 8, 10, 2, 0, 0, 0, time.UTC), ProviderMessageIDSHA256: strings.Repeat("a", 64), ProviderThreadIDSHA256: strings.Repeat("b", 64)}}
	dispatcher, err := NewDispatcher(deliverer, fixedClock{at: time.Date(2026, 8, 10, 10, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))}, filepath.Dir(outboxPath), filepath.Dir(receiptPath))
	if err != nil {
		t.Fatal(err)
	}
	if _, err = dispatcher.Dispatch(context.Background(), DispatchRequest{OutboxPath: outboxPath, OutboxSHA256: outboxHash, ReceiptPath: receiptPath}); err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(receiptPath)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(data), `"receipt_schema_version": 2`) || strings.Contains(string(data), "@") {
		t.Fatalf("receipt=%s", data)
	}
}

func TestDispatcherRejectsLegacyConnectorAndAddressBearingOutboxes(t *testing.T) {
	for _, mutate := range []func(map[string]any){
		func(value map[string]any) { value["delivery_status"] = "pending_connector_delivery" },
		func(value map[string]any) { value["summary"] = "send to person@example.test" },
	} {
		root := t.TempDir()
		outboxRoot := filepath.Join(root, "outbox")
		receiptRoot := filepath.Join(root, "receipts")
		path := filepath.Join(outboxRoot, "alert-1.json")
		value := validOutbox()
		mutate(value)
		writeOutbox(t, path, value)
		deliverer := &fakeDeliverer{}
		dispatcher, err := NewDispatcher(deliverer, fixedClock{at: time.Now()}, outboxRoot, receiptRoot)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = dispatcher.Dispatch(context.Background(), DispatchRequest{OutboxPath: path, OutboxSHA256: fileHash(t, path), ReceiptPath: filepath.Join(receiptRoot, "alert-1.json")}); err == nil || deliverer.calls != 0 {
			t.Fatalf("error=%v calls=%d", err, deliverer.calls)
		}
	}
}

func TestDispatcherRejectsOutboxHashDriftBeforeDelivery(t *testing.T) {
	root := t.TempDir()
	outboxRoot := filepath.Join(root, "outbox")
	receiptRoot := filepath.Join(root, "receipts")
	path := filepath.Join(outboxRoot, "alert-1.json")
	writeOutbox(t, path, validOutbox())
	deliverer := &fakeDeliverer{}
	dispatcher, err := NewDispatcher(deliverer, fixedClock{at: time.Now()}, outboxRoot, receiptRoot)
	if err != nil {
		t.Fatal(err)
	}
	_, err = dispatcher.Dispatch(context.Background(), DispatchRequest{OutboxPath: path, OutboxSHA256: strings.Repeat("f", 64), ReceiptPath: filepath.Join(receiptRoot, "alert-1.json")})
	if err == nil || deliverer.calls != 0 {
		t.Fatalf("error=%v calls=%d", err, deliverer.calls)
	}
}

func fileHash(t *testing.T, path string) string {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func validOutbox() map[string]any {
	return map[string]any{"schema_version": "1", "alert_id": "alert-1", "category": "service_failure", "severity": "critical", "summary": "deidentified failure", "details": []string{"runtime unavailable"}, "recommended_action": "stop new risk", "channel": "email", "recipient_alias": "fund_manager", "contains_recipient_address": false, "delivery_status": "pending_gmail_api_delivery", "delivery_adapter": "gmail_api_oauth", "requires_connector": false, "external_delivery_attempted": false}
}

func writeOutbox(t *testing.T, path string, value map[string]any) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	data, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(path, data, 0o600); err != nil {
		t.Fatal(err)
	}
}

type fakeDeliverer struct {
	receipt alertdelivery.Receipt
	err     error
	calls   int
}

func (d *fakeDeliverer) Deliver(context.Context, alertdelivery.Alert) (alertdelivery.Receipt, error) {
	d.calls++
	return d.receipt, d.err
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }
