// Package alertstore owns the append-only SQLite record for deidentified
// operational alerts and their delivery outcomes.
package alertstore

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
	"strings"
	"sync"
	"time"

	_ "modernc.org/sqlite"
)

var (
	ErrConflict        = errors.New("alert store conflict")
	ErrNotDispatchable = errors.New("alert is not dispatchable")
)

type Status string

const (
	StatusPending               Status = "pending"
	StatusAwaitingAuthorization Status = "awaiting_delivery_authorization"
	StatusAttempting            Status = "attempting"
	StatusDelivered             Status = "delivered"
	StatusFailed                Status = "failed"
	StatusUnknown               Status = "unknown"
)

type QueueInput struct {
	AlertID, TaskID, Severity, Category, Summary string
	Details                                      []string
	RecommendedAction, DeduplicationKey          string
	DeliveryAuthorized                           bool
	OccurredAt, CreatedAt                        time.Time
}

type Record struct {
	AlertID, TaskID, DeduplicationKeySHA256 string
	Status                                  Status
	OccurredAt, CreatedAt                   string
}

type DeliveryClaim struct {
	AlertID, DeduplicationKeySHA256 string
	Attempt                         int
	Payload                         []byte
}

type DeliveryOutcome struct {
	AlertID                                         string
	Attempt                                         int
	Status                                          Status
	ProviderMessageIDSHA256, ProviderThreadIDSHA256 string
	FailureClass                                    string
	OccurredAt, ProviderAcceptedAt                  time.Time
}

// DeliverySummary is the safe, read-only view used by report alert-receipt.
// Provider identifiers are already hashed in SQLite and are never exposed in
// plaintext by this API.
type DeliverySummary struct {
	AlertID                 string
	Attempt                 int
	Status                  Status
	ProviderMessageIDSHA256 string
	ProviderThreadIDSHA256  string
	FailureClass            string
	ProviderAcceptedAt      string
}

type Store struct {
	db        *sql.DB
	closeOnce sync.Once
	closeErr  error
}

func Open(ctx context.Context, path string) (*Store, error) {
	if ctx == nil || strings.TrimSpace(path) == "" || !filepath.IsAbs(path) {
		return nil, errors.New("alert database path is required")
	}
	if _, err := os.Stat(path); err != nil {
		return nil, errors.New("alert database is unavailable")
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	for _, statement := range []string{"PRAGMA foreign_keys = ON", "PRAGMA busy_timeout = 5000"} {
		if _, err = db.ExecContext(ctx, statement); err != nil {
			_ = db.Close()
			return nil, err
		}
	}
	var version int
	if err = db.QueryRowContext(ctx, "SELECT version FROM schema_migrations WHERE version=3").Scan(&version); err != nil || version != 3 {
		_ = db.Close()
		return nil, errors.New("alert database migration is unavailable")
	}
	return &Store{db: db}, nil
}

func (s *Store) Close() error {
	if s == nil || s.db == nil {
		return nil
	}
	s.closeOnce.Do(func() { s.closeErr = s.db.Close() })
	return s.closeErr
}

func (s *Store) Queue(ctx context.Context, input QueueInput) (Record, bool, error) {
	payload, record, err := normalizeQueueInput(input)
	if err != nil {
		return Record{}, false, err
	}
	result, err := s.db.ExecContext(ctx, `INSERT OR IGNORE INTO alerts(alert_id,severity,code,status,payload_json,created_at,task_id,deduplication_key_sha256,occurred_at,delivery_authorized) VALUES(?,?,?,'open',?,?,?,?,?,?)`, record.AlertID, input.Severity, input.Category, string(payload), record.CreatedAt, record.TaskID, record.DeduplicationKeySHA256, record.OccurredAt, boolInt(input.DeliveryAuthorized))
	if err != nil {
		return Record{}, false, err
	}
	rows, err := result.RowsAffected()
	if err != nil {
		return Record{}, false, err
	}
	if rows == 1 {
		return record, false, nil
	}
	var existingPayload string
	existing, err := s.load(ctx, input.AlertID, &existingPayload)
	if err != nil || existing != record || existingPayload != string(payload) {
		return Record{}, false, ErrConflict
	}
	return existing, true, nil
}

func (s *Store) Get(ctx context.Context, alertID string) (Record, error) {
	return s.load(ctx, alertID, nil)
}

func (s *Store) GetDelivery(ctx context.Context, alertID string) (DeliverySummary, error) {
	if s == nil || s.db == nil || strings.TrimSpace(alertID) == "" {
		return DeliverySummary{}, errors.New("alert id is required")
	}
	var summary DeliverySummary
	var status, message, thread, failure, accepted string
	err := s.db.QueryRowContext(ctx, `SELECT attempt,status,COALESCE(provider_message_id_sha256,''),COALESCE(provider_thread_id_sha256,''),COALESCE(failure_class,''),COALESCE(provider_accepted_at,'') FROM alert_delivery_events WHERE alert_id=? ORDER BY delivery_event_sequence DESC LIMIT 1`, alertID).Scan(&summary.Attempt, &status, &message, &thread, &failure, &accepted)
	if errors.Is(err, sql.ErrNoRows) {
		record, getErr := s.Get(ctx, alertID)
		if getErr != nil {
			return DeliverySummary{}, getErr
		}
		return DeliverySummary{AlertID: alertID, Status: record.Status}, nil
	}
	if err != nil {
		return DeliverySummary{}, err
	}
	summary.AlertID = alertID
	summary.Status = Status(status)
	summary.ProviderMessageIDSHA256 = message
	summary.ProviderThreadIDSHA256 = thread
	summary.FailureClass = failure
	summary.ProviderAcceptedAt = accepted
	return summary, nil
}

func (s *Store) ClaimDelivery(ctx context.Context, alertID string, at time.Time) (DeliveryClaim, error) {
	if s == nil || s.db == nil || strings.TrimSpace(alertID) == "" || at.IsZero() {
		return DeliveryClaim{}, errors.New("alert delivery claim is incomplete")
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return DeliveryClaim{}, err
	}
	defer tx.Rollback()
	var payload, dedup string
	var deliveryAuthorized int
	if err = tx.QueryRowContext(ctx, "SELECT payload_json,deduplication_key_sha256,delivery_authorized FROM alerts WHERE alert_id=?", alertID).Scan(&payload, &dedup, &deliveryAuthorized); err != nil {
		return DeliveryClaim{}, err
	}
	if deliveryAuthorized != 1 {
		return DeliveryClaim{}, ErrNotDispatchable
	}
	var latest string
	var latestAttempt int
	err = tx.QueryRowContext(ctx, "SELECT status,attempt FROM alert_delivery_events WHERE alert_id=? ORDER BY delivery_event_sequence DESC LIMIT 1", alertID).Scan(&latest, &latestAttempt)
	if err != nil && !errors.Is(err, sql.ErrNoRows) {
		return DeliveryClaim{}, err
	}
	if err == nil && Status(latest) != StatusFailed {
		return DeliveryClaim{}, ErrNotDispatchable
	}
	attempt := 1
	if err == nil {
		attempt = latestAttempt + 1
	}
	occurred := at.Format(time.RFC3339Nano)
	eventID := eventID(alertID, attempt, StatusAttempting, occurred)
	if _, err = tx.ExecContext(ctx, `INSERT INTO alert_delivery_events(delivery_event_id,alert_id,attempt,provider,status,deduplication_key_sha256,occurred_at) VALUES(?,?,?,'gmail_api_oauth','attempting',?,?)`, eventID, alertID, attempt, dedup, occurred); err != nil {
		return DeliveryClaim{}, err
	}
	if err = tx.Commit(); err != nil {
		return DeliveryClaim{}, err
	}
	rendered, err := renderPayload(payload)
	if err != nil {
		return DeliveryClaim{}, err
	}
	return DeliveryClaim{AlertID: alertID, DeduplicationKeySHA256: dedup, Attempt: attempt, Payload: rendered}, nil
}

func (s *Store) RecordDelivery(ctx context.Context, outcome DeliveryOutcome) (Record, bool, error) {
	if err := validateOutcome(outcome); err != nil {
		return Record{}, false, err
	}
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return Record{}, false, err
	}
	defer tx.Rollback()
	var dedup string
	if err = tx.QueryRowContext(ctx, "SELECT deduplication_key_sha256 FROM alert_delivery_events WHERE alert_id=? AND attempt=? AND status='attempting'", outcome.AlertID, outcome.Attempt).Scan(&dedup); err != nil {
		return Record{}, false, ErrConflict
	}
	var existingStatus, existingMessage, existingThread, existingFailure, existingOccurred, existingAccepted string
	err = tx.QueryRowContext(ctx, `SELECT status,COALESCE(provider_message_id_sha256,''),COALESCE(provider_thread_id_sha256,''),COALESCE(failure_class,''),occurred_at,COALESCE(provider_accepted_at,'') FROM alert_delivery_events WHERE alert_id=? AND attempt=? AND status<>'attempting'`, outcome.AlertID, outcome.Attempt).Scan(&existingStatus, &existingMessage, &existingThread, &existingFailure, &existingOccurred, &existingAccepted)
	occurred := outcome.OccurredAt.Format(time.RFC3339Nano)
	accepted := ""
	if !outcome.ProviderAcceptedAt.IsZero() {
		accepted = outcome.ProviderAcceptedAt.Format(time.RFC3339Nano)
	}
	if err == nil {
		if existingStatus != string(outcome.Status) || existingMessage != outcome.ProviderMessageIDSHA256 || existingThread != outcome.ProviderThreadIDSHA256 || existingFailure != outcome.FailureClass || existingOccurred != occurred || existingAccepted != accepted {
			return Record{}, false, ErrConflict
		}
		if err = tx.Commit(); err != nil {
			return Record{}, false, err
		}
		record, loadErr := s.Get(ctx, outcome.AlertID)
		return record, true, loadErr
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return Record{}, false, err
	}
	eventID := eventID(outcome.AlertID, outcome.Attempt, outcome.Status, occurred)
	if _, err = tx.ExecContext(ctx, `INSERT INTO alert_delivery_events(delivery_event_id,alert_id,attempt,provider,status,deduplication_key_sha256,provider_message_id_sha256,provider_thread_id_sha256,failure_class,occurred_at,provider_accepted_at) VALUES(?,?,?,'gmail_api_oauth',?,?,?,?,?,?,?)`, eventID, outcome.AlertID, outcome.Attempt, string(outcome.Status), dedup, nullable(outcome.ProviderMessageIDSHA256), nullable(outcome.ProviderThreadIDSHA256), nullable(outcome.FailureClass), occurred, nullable(accepted)); err != nil {
		return Record{}, false, err
	}
	if err = tx.Commit(); err != nil {
		return Record{}, false, err
	}
	record, err := s.Get(ctx, outcome.AlertID)
	return record, false, err
}

func (s *Store) load(ctx context.Context, alertID string, payload *string) (Record, error) {
	if s == nil || s.db == nil || strings.TrimSpace(alertID) == "" {
		return Record{}, errors.New("alert id is required")
	}
	var record Record
	var storedPayload string
	var deliveryAuthorized int
	err := s.db.QueryRowContext(ctx, `SELECT alert_id,task_id,deduplication_key_sha256,occurred_at,created_at,payload_json,delivery_authorized FROM alerts WHERE alert_id=?`, alertID).Scan(&record.AlertID, &record.TaskID, &record.DeduplicationKeySHA256, &record.OccurredAt, &record.CreatedAt, &storedPayload, &deliveryAuthorized)
	if err != nil {
		return Record{}, err
	}
	record.Status = StatusAwaitingAuthorization
	if deliveryAuthorized == 1 {
		record.Status = StatusPending
	}
	var latest string
	err = s.db.QueryRowContext(ctx, "SELECT status FROM alert_delivery_events WHERE alert_id=? ORDER BY delivery_event_sequence DESC LIMIT 1", alertID).Scan(&latest)
	if err == nil {
		record.Status = Status(latest)
	} else if !errors.Is(err, sql.ErrNoRows) {
		return Record{}, err
	}
	if payload != nil {
		*payload = storedPayload
	}
	return record, nil
}

func normalizeQueueInput(input QueueInput) ([]byte, Record, error) {
	if strings.TrimSpace(input.AlertID) == "" || strings.TrimSpace(input.TaskID) == "" || strings.TrimSpace(input.Category) == "" || strings.TrimSpace(input.Summary) == "" || strings.TrimSpace(input.RecommendedAction) == "" || strings.TrimSpace(input.DeduplicationKey) == "" || input.OccurredAt.IsZero() || input.CreatedAt.IsZero() {
		return nil, Record{}, errors.New("alert queue input is incomplete")
	}
	if input.Severity != "warning" && input.Severity != "critical" && input.Severity != "major_anomaly" {
		return nil, Record{}, errors.New("alert severity is invalid")
	}
	payload, err := json.Marshal(struct {
		Summary           string   `json:"summary"`
		Details           []string `json:"details"`
		RecommendedAction string   `json:"recommended_action"`
	}{input.Summary, append([]string(nil), input.Details...), input.RecommendedAction})
	if err != nil || strings.Contains(string(payload), "@") {
		return nil, Record{}, errors.New("alert payload is not deidentified")
	}
	dedup := sha256.Sum256([]byte(input.DeduplicationKey))
	record := Record{
		AlertID: input.AlertID, TaskID: input.TaskID,
		DeduplicationKeySHA256: hex.EncodeToString(dedup[:]), Status: StatusPending,
		OccurredAt: input.OccurredAt.Format(time.RFC3339Nano), CreatedAt: input.CreatedAt.Format(time.RFC3339Nano),
	}
	if !input.DeliveryAuthorized {
		record.Status = StatusAwaitingAuthorization
	}
	return payload, record, nil
}

func validateOutcome(outcome DeliveryOutcome) error {
	if outcome.AlertID == "" || outcome.Attempt < 1 || outcome.OccurredAt.IsZero() {
		return errors.New("alert delivery outcome is incomplete")
	}
	switch outcome.Status {
	case StatusDelivered:
		if !validSHA256(outcome.ProviderMessageIDSHA256) || (outcome.ProviderThreadIDSHA256 != "" && !validSHA256(outcome.ProviderThreadIDSHA256)) || outcome.ProviderAcceptedAt.IsZero() || outcome.FailureClass != "" {
			return errors.New("delivered alert outcome is invalid")
		}
	case StatusFailed, StatusUnknown:
		if strings.TrimSpace(outcome.FailureClass) == "" || outcome.ProviderMessageIDSHA256 != "" || outcome.ProviderThreadIDSHA256 != "" || !outcome.ProviderAcceptedAt.IsZero() {
			return errors.New("failed alert outcome is invalid")
		}
	default:
		return errors.New("alert delivery outcome status is invalid")
	}
	return nil
}

func validSHA256(value string) bool {
	if len(value) != sha256.Size*2 {
		return false
	}
	_, err := hex.DecodeString(value)
	return err == nil
}

func renderPayload(raw string) ([]byte, error) {
	var payload struct {
		Summary           string   `json:"summary"`
		Details           []string `json:"details"`
		RecommendedAction string   `json:"recommended_action"`
	}
	if err := json.Unmarshal([]byte(raw), &payload); err != nil {
		return nil, err
	}
	var rendered strings.Builder
	rendered.WriteString(payload.Summary)
	for _, detail := range payload.Details {
		fmt.Fprintf(&rendered, "\n- %s", detail)
	}
	if payload.RecommendedAction != "" {
		fmt.Fprintf(&rendered, "\n\n建議處置：%s", payload.RecommendedAction)
	}
	return []byte(rendered.String()), nil
}

func eventID(alertID string, attempt int, status Status, occurred string) string {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s|%d|%s|%s", alertID, attempt, status, occurred)))
	return "alert-delivery-" + hex.EncodeToString(sum[:10])
}

func nullable(value string) any {
	if value == "" {
		return nil
	}
	return value
}

func boolInt(value bool) int {
	if value {
		return 1
	}
	return 0
}

func (r Record) String() string { return fmt.Sprintf("%s:%s", r.AlertID, r.Status) }
