package alertdelivery

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const GmailAPIProvider = "gmail_api_oauth"

type OutboxReference struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

// GmailAcceptedReceipt is the provider-neutral Report schema 2 contract used
// by Repository audit. It contains hashes only, never provider IDs or addresses.
type GmailAcceptedReceipt struct {
	SchemaVersion           int             `json:"receipt_schema_version"`
	AlertID                 string          `json:"alert_id"`
	RecordedAt              string          `json:"recorded_at"`
	ProviderAcceptedAt      string          `json:"provider_accepted_at"`
	Provider                string          `json:"provider"`
	RecipientAlias          string          `json:"recipient_alias"`
	ContainsRecipient       bool            `json:"contains_recipient_address"`
	DeliveryStatus          string          `json:"delivery_status"`
	ProviderMessageIDSHA256 string          `json:"provider_message_id_sha256"`
	ProviderThreadIDSHA256  string          `json:"provider_thread_id_sha256,omitempty"`
	Outbox                  OutboxReference `json:"outbox"`
}

func NewGmailAcceptedReceipt(alertID string, provider ProviderReceipt, outbox OutboxReference, acceptedAt, recordedAt time.Time) (GmailAcceptedReceipt, error) {
	if alertID == "" || provider.MessageID == "" || outbox.Path == "" || len(outbox.SHA256) != sha256.Size*2 || acceptedAt.IsZero() || recordedAt.IsZero() {
		return GmailAcceptedReceipt{}, errors.New("Gmail accepted receipt input is incomplete")
	}
	receipt := GmailAcceptedReceipt{
		SchemaVersion:           2,
		AlertID:                 alertID,
		RecordedAt:              recordedAt.Format(time.RFC3339Nano),
		ProviderAcceptedAt:      acceptedAt.Format(time.RFC3339Nano),
		Provider:                GmailAPIProvider,
		RecipientAlias:          "fund_manager",
		ContainsRecipient:       false,
		DeliveryStatus:          "gmail_api_accepted",
		ProviderMessageIDSHA256: hash(provider.MessageID),
		Outbox:                  outbox,
	}
	if provider.ThreadID != "" {
		receipt.ProviderThreadIDSHA256 = hash(provider.ThreadID)
	}
	return receipt, nil
}

func NewGmailAcceptedReceiptFromDelivery(delivery Receipt, outbox OutboxReference, recordedAt time.Time) (GmailAcceptedReceipt, error) {
	if delivery.Status != StatusDelivered || delivery.AlertID == "" || delivery.ProviderMessageIDSHA256 == "" || delivery.ProviderAcceptedAt.IsZero() || outbox.Path == "" || len(outbox.SHA256) != sha256.Size*2 || recordedAt.IsZero() {
		return GmailAcceptedReceipt{}, errors.New("delivered Gmail receipt input is incomplete")
	}
	return GmailAcceptedReceipt{
		SchemaVersion:           2,
		AlertID:                 delivery.AlertID,
		RecordedAt:              recordedAt.Format(time.RFC3339Nano),
		ProviderAcceptedAt:      delivery.ProviderAcceptedAt.Format(time.RFC3339Nano),
		Provider:                GmailAPIProvider,
		RecipientAlias:          "fund_manager",
		ContainsRecipient:       false,
		DeliveryStatus:          "gmail_api_accepted",
		ProviderMessageIDSHA256: delivery.ProviderMessageIDSHA256,
		ProviderThreadIDSHA256:  delivery.ProviderThreadIDSHA256,
		Outbox:                  outbox,
	}, nil
}

// WriteImmutableReceipt refuses replacement, matching Report's immutable
// artifact rule. The caller controls only an already-governed receipt path.
func WriteImmutableReceipt(path string, receipt GmailAcceptedReceipt) error {
	if path == "" || receipt.SchemaVersion != 2 || receipt.Provider != GmailAPIProvider || receipt.ContainsRecipient || strings.Contains(receipt.String(), "@") {
		return errors.New("Gmail accepted receipt is invalid")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return err
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	encoder := json.NewEncoder(file)
	encoder.SetIndent("", "  ")
	if err = encoder.Encode(receipt); err != nil {
		_ = file.Close()
		_ = os.Remove(path)
		return err
	}
	if err = file.Sync(); err != nil {
		_ = file.Close()
		return err
	}
	return file.Close()
}

func (r GmailAcceptedReceipt) String() string {
	encoded, err := json.Marshal(r)
	if err != nil {
		return "{}"
	}
	return string(encoded)
}
