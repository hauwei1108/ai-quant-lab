// Package alertoutbox validates and dispatches only Report-generated native
// Gmail outbox artifacts. It never accepts arbitrary email content.
package alertoutbox

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

type Deliverer interface {
	Deliver(context.Context, alertdelivery.Alert) (alertdelivery.Receipt, error)
}

type Clock interface{ Now() time.Time }

type Dispatcher struct {
	delivery    Deliverer
	clock       Clock
	outboxRoot  string
	receiptRoot string
}

func NewDispatcher(delivery Deliverer, clock Clock, outboxRoot, receiptRoot string) (*Dispatcher, error) {
	if delivery == nil || clock == nil || outboxRoot == "" || receiptRoot == "" {
		return nil, errors.New("alert outbox dependencies are required")
	}
	return &Dispatcher{delivery: delivery, clock: clock, outboxRoot: filepath.Clean(outboxRoot), receiptRoot: filepath.Clean(receiptRoot)}, nil
}

type outbox struct {
	SchemaVersion            string   `json:"schema_version"`
	AlertID                  string   `json:"alert_id"`
	Category                 string   `json:"category"`
	Severity                 string   `json:"severity"`
	Summary                  string   `json:"summary"`
	Details                  []string `json:"details"`
	RecommendedAction        string   `json:"recommended_action"`
	Channel                  string   `json:"channel"`
	RecipientAlias           string   `json:"recipient_alias"`
	ContainsRecipientAddress bool     `json:"contains_recipient_address"`
	DeliveryStatus           string   `json:"delivery_status"`
	DeliveryAdapter          string   `json:"delivery_adapter"`
	RequiresConnector        bool     `json:"requires_connector"`
	ExternalDeliveryAttempt  bool     `json:"external_delivery_attempted"`
}

type DispatchRequest struct {
	OutboxPath   string
	OutboxSHA256 string
	ReceiptPath  string
}

func (d *Dispatcher) Dispatch(ctx context.Context, request DispatchRequest) (alertdelivery.Receipt, error) {
	if d == nil || d.delivery == nil || d.clock == nil || request.OutboxPath == "" || len(request.OutboxSHA256) != sha256.Size*2 || request.ReceiptPath == "" {
		return alertdelivery.Receipt{}, errors.New("alert outbox dispatch input is incomplete")
	}
	cleanOutbox := filepath.Clean(request.OutboxPath)
	cleanReceipt := filepath.Clean(request.ReceiptPath)
	if filepath.Dir(cleanOutbox) != d.outboxRoot || filepath.Dir(cleanReceipt) != d.receiptRoot || filepath.Base(cleanReceipt) != strings.TrimSuffix(filepath.Base(cleanOutbox), filepath.Ext(cleanOutbox))+".json" {
		return alertdelivery.Receipt{}, errors.New("alert outbox or receipt path is outside the governed roots")
	}
	data, err := os.ReadFile(cleanOutbox)
	if err != nil {
		return alertdelivery.Receipt{}, err
	}
	sum := sha256.Sum256(data)
	actualSHA256 := hex.EncodeToString(sum[:])
	if actualSHA256 != request.OutboxSHA256 {
		return alertdelivery.Receipt{}, errors.New("alert outbox hash binding drift")
	}
	var item outbox
	decoder := json.NewDecoder(strings.NewReader(string(data)))
	if err = decoder.Decode(&item); err != nil {
		return alertdelivery.Receipt{}, fmt.Errorf("invalid alert outbox: %w", err)
	}
	if err = validate(item, data); err != nil {
		return alertdelivery.Receipt{}, err
	}
	payload := render(item)
	delivery, err := d.delivery.Deliver(ctx, alertdelivery.Alert{ID: item.AlertID, Payload: payload, ReportGateVerified: true})
	if err != nil || delivery.Status != alertdelivery.StatusDelivered {
		return delivery, err
	}
	formal, err := alertdelivery.NewGmailAcceptedReceiptFromDelivery(delivery, alertdelivery.OutboxReference{Path: cleanOutbox, SHA256: actualSHA256}, d.clock.Now())
	if err != nil {
		return delivery, err
	}
	if err = alertdelivery.WriteImmutableReceipt(cleanReceipt, formal); err != nil {
		return delivery, err
	}
	return delivery, nil
}

func (d *Dispatcher) Close() error {
	if d == nil {
		return nil
	}
	if closer, ok := d.delivery.(interface{ Close() error }); ok {
		return closer.Close()
	}
	return nil
}

func validate(item outbox, raw []byte) error {
	if item.SchemaVersion != "1" || item.AlertID == "" || item.Category == "" || item.Severity == "" || item.Summary == "" || item.Channel != "email" || item.RecipientAlias != "fund_manager" || item.ContainsRecipientAddress || item.DeliveryStatus != "pending_gmail_api_delivery" || item.DeliveryAdapter != alertdelivery.GmailAPIProvider || item.RequiresConnector || item.ExternalDeliveryAttempt || strings.Contains(string(raw), "@") {
		return errors.New("alert outbox is not dispatchable by native Gmail API")
	}
	return nil
}

func render(item outbox) []byte {
	var message strings.Builder
	fmt.Fprintf(&message, "[%s] %s\n\n%s", item.Severity, item.Category, item.Summary)
	for _, detail := range item.Details {
		fmt.Fprintf(&message, "\n- %s", detail)
	}
	if item.RecommendedAction != "" {
		fmt.Fprintf(&message, "\n\n建議處置：%s", item.RecommendedAction)
	}
	return []byte(message.String())
}
