// Package cloudruntime provides the fail-closed Linux container host used by
// AI Quant Lab before a specific Paper or Live release is authorized.
package cloudruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	_ "modernc.org/sqlite"
)

const healthSchemaVersion = 1

const (
	EnvironmentDevelopment = "development"
	EnvironmentPaper       = "paper"
	EnvironmentLive        = "live"
	environmentOperational = "operational"
)

var (
	ErrIntegrity       = errors.New("cloud runtime SQLite integrity is invalid")
	errIntegrityResult = errors.New("sqlite reported an integrity failure")
	// errChainInvalid is the store's own sentinel, so a chain failure whose
	// record the store could not write (it wraps the sentinel) is definitive
	// here as well and Run stops the host instead of running on unrecorded.
	errChainInvalid          = opsruntime.ErrEventChainInvalid
	ErrMissingDatabase       = errors.New("cloud runtime SQLite database is missing")
	ErrUninitializedDatabase = errors.New("cloud runtime SQLite database is uninitialized")
)

type Config struct {
	Environment         string
	DBPath              string
	HealthPath          string
	InitializeIfMissing bool
	Now                 func() time.Time
	// fullVerifyEvery overrides the daily 05:30 Taipei full verification cadence
	// in tests. Zero keeps the daily schedule.
	fullVerifyEvery time.Duration
}

// fullVerificationHour and fullVerificationMinute place the daily full
// verification after the night close (05:00) and before premarket work (08:15).
const (
	fullVerificationHour   = 5
	fullVerificationMinute = 30
)

var taipei = time.FixedZone("Asia/Taipei", 8*60*60)

type Health struct {
	SchemaVersion        int    `json:"schema_version"`
	Environment          string `json:"environment"`
	State                string `json:"state"`
	CheckedAt            string `json:"checked_at"`
	SQLiteIntegrity      string `json:"sqlite_integrity"`
	TransactionAuthority bool   `json:"transaction_authority"`
	LiveEffect           string `json:"live_effect"`
}

type Host struct{ config Config }

// Environment is the normalized environment (operational is paper).
func (h *Host) Environment() string { return h.config.Environment }

func New(config Config) (*Host, error) {
	if config.Environment == environmentOperational {
		config.Environment = EnvironmentPaper
	}
	if config.Environment != EnvironmentDevelopment && config.Environment != EnvironmentPaper && config.Environment != EnvironmentLive {
		return nil, fmt.Errorf("cloud runtime environment must be development, paper, or live")
	}
	if strings.TrimSpace(config.DBPath) == "" || strings.TrimSpace(config.HealthPath) == "" {
		return nil, fmt.Errorf("cloud runtime database and health paths are required")
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	return &Host{config: config}, nil
}

// Check is the container HEALTHCHECK. It verifies the canonical SQLite store
// without granting any transaction authority: one quick page check, the
// canonical schema, and the event chain from its last verified mark, so the
// cost stays proportional to the events appended since the previous check.
// A definitive failure found by any verification is recorded beside the
// database (see Run and opsruntime.InvalidateChainMark), which keeps this check
// failing. A missing database is created only during an explicit first boot.
func (h *Host) Check(ctx context.Context) (Health, error) {
	return h.check(ctx, false)
}

func (h *Host) check(ctx context.Context, full bool) (Health, error) {
	if err := ctx.Err(); err != nil {
		return Health{}, err
	}
	info, statErr := os.Stat(h.config.DBPath)
	missing := errors.Is(statErr, os.ErrNotExist)
	if statErr != nil && !missing {
		return Health{}, fmt.Errorf("stat cloud runtime store: %w", statErr)
	}
	if missing && !h.config.InitializeIfMissing {
		return Health{}, ErrMissingDatabase
	}
	if !missing {
		if info.Size() == 0 {
			return Health{}, ErrUninitializedDatabase
		}
		if full {
			if err := verifySQLiteIntegrity(ctx, h.config.DBPath); err != nil {
				return Health{}, err
			}
		} else if err := verifySQLiteQuickCheck(ctx, h.config.DBPath); err != nil {
			return Health{}, err
		}
		if err := verifyCanonicalSchema(ctx, h.config.DBPath); err != nil {
			return Health{}, err
		}
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: h.config.DBPath})
	if err != nil {
		return Health{}, fmt.Errorf("open cloud runtime store: %w", err)
	}
	defer store.Close()
	if missing {
		if err = verifyCanonicalSchema(ctx, h.config.DBPath); err != nil {
			return Health{}, err
		}
	}
	var recovery opsruntime.Recovery
	if full {
		recovery, err = store.RecoverFull(ctx)
	} else {
		recovery, err = store.Recover(ctx)
	}
	if err != nil {
		return Health{}, fmt.Errorf("recover cloud runtime store: %w", err)
	}
	if !recovery.IntegrityVerified {
		return Health{}, fmt.Errorf("%w: %w", ErrIntegrity, errChainInvalid)
	}
	return h.health("ready", "verified"), nil
}

// definitiveFailure reports whether a full-verification error is a finding
// about the evidence itself (an integrity_check result, or a chain the store
// found invalid, whether or not it managed to record that) rather than a
// transient error (a busy database, a cancelled context) that a restart
// re-verifies.
func definitiveFailure(err error) bool {
	return errors.Is(err, errIntegrityResult) || errors.Is(err, errChainInvalid)
}

// recordDefinitiveFailure persists a definitive full-verification failure as
// the invalid record beside the database (the store records chain failures
// itself; an integrity_check result only the host sees). Every later check,
// from this container or a rebuilt one, and the Dashboard fail closed on it
// until an operator repairs the evidence and removes the record. Returning the
// write error lets Run stop the host, whose restart re-verifies, rather than
// run on with a failure nobody can see.
func (h *Host) recordDefinitiveFailure(err error) error {
	if !definitiveFailure(err) {
		return nil
	}
	dbPath, absErr := filepath.Abs(h.config.DBPath)
	if absErr != nil {
		dbPath = h.config.DBPath
	}
	if recordErr := opsruntime.InvalidateChainMark(dbPath, err.Error()); recordErr != nil {
		return fmt.Errorf("record integrity failure: %w", recordErr)
	}
	return nil
}

func (h *Host) health(state, integrity string) Health {
	return Health{
		SchemaVersion:        healthSchemaVersion,
		Environment:          h.config.Environment,
		State:                state,
		CheckedAt:            h.config.Now().UTC().Format(time.RFC3339),
		SQLiteIntegrity:      integrity,
		TransactionAuthority: false,
		LiveEffect:           "none",
	}
}

func verifyCanonicalSchema(ctx context.Context, path string) error {
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return fmt.Errorf("open SQLite schema check: %w", err)
	}
	defer db.Close()
	var count int
	err = db.QueryRowContext(ctx, `SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name IN ('schema_migrations','runtime_events')`).Scan(&count)
	if err != nil {
		return fmt.Errorf("check canonical SQLite schema: %w", err)
	}
	if count != 2 {
		return ErrUninitializedDatabase
	}
	return nil
}

// verifySQLiteIntegrity runs the full page and index check used at start and
// once a day; verifySQLiteQuickCheck runs the cheaper quick_check that the
// 30-second HEALTHCHECK can afford while the store grows.
func verifySQLiteIntegrity(ctx context.Context, path string) error {
	return verifySQLitePragma(ctx, path, "PRAGMA integrity_check")
}

func verifySQLiteQuickCheck(ctx context.Context, path string) error {
	return verifySQLitePragma(ctx, path, "PRAGMA quick_check")
}

func verifySQLitePragma(ctx context.Context, path, pragma string) error {
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return fmt.Errorf("open SQLite integrity check: %w", err)
	}
	defer db.Close()
	rows, err := db.QueryContext(ctx, pragma)
	if err != nil {
		return fmt.Errorf("%w: %v", ErrIntegrity, err)
	}
	defer rows.Close()
	resultCount := 0
	for rows.Next() {
		var result string
		if err = rows.Scan(&result); err != nil {
			return fmt.Errorf("%w: %v", ErrIntegrity, err)
		}
		resultCount++
		if result != "ok" {
			return fmt.Errorf("%w: %w: %s", ErrIntegrity, errIntegrityResult, result)
		}
	}
	if err = rows.Err(); err != nil {
		return fmt.Errorf("%w: %v", ErrIntegrity, err)
	}
	if resultCount != 1 {
		return fmt.Errorf("%w: unexpected integrity result count %d", ErrIntegrity, resultCount)
	}
	return nil
}

// Run performs the full verification (integrity_check and every event hash) at
// start, writes the ephemeral health snapshot, then repeats the full
// verification once a day at 05:30 Taipei. A definitive failure is recorded
// beside the database (recordDefinitiveFailure), which makes every HEALTHCHECK
// fail closed, and is written to the health snapshot; the host then stays up,
// at start as well as during the day, because cancel, flatten, Snapshot and
// Reconcile reach this container through docker exec and a restart loop would
// deny them (evidence failure may block new risk, never risk reduction). Any
// other startup error stops the host so the restart re-verifies. A
// release-specific scheduler is a separate, explicitly authorized mode and is
// never inferred from this host being up.
func (h *Host) Run(ctx context.Context) error {
	health, err := h.check(ctx, true)
	if err != nil {
		if !definitiveFailure(err) {
			return err
		}
		if recordErr := h.recordDefinitiveFailure(err); recordErr != nil {
			return recordErr
		}
		health = h.health("integrity_failed", "invalid")
	}
	if err = writeHealth(h.config.HealthPath, health); err != nil {
		return err
	}
	for {
		timer := time.NewTimer(h.untilNextFullVerification())
		select {
		case <-ctx.Done():
			timer.Stop()
			if errors.Is(ctx.Err(), context.Canceled) {
				return nil
			}
			return ctx.Err()
		case <-timer.C:
		}
		health, err = h.check(ctx, true)
		if err != nil {
			if ctx.Err() != nil {
				continue
			}
			if recordErr := h.recordDefinitiveFailure(err); recordErr != nil {
				return recordErr
			}
			health = h.health("integrity_failed", "invalid")
		}
		if err = writeHealth(h.config.HealthPath, health); err != nil {
			return err
		}
	}
}

func (h *Host) untilNextFullVerification() time.Duration {
	if h.config.fullVerifyEvery > 0 {
		return h.config.fullVerifyEvery
	}
	now := h.config.Now().In(taipei)
	next := time.Date(now.Year(), now.Month(), now.Day(), fullVerificationHour, fullVerificationMinute, 0, 0, taipei)
	if !next.After(now) {
		next = next.AddDate(0, 0, 1)
	}
	return next.Sub(now)
}

func writeHealth(path string, health Health) error {
	directory := filepath.Dir(path)
	if err := os.MkdirAll(directory, 0o755); err != nil {
		return fmt.Errorf("create health directory: %w", err)
	}
	content, err := json.Marshal(health)
	if err != nil {
		return fmt.Errorf("encode health: %w", err)
	}
	temporary, err := os.CreateTemp(directory, ".health-*.json")
	if err != nil {
		return fmt.Errorf("create health snapshot: %w", err)
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err = temporary.Chmod(0o644); err == nil {
		_, err = temporary.Write(append(content, '\n'))
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return fmt.Errorf("write health snapshot: %w", err)
	}
	if err = os.Rename(temporaryPath, path); err != nil {
		return fmt.Errorf("publish health snapshot: %w", err)
	}
	return nil
}
