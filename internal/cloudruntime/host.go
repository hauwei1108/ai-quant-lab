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
	ErrIntegrity             = errors.New("cloud runtime SQLite integrity is invalid")
	errIntegrityResult       = errors.New("sqlite reported an integrity failure")
	errChainInvalid          = errors.New("runtime event chain is invalid")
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
// A full verification that found the store invalid leaves an invalid mark
// beside the database (see Run), which keeps this check failing. A missing
// database is created only during an explicit first boot.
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

// recordDefinitiveFailure persists a full-verification failure that the
// incremental check cannot see on its own (an integrity_check result, or a
// chain the store found invalid) as an invalid mark beside the database. Every
// later check, from this container or a rebuilt one, then fails closed until an
// operator repairs the evidence and removes the mark. Transient errors (a busy
// database, a cancelled context) are not recorded: a restart re-verifies them.
func (h *Host) recordDefinitiveFailure(err error) {
	if !errors.Is(err, errIntegrityResult) && !errors.Is(err, errChainInvalid) {
		return
	}
	dbPath, absErr := filepath.Abs(h.config.DBPath)
	if absErr != nil {
		dbPath = h.config.DBPath
	}
	_ = opsruntime.InvalidateChainMark(dbPath, err.Error())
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
// verification once a day at 05:30 Taipei. A definitive failure is recorded as
// an invalid mark beside the database (recordDefinitiveFailure), which makes
// every HEALTHCHECK fail closed, and the daily failure is also written to the
// health snapshot instead of stopping the container mid-session. A
// release-specific scheduler is a separate, explicitly authorized mode and is
// never inferred from this host being up.
func (h *Host) Run(ctx context.Context) error {
	health, err := h.check(ctx, true)
	if err != nil {
		h.recordDefinitiveFailure(err)
		return err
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
			h.recordDefinitiveFailure(err)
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
