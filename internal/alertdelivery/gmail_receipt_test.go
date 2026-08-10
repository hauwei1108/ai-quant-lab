package alertdelivery

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestGmailAcceptedReceiptMatchesSchema2AndIsImmutableRedacted(t *testing.T) {
	at := time.Date(2026, 8, 10, 10, 41, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	receipt, err := NewGmailAcceptedReceipt("major-anomaly", ProviderReceipt{MessageID: "opaque-message", ThreadID: "opaque-thread"}, OutboxReference{Path: `C:\repo\workspace\notifications\outbox\major-anomaly.json`, SHA256: strings.Repeat("a", 64)}, at, at)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(t.TempDir(), "major-anomaly.json")
	if err = WriteImmutableReceipt(path, receipt); err != nil {
		t.Fatal(err)
	}
	if err = WriteImmutableReceipt(path, receipt); !os.IsExist(err) {
		t.Fatalf("immutable replay error=%v", err)
	}
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var wire map[string]any
	if err = json.Unmarshal(data, &wire); err != nil {
		t.Fatal(err)
	}
	if wire["receipt_schema_version"] != float64(2) || wire["provider"] != GmailAPIProvider || wire["delivery_status"] != "gmail_api_accepted" {
		t.Fatalf("receipt=%s", data)
	}
	for _, plaintext := range []string{"opaque-message", "opaque-thread", "@"} {
		if strings.Contains(string(data), plaintext) {
			t.Fatalf("receipt exposes %q: %s", plaintext, data)
		}
	}
}
