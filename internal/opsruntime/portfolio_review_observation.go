package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

const portfolioNightSignalEvent = "paper.portfolio_night_signal_observed"
const portfolioNightSessionEvent = "paper.portfolio_night_session_observed"
const portfolioReviewSourceInvalidatedEvent = "paper.portfolio_review_source_invalidated"

// These observations document a validated Host signal and a completed session.
// They are never read by Portfolio, Risk, Broker, or Execution.
type PortfolioNightSignalObservation struct {
	SchemaVersion   int                             `json:"portfolio_night_signal_schema_version"`
	TradingDate     string                          `json:"trading_date"`
	SignalDate      string                          `json:"signal_date"`
	ReleaseID       string                          `json:"release_id"`
	ProgramSHA256   string                          `json:"program_sha256"`
	StrategyID      string                          `json:"strategy_id"`
	StrategyVersion string                          `json:"strategy_version"`
	RawSignal       string                          `json:"raw_signal"`
	SourceSHA256    string                          `json:"source_sha256"`
	ObservedAt      time.Time                       `json:"observed_at"`
	SignalEvidence  *agentpaper.NightSignalEvidence `json:"signal_evidence,omitempty"`
}

type PortfolioNightSessionObservation struct {
	SchemaVersion  int       `json:"portfolio_night_session_schema_version"`
	TradingDate    string    `json:"trading_date"`
	ReleaseID      string    `json:"release_id"`
	ProgramSHA256  string    `json:"program_sha256"`
	LedgerRevision uint64    `json:"ledger_revision"`
	ResultSHA256   string    `json:"result_sha256"`
	CompletedAt    time.Time `json:"completed_at"`
}

func validReviewDate(day string) bool {
	parsed, err := time.Parse(time.DateOnly, day)
	return err == nil && parsed.Format(time.DateOnly) == day
}

func (s *Store) RecordPortfolioNightSignal(ctx context.Context, value PortfolioNightSignalObservation) error {
	if s == nil || s.db == nil || !validReviewDate(value.TradingDate) || !validReviewDate(value.SignalDate) || value.SignalDate > value.TradingDate || !validIdentifier(value.ReleaseID) || !sha256Pattern.MatchString(value.ProgramSHA256) || !validIdentifier(value.StrategyID) || !validIdentifier(value.StrategyVersion) || !sha256Pattern.MatchString(value.SourceSHA256) || value.ObservedAt.IsZero() || value.RawSignal != "flat" && value.RawSignal != "long" && value.RawSignal != "short" {
		return ErrConflict
	}
	if err := s.VerifyPortfolioRelease(ctx, value.ReleaseID); err != nil {
		return err
	}
	if value.SignalEvidence != nil {
		observation, err := value.SignalEvidence.Observation(agentpaper.NightSignalBinding{StrategyID: value.StrategyID, StrategyVersion: value.StrategyVersion, SignalDate: value.SignalDate})
		if err != nil || observation.RawSignal != value.RawSignal || value.SourceSHA256 != value.SignalEvidence.EnvelopeSHA256 {
			return ErrConflict
		}
	}
	value.SchemaVersion = 1
	return s.recordUniquePortfolioObservation(ctx, portfolioNightSignalEvent, value.ReleaseID, value.TradingDate, value, value.ObservedAt)
}

// RecordPortfolioNightSignalEvidence is the new producer entry. The old method
// remains for historic schema-1 rows; new callers must supply exact evidence.
func (s *Store) RecordPortfolioNightSignalEvidence(ctx context.Context, value PortfolioNightSignalObservation, evidence agentpaper.NightSignalEvidence) error {
	observation, err := evidence.Observation(agentpaper.NightSignalBinding{StrategyID: value.StrategyID, StrategyVersion: value.StrategyVersion, SignalDate: value.SignalDate})
	if err != nil || observation.OHLCComplete == nil || value.RawSignal != observation.RawSignal || value.SourceSHA256 != evidence.EnvelopeSHA256 {
		return ErrConflict
	}
	copy := evidence
	copy.EnvelopeBytes = append([]byte(nil), evidence.EnvelopeBytes...)
	value.SignalEvidence = &copy
	return s.RecordPortfolioNightSignal(ctx, value)
}

func (s *Store) RecordPortfolioNightSession(ctx context.Context, value PortfolioNightSessionObservation) error {
	if s == nil || s.db == nil || !validReviewDate(value.TradingDate) || !validIdentifier(value.ReleaseID) || !sha256Pattern.MatchString(value.ProgramSHA256) || !sha256Pattern.MatchString(value.ResultSHA256) || value.LedgerRevision == 0 || value.CompletedAt.IsZero() {
		return ErrConflict
	}
	if err := s.VerifyPortfolioRelease(ctx, value.ReleaseID); err != nil {
		return err
	}
	ledger, found, err := s.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Revision != value.LedgerRevision || ledger.Pending != nil || len(ledger.State.Book().Day) > 0 {
		return ErrConflict
	}
	value.SchemaVersion = 1
	return s.recordUniquePortfolioObservation(ctx, portfolioNightSessionEvent, value.ReleaseID, value.TradingDate, value, value.CompletedAt)
}

func (s *Store) recordUniquePortfolioObservation(ctx context.Context, eventType, releaseID, day string, value any, at time.Time) error {
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	key := eventType + ":" + day
	var raw, sourceHash string
	err = tx.QueryRowContext(ctx, `SELECT payload_json,event_hash FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1`, eventType, key).Scan(&raw, &sourceHash)
	encoded, encodeErr := canonicalJSON(value)
	if encodeErr != nil {
		return encodeErr
	}
	if err == nil {
		var prior map[string]json.RawMessage
		if json.Unmarshal([]byte(raw), &prior) != nil || len(prior["observation"]) == 0 {
			return ErrConflict
		}
		if eventType == portfolioNightSessionEvent {
			var original PortfolioNightSessionObservation
			current, ok := value.(PortfolioNightSessionObservation)
			if !ok || json.Unmarshal(prior["observation"], &original) != nil {
				return ErrConflict
			}
			var invalidated int
			if err := tx.QueryRowContext(ctx, `SELECT count(*) FROM runtime_events WHERE event_type=? AND schedule_id=?`, portfolioReviewSourceInvalidatedEvent, "portfolio-review-invalidated:"+sourceHash).Scan(&invalidated); err != nil {
				return err
			}
			if invalidated != 0 || current.CompletedAt.Before(original.CompletedAt) {
				return ErrConflict
			}
			if current.LedgerRevision > original.LedgerRevision {
				if err := nightSessionReconciliationRetry(ctx, tx, original, current); err != nil {
					return err
				}
				// Later close-session calls may only add fresh flat reconciliation.
				// Keep the first actual close's exact revision, hash and timestamp.
				return tx.Commit()
			}
		}
		var normalized any
		if json.Unmarshal(prior["observation"], &normalized) != nil {
			return ErrConflict
		}
		var current any
		if json.Unmarshal([]byte(encoded), &current) != nil {
			return ErrConflict
		}
		priorMap, priorOK := normalized.(map[string]any)
		currentMap, currentOK := current.(map[string]any)
		if !priorOK || !currentOK {
			return ErrConflict
		}
		delete(priorMap, "observed_at")
		delete(priorMap, "completed_at")
		delete(currentMap, "observed_at")
		delete(currentMap, "completed_at")
		if eventType == portfolioNightInputCashEvent {
			// Keep the original proof; a retry may have a newer flat snapshot.
			delete(priorMap, "ledger_revision")
			delete(currentMap, "ledger_revision")
		}
		priorJSON, jsonErr := canonicalJSON(priorMap)
		currentJSON, currentErr := canonicalJSON(currentMap)
		if jsonErr != nil || currentErr != nil || priorJSON != currentJSON {
			return fmt.Errorf("%w: conflicting immutable portfolio observation", ErrConflict)
		}
		return tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if err = s.recordEvent(ctx, tx, eventType, releaseID, "agent-paper-"+timeDateCompact(day), key, map[string]any{"observation": value}, at); err != nil {
		return err
	}
	return tx.Commit()
}

func nightSessionReconciliationRetry(ctx context.Context, tx *sql.Tx, original, current PortfolioNightSessionObservation) error {
	if original.SchemaVersion != 1 || original.ReleaseID != current.ReleaseID || original.ProgramSHA256 != current.ProgramSHA256 || original.TradingDate != current.TradingDate || !sha256Pattern.MatchString(original.ResultSHA256) || original.LedgerRevision == 0 || original.CompletedAt.IsZero() {
		return ErrConflict
	}
	rows, err := tx.QueryContext(ctx, `SELECT release_id,cycle_id,payload_json FROM runtime_events WHERE event_type=? AND json_extract(payload_json,'$.ledger.revision')>? AND json_extract(payload_json,'$.ledger.revision')<=? ORDER BY event_sequence`, portfolioLedgerEvent, original.LedgerRevision, current.LedgerRevision)
	if err != nil {
		return err
	}
	defer rows.Close()
	next := original.LedgerRevision + 1
	for rows.Next() {
		var release, cycle, raw string
		if err := rows.Scan(&release, &cycle, &raw); err != nil {
			return err
		}
		var row struct {
			Reason string          `json:"reason"`
			Ledger PortfolioLedger `json:"ledger"`
		}
		if json.Unmarshal([]byte(raw), &row) != nil || release != current.ReleaseID || cycle != "agent-paper-"+timeDateCompact(current.TradingDate) || row.Reason != "verified_account_snapshot" || row.Ledger.Revision != next || row.Ledger.Pending != nil || row.Ledger.State.Validate() != nil || len(row.Ledger.State.Book().Day) > 0 {
			return ErrConflict
		}
		next++
	}
	if err = rows.Err(); err != nil {
		return err
	}
	if next != current.LedgerRevision+1 {
		return ErrConflict
	}
	return nil
}

func timeDateCompact(day string) string { return day[:4] + day[5:7] + day[8:10] }

func (s *Store) PortfolioReviewSourceDate(ctx context.Context, targetHash string) (string, error) {
	if s == nil || s.db == nil || !sha256Pattern.MatchString(targetHash) {
		return "", ErrConflict
	}
	var eventType, payload string
	if err := s.db.QueryRowContext(ctx, `SELECT event_type,payload_json FROM runtime_events WHERE event_hash=?`, targetHash).Scan(&eventType, &payload); err != nil {
		return "", ErrConflict
	}
	if eventType != portfolioNightSignalEvent && eventType != portfolioNightSessionEvent {
		return "", ErrConflict
	}
	var envelope struct {
		Observation struct {
			TradingDate string `json:"trading_date"`
		} `json:"observation"`
	}
	if json.Unmarshal([]byte(payload), &envelope) != nil || !validReviewDate(envelope.Observation.TradingDate) {
		return "", ErrConflict
	}
	return envelope.Observation.TradingDate, nil
}

func (s *Store) FollowingPortfolioReviewDates(ctx context.Context, day string) ([]string, error) {
	if s == nil || s.db == nil || !validReviewDate(day) {
		return nil, ErrConflict
	}
	rows, err := s.db.QueryContext(ctx, `SELECT DISTINCT schedule_id FROM runtime_events WHERE event_type=? AND schedule_id>? ORDER BY schedule_id LIMIT 4`, dailyResearchReviewEvent, "daily-review:"+day)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	result := []string{}
	for rows.Next() {
		var key string
		if err := rows.Scan(&key); err != nil {
			return nil, err
		}
		if len(key) != len("daily-review:")+len(day) || key[:len("daily-review:")] != "daily-review:" || !validReviewDate(key[len("daily-review:"):]) {
			return nil, ErrConflict
		}
		result = append(result, key[len("daily-review:"):])
	}
	return result, rows.Err()
}

func (s *Store) PortfolioReviewRecorded(ctx context.Context, day string) (bool, error) {
	if s == nil || s.db == nil || !validReviewDate(day) {
		return false, ErrConflict
	}
	var count int
	if err := s.db.QueryRowContext(ctx, `SELECT count(*) FROM runtime_events WHERE event_type=? AND schedule_id=?`, dailyResearchReviewEvent, "daily-review:"+day).Scan(&count); err != nil {
		return false, err
	}
	return count > 0, nil
}

func (s *Store) PortfolioReviewBindingForDate(ctx context.Context, day string) (PortfolioReviewBinding, error) {
	if s == nil || s.db == nil || !validReviewDate(day) {
		return PortfolioReviewBinding{}, ErrConflict
	}
	var raw string
	err := s.db.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence DESC LIMIT 1`, dailyResearchReviewEvent, "daily-review:"+day).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return PortfolioReviewBinding{}, nil
	}
	if err != nil {
		return PortfolioReviewBinding{}, err
	}
	var envelope struct {
		Review DailyResearchReview `json:"review"`
	}
	if json.Unmarshal([]byte(raw), &envelope) != nil || envelope.Review.TradingDate != day {
		return PortfolioReviewBinding{}, ErrConflict
	}
	review := envelope.Review
	if review.SchemaVersion != 2 || review.ReleaseID == "" && review.ProgramSHA256 == "" && len(review.StrategyKeys) == 0 {
		return PortfolioReviewBinding{}, nil
	}
	if !validIdentifier(review.ReleaseID) || !sha256Pattern.MatchString(review.ProgramSHA256) || len(review.StrategyKeys) == 0 || len(review.StrategyKeys) > 7 {
		return PortfolioReviewBinding{}, ErrConflict
	}
	binding := PortfolioReviewBinding{ReleaseID: review.ReleaseID, ProgramSHA256: review.ProgramSHA256, Strategies: make(map[string]bool, len(review.StrategyKeys))}
	for _, key := range review.StrategyKeys {
		if binding.Strategies[key] {
			return PortfolioReviewBinding{}, ErrConflict
		}
		parts := strings.Split(key, "@")
		if len(parts) != 2 || !validIdentifier(parts[0]) || !validIdentifier(parts[1]) {
			return PortfolioReviewBinding{}, ErrConflict
		}
		binding.Strategies[key] = true
	}
	return binding, nil
}

// InvalidatePortfolioReviewSource appends a correction when a recorded review
// source was wrong. The original event and its hash remain in SQLite.
func (s *Store) InvalidatePortfolioReviewSource(ctx context.Context, targetHash, reason string, at time.Time) error {
	if s == nil || s.db == nil || !sha256Pattern.MatchString(targetHash) || at.IsZero() || reason != "signal_source_invalid" && reason != "session_result_invalid" {
		return ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	var eventType, payload, created string
	var releaseID, cycleID sql.NullString
	if err := tx.QueryRowContext(ctx, `SELECT event_type,release_id,cycle_id,payload_json,created_at FROM runtime_events WHERE event_hash=?`, targetHash).Scan(&eventType, &releaseID, &cycleID, &payload, &created); err != nil {
		return ErrConflict
	}
	if eventType != portfolioNightSignalEvent && eventType != portfolioNightSessionEvent || eventType == portfolioNightSignalEvent && reason != "signal_source_invalid" || eventType == portfolioNightSessionEvent && reason != "session_result_invalid" {
		return ErrConflict
	}
	createdAt, err := time.Parse(time.RFC3339Nano, created)
	if err != nil || at.Before(createdAt) {
		return ErrConflict
	}
	var envelope struct {
		Observation struct {
			TradingDate string `json:"trading_date"`
		} `json:"observation"`
	}
	if json.Unmarshal([]byte(payload), &envelope) != nil || !validReviewDate(envelope.Observation.TradingDate) {
		return ErrConflict
	}
	key := "portfolio-review-invalidated:" + targetHash
	var existing string
	err = tx.QueryRowContext(ctx, `SELECT event_hash FROM runtime_events WHERE event_type=? AND schedule_id=? LIMIT 1`, portfolioReviewSourceInvalidatedEvent, key).Scan(&existing)
	if err == nil {
		return tx.Commit()
	}
	if !errors.Is(err, sql.ErrNoRows) {
		return err
	}
	if err := s.recordEvent(ctx, tx, portfolioReviewSourceInvalidatedEvent, releaseID.String, cycleID.String, key, map[string]any{"portfolio_review_source_invalidation_schema_version": 1, "target_event_hash": targetHash, "target_event_type": eventType, "trading_date": envelope.Observation.TradingDate, "reason": reason}, at); err != nil {
		return err
	}
	return tx.Commit()
}
