package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"time"
)

const paperWorkerStarted = "paper.decision_worker_started"
const paperWorkerFinished = "paper.decision_worker_finished"

// PaperWorkerReceipt describes one isolated, non-trading decision worker. It
// does not create a Canary cycle, authorize an order or replace the ledger.
// Both receipt events are immutable and live in the existing runtime journal.
type PaperWorkerReceipt struct {
	SchemaVersion int       `json:"paper_worker_schema_version"`
	ReleaseID     string    `json:"release_id"`
	TradingDate   string    `json:"trading_date"`
	Phase         string    `json:"phase"`
	ContextSHA256 string    `json:"context_sha256"`
	ProgramSHA256 string    `json:"program_sha256"`
	ImageDigest   string    `json:"image_digest"`
	InvocationID  string    `json:"invocation_id"`
	ScheduledAt   time.Time `json:"scheduled_at"`
	DeadlineAt    time.Time `json:"deadline_at"`
	StartedAt     time.Time `json:"started_at"`
	CompletedAt   time.Time `json:"completed_at,omitempty"`
	Status        string    `json:"status"`
	Reason        string    `json:"reason,omitempty"`
	ExitCode      int       `json:"exit_code"`
}

func workerKey(release, day, phase string) (string, error) {
	if !validIdentifier(release) || !validReviewDate(day) || phase != "premarket" && phase != "intraday" {
		return "", ErrConflict
	}
	return "paper-decision-worker:" + release + ":" + day + ":" + phase, nil
}

func validWorker(r PaperWorkerReceipt) bool {
	_, err := workerKey(r.ReleaseID, r.TradingDate, r.Phase)
	image := strings.Split(r.ImageDigest, "@sha256:")
	return err == nil && sha256Pattern.MatchString(r.ContextSHA256) && sha256Pattern.MatchString(r.ProgramSHA256) && len(image) == 2 && image[0] != "" && sha256Pattern.MatchString(image[1]) && regexp.MustCompile(`^[a-f0-9]{32}$`).MatchString(r.InvocationID) && !r.ScheduledAt.IsZero() && !r.StartedAt.IsZero() && !r.StartedAt.Before(r.ScheduledAt) && r.StartedAt.Before(r.DeadlineAt) && r.DeadlineAt.Sub(r.ScheduledAt) <= 25*time.Minute && r.ScheduledAt.In(time.FixedZone("Asia/Taipei", 8*3600)).Format(time.DateOnly) == r.TradingDate
}

func sameWorker(a, b PaperWorkerReceipt) bool {
	return a.ReleaseID == b.ReleaseID && a.TradingDate == b.TradingDate && a.Phase == b.Phase && a.ContextSHA256 == b.ContextSHA256 && a.ProgramSHA256 == b.ProgramSHA256 && a.ImageDigest == b.ImageDigest && a.ScheduledAt.Equal(b.ScheduledAt) && a.DeadlineAt.Equal(b.DeadlineAt)
}

type workerReader interface {
	QueryRowContext(context.Context, string, ...any) *sql.Row
}

func readWorker(ctx context.Context, reader workerReader, key, kind string) (PaperWorkerReceipt, bool, error) {
	var raw string
	err := reader.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", kind, key).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return PaperWorkerReceipt{}, false, nil
	}
	if err != nil {
		return PaperWorkerReceipt{}, false, err
	}
	var envelope struct {
		Receipt PaperWorkerReceipt `json:"receipt"`
	}
	if json.Unmarshal([]byte(raw), &envelope) != nil || envelope.Receipt.SchemaVersion != 1 || !validWorker(envelope.Receipt) {
		return PaperWorkerReceipt{}, false, ErrConflict
	}
	return envelope.Receipt, true, nil
}

func (s *Store) StartPaperWorker(ctx context.Context, input PaperWorkerReceipt) (bool, error) {
	if s == nil || s.db == nil || !validWorker(input) || input.Status != "" || input.Reason != "" || input.ExitCode != 0 || !input.CompletedAt.IsZero() {
		return false, ErrConflict
	}
	if err := s.VerifyPortfolioRelease(ctx, input.ReleaseID); err != nil {
		return false, err
	}
	key, _ := workerKey(input.ReleaseID, input.TradingDate, input.Phase)
	tx, err := s.begin(ctx)
	if err != nil {
		return false, err
	}
	defer rollback(tx)
	prior, found, err := readWorker(ctx, tx, key, paperWorkerStarted)
	if err != nil {
		return false, err
	}
	if found {
		if !sameWorker(prior, input) {
			return false, ErrConflict
		}
		return false, tx.Commit()
	}
	input.SchemaVersion, input.Status = 1, "running"
	if err = s.recordEvent(ctx, tx, paperWorkerStarted, input.ReleaseID, "", key, map[string]any{"receipt": input}, input.StartedAt); err != nil {
		return false, err
	}
	return true, tx.Commit()
}

func (s *Store) FinishPaperWorker(ctx context.Context, input PaperWorkerReceipt) error {
	if s == nil || s.db == nil || !validWorker(input) || input.CompletedAt.Before(input.StartedAt) || !validIdentifier(input.Reason) || input.Status != "succeeded" && input.Status != "failed" && input.Status != "skipped" || input.ExitCode < 0 || input.ExitCode > 255 || input.Status == "failed" && input.ExitCode == 0 || input.Status != "failed" && input.ExitCode != 0 {
		return ErrConflict
	}
	key, _ := workerKey(input.ReleaseID, input.TradingDate, input.Phase)
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	started, found, err := readWorker(ctx, tx, key, paperWorkerStarted)
	if err != nil {
		return err
	}
	if !found || !sameWorker(started, input) || started.InvocationID != input.InvocationID || !started.StartedAt.Equal(input.StartedAt) {
		return ErrConflict
	}
	prior, found, err := readWorker(ctx, tx, key, paperWorkerFinished)
	if err != nil {
		return err
	}
	if found {
		if prior.Status != input.Status || prior.Reason != input.Reason || prior.ExitCode != input.ExitCode {
			return ErrConflict
		}
		return tx.Commit()
	}
	input.SchemaVersion = 1
	if err = s.recordEvent(ctx, tx, paperWorkerFinished, input.ReleaseID, "", key, map[string]any{"receipt": input}, input.CompletedAt); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) PaperWorker(ctx context.Context, release, day, phase string) (PaperWorkerReceipt, bool, error) {
	key, err := workerKey(release, day, phase)
	if s == nil || s.db == nil || err != nil {
		return PaperWorkerReceipt{}, false, ErrConflict
	}
	if receipt, found, err := readWorker(ctx, s.db, key, paperWorkerFinished); err != nil || found {
		return receipt, found, err
	}
	return readWorker(ctx, s.db, key, paperWorkerStarted)
}
