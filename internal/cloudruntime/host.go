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

var (
	ErrIntegrity             = errors.New("cloud runtime SQLite integrity is invalid")
	ErrMissingDatabase       = errors.New("cloud runtime SQLite database is missing")
	ErrUninitializedDatabase = errors.New("cloud runtime SQLite database is uninitialized")
)

type Config struct {
	Environment         string
	DBPath              string
	HealthPath          string
	InitializeIfMissing bool
	Now                 func() time.Time
	DiagnosticPaper     DiagnosticPaperWorker
}

type DiagnosticPaperWorker interface {
	RunPending(context.Context) (bool, error)
}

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
	if config.Environment != "development" && config.Environment != "operational" {
		return nil, fmt.Errorf("cloud runtime environment must be development or operational")
	}
	if strings.TrimSpace(config.DBPath) == "" || strings.TrimSpace(config.HealthPath) == "" {
		return nil, fmt.Errorf("cloud runtime database and health paths are required")
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	return &Host{config: config}, nil
}

// Check verifies the canonical SQLite store without granting any transaction
// authority. A missing database is created only during an explicit first boot.
func (h *Host) Check(ctx context.Context) (Health, error) {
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
		if err := verifySQLiteIntegrity(ctx, h.config.DBPath); err != nil {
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
	if err = verifySQLiteIntegrity(ctx, h.config.DBPath); err != nil {
		return Health{}, err
	}
	if err = verifyCanonicalSchema(ctx, h.config.DBPath); err != nil {
		return Health{}, err
	}
	recovery, err := store.Recover(ctx)
	if err != nil {
		return Health{}, fmt.Errorf("recover cloud runtime store: %w", err)
	}
	if !recovery.IntegrityVerified {
		return Health{}, ErrIntegrity
	}
	return Health{
		SchemaVersion:        healthSchemaVersion,
		Environment:          h.config.Environment,
		State:                "ready",
		CheckedAt:            h.config.Now().UTC().Format(time.RFC3339),
		SQLiteIntegrity:      "verified",
		TransactionAuthority: false,
		LiveEffect:           "none",
	}, nil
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

func verifySQLiteIntegrity(ctx context.Context, path string) error {
	db, err := sql.Open("sqlite", path)
	if err != nil {
		return fmt.Errorf("open SQLite integrity check: %w", err)
	}
	defer db.Close()
	rows, err := db.QueryContext(ctx, "PRAGMA integrity_check")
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
			return fmt.Errorf("%w: %s", ErrIntegrity, result)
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

// Run writes only an ephemeral health snapshot and then remains alive until
// the container is stopped. A release-specific scheduler is a separate,
// explicitly authorized mode and is never inferred from this host being up.
func (h *Host) Run(ctx context.Context) error {
	health, err := h.Check(ctx)
	if err != nil {
		return err
	}
	if err = writeHealth(h.config.HealthPath, health); err != nil {
		return err
	}
	if h.config.DiagnosticPaper == nil {
		<-ctx.Done()
		if errors.Is(ctx.Err(), context.Canceled) {
			return nil
		}
		return ctx.Err()
	}
	for {
		active, workerErr := h.config.DiagnosticPaper.RunPending(ctx)
		if ctx.Err() != nil {
			if errors.Is(ctx.Err(), context.Canceled) {
				return nil
			}
			return ctx.Err()
		}
		delay := 5 * time.Second
		if workerErr != nil {
			fmt.Fprintf(os.Stderr, "diagnostic paper worker failed closed: %v\n", workerErr)
			delay = 30 * time.Second
		} else if active {
			delay = time.Second
		}
		timer := time.NewTimer(delay)
		select {
		case <-ctx.Done():
			timer.Stop()
			if errors.Is(ctx.Err(), context.Canceled) {
				return nil
			}
			return ctx.Err()
		case <-timer.C:
		}
	}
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
