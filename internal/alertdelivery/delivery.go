// Package alertdelivery 提供不保存收件地址或秘密的獨立告警投遞與可稽核 receipt seam。
package alertdelivery

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"

	_ "modernc.org/sqlite"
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
	ID                 string
	Payload            []byte
	ReportGateVerified bool
}

// ProviderReceipt only crosses the delivery seam. Its plaintext identifiers
// are converted to hashes before the immutable public Receipt is returned.
type ProviderReceipt struct {
	MessageID string
	ThreadID  string
}
type Receipt struct {
	SchemaVersion           int       `json:"alert_delivery_receipt_schema_version"`
	AlertID                 string    `json:"alert_id"`
	DeduplicationKeySHA256  string    `json:"deduplication_key_sha256"`
	Status                  Status    `json:"status"`
	OccurredAt              time.Time `json:"occurred_at"`
	ProviderAcceptedAt      time.Time `json:"provider_accepted_at,omitempty"`
	ProviderMessageIDSHA256 string    `json:"provider_message_id_sha256,omitempty"`
	ProviderThreadIDSHA256  string    `json:"provider_thread_id_sha256,omitempty"`
}
type Transport interface {
	Send(context.Context, Alert) (ProviderReceipt, error)
}
type Deduplicator interface {
	// Claim atomically reserves a delivery key before the provider call. A false
	// result means that this or an earlier process already attempted delivery.
	Claim(string) (bool, error)
	// Release is used only when the provider proves that no message was accepted.
	Release(string) error
	Close() error
}

func (s *Service) Close() error {
	if s == nil || s.deduplicator == nil {
		return nil
	}
	return s.deduplicator.Close()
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
	if s == nil || s.transport == nil || s.deduplicator == nil || s.clock == nil || alert.ID == "" || len(alert.Payload) == 0 || !alert.ReportGateVerified {
		return Receipt{}, errors.New("alert delivery input is incomplete")
	}
	key := receiptKey(alert)
	receipt := Receipt{SchemaVersion: 1, AlertID: alert.ID, DeduplicationKeySHA256: key, OccurredAt: s.clock.Now().UTC()}
	claimed, err := s.deduplicator.Claim(key)
	if err != nil {
		return receipt, fmt.Errorf("alert deduplication: %w", err)
	}
	if !claimed {
		receipt.Status = StatusDeduplicated
		return receipt, nil
	}
	provider, err := s.transport.Send(ctx, alert)
	if err != nil {
		if errors.Is(err, ErrDeliveryOutcomeUnknown) {
			receipt.Status = StatusUnknown
		} else {
			receipt.Status = StatusFailed
			if releaseErr := s.deduplicator.Release(key); releaseErr != nil {
				return receipt, fmt.Errorf("alert delivery: %w; alert deduplication release: %w", err, releaseErr)
			}
		}
		return receipt, fmt.Errorf("alert delivery: %w", err)
	}
	if provider.MessageID == "" || provider.ThreadID == "" {
		receipt.Status = StatusUnknown
		return receipt, fmt.Errorf("alert delivery: %w", ErrDeliveryOutcomeUnknown)
	}
	receipt.ProviderMessageIDSHA256 = hash(provider.MessageID)
	receipt.ProviderThreadIDSHA256 = hash(provider.ThreadID)
	receipt.ProviderAcceptedAt = s.clock.Now().UTC()
	receipt.Status = StatusDelivered
	return receipt, nil
}
func (r Receipt) String() string {
	encoded, err := json.Marshal(r)
	if err != nil {
		return "{}"
	}
	return string(encoded)
}
func hash(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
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
func (d *memoryDeduplicator) Claim(key string) (bool, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if _, exists := d.values[key]; exists {
		return false, nil
	}
	d.values[key] = struct{}{}
	return true, nil
}
func (d *memoryDeduplicator) Release(key string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	delete(d.values, key)
	return nil
}
func (*memoryDeduplicator) Close() error { return nil }

// NewPersistentDeduplicator uses a transactional SQLite unique key. It stores
// hashes only and remains fail-closed across process crashes and concurrent
// Service instances.
func NewPersistentDeduplicator(path string) (Deduplicator, error) {
	if path == "" {
		return nil, errors.New("persistent deduplication path is required")
	}
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		return nil, err
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	for _, statement := range []string{
		"PRAGMA journal_mode=WAL",
		"PRAGMA synchronous=FULL",
		"PRAGMA busy_timeout=5000",
		"CREATE TABLE IF NOT EXISTS alert_delivery_claims (deduplication_key_sha256 TEXT PRIMARY KEY NOT NULL, claimed_at TEXT NOT NULL)",
	} {
		if _, err = db.Exec(statement); err != nil {
			_ = db.Close()
			return nil, err
		}
	}
	return &persistentDeduplicator{db: db}, nil
}

type persistentDeduplicator struct {
	db *sql.DB
}

func (d *persistentDeduplicator) Claim(key string) (bool, error) {
	if d == nil || d.db == nil || len(key) != sha256.Size*2 {
		return false, errors.New("persistent deduplication key is invalid")
	}
	result, err := d.db.Exec("INSERT OR IGNORE INTO alert_delivery_claims(deduplication_key_sha256, claimed_at) VALUES(?, ?)", key, time.Now().UTC().Format(time.RFC3339Nano))
	if err != nil {
		return false, err
	}
	rows, err := result.RowsAffected()
	return rows == 1, err
}
func (d *persistentDeduplicator) Release(key string) error {
	if d == nil || d.db == nil || len(key) != sha256.Size*2 {
		return errors.New("persistent deduplication key is invalid")
	}
	_, err := d.db.Exec("DELETE FROM alert_delivery_claims WHERE deduplication_key_sha256 = ?", key)
	return err
}
func (d *persistentDeduplicator) Close() error {
	if d == nil || d.db == nil {
		return nil
	}
	return d.db.Close()
}
