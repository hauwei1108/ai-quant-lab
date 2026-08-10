// Package alertdelivery 提供不保存收件地址或秘密的獨立告警投遞與可稽核 receipt seam。
package alertdelivery

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"sync"
	"time"
)

var ErrDeliveryOutcomeUnknown = errors.New("alert delivery outcome is unknown")

type Status string

const (
	StatusDelivered    Status = "delivered"
	StatusFailed       Status = "failed"
	StatusUnknown      Status = "unknown"
	StatusDeduplicated Status = "deduplicated"
)

type Alert struct {
	ID      string
	Payload []byte
}
type Receipt struct {
	SchemaVersion          int       `json:"alert_delivery_receipt_schema_version"`
	AlertID                string    `json:"alert_id"`
	DeduplicationKeySHA256 string    `json:"deduplication_key_sha256"`
	Status                 Status    `json:"status"`
	OccurredAt             time.Time `json:"occurred_at"`
}
type Transport interface {
	Send(context.Context, Alert) error
}
type Deduplicator interface {
	Seen(string) bool
	Record(string)
}
type Clock interface{ Now() time.Time }
type Service struct {
	transport    Transport
	deduplicator Deduplicator
	clock        Clock
}

func New(transport Transport, deduplicator Deduplicator, clock Clock) (*Service, error) {
	if transport == nil || deduplicator == nil || clock == nil {
		return nil, errors.New("alert delivery dependencies are required")
	}
	return &Service{transport: transport, deduplicator: deduplicator, clock: clock}, nil
}
func (s *Service) Deliver(ctx context.Context, alert Alert) (Receipt, error) {
	if s == nil || s.transport == nil || s.deduplicator == nil || s.clock == nil || alert.ID == "" {
		return Receipt{}, errors.New("alert delivery input is incomplete")
	}
	key := receiptKey(alert)
	receipt := Receipt{SchemaVersion: 1, AlertID: alert.ID, DeduplicationKeySHA256: key, OccurredAt: s.clock.Now().UTC()}
	if s.deduplicator.Seen(key) {
		receipt.Status = StatusDeduplicated
		return receipt, nil
	}
	if err := s.transport.Send(ctx, alert); err != nil {
		if errors.Is(err, ErrDeliveryOutcomeUnknown) {
			receipt.Status = StatusUnknown
		} else {
			receipt.Status = StatusFailed
		}
		return receipt, fmt.Errorf("alert delivery: %w", err)
	}
	s.deduplicator.Record(key)
	receipt.Status = StatusDelivered
	return receipt, nil
}
func receiptKey(alert Alert) string {
	sum := sha256.Sum256(append(append([]byte(nil), []byte(alert.ID)...), alert.Payload...))
	return hex.EncodeToString(sum[:])
}

type memoryDeduplicator struct {
	mu     sync.Mutex
	values map[string]struct{}
}

func NewMemoryDeduplicator() Deduplicator { return &memoryDeduplicator{values: map[string]struct{}{}} }
func (d *memoryDeduplicator) Seen(key string) bool {
	d.mu.Lock()
	defer d.mu.Unlock()
	_, ok := d.values[key]
	return ok
}
func (d *memoryDeduplicator) Record(key string) {
	d.mu.Lock()
	defer d.mu.Unlock()
	d.values[key] = struct{}{}
}
