// Package cloudruntime provides the fail-closed Linux container host used by
// AI Quant Lab before a specific Paper or Live release is authorized.
package cloudruntime

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const healthSchemaVersion = 1

var ErrIntegrity = errors.New("cloud runtime SQLite event chain is invalid")

type Config struct {
	Environment string
	DBPath      string
	HealthPath  string
	Now         func() time.Time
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
// authority. Opening the store applies the existing idempotent migrations.
func (h *Host) Check(ctx context.Context) (Health, error) {
	if err := ctx.Err(); err != nil {
		return Health{}, err
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: h.config.DBPath})
	if err != nil {
		return Health{}, fmt.Errorf("open cloud runtime store: %w", err)
	}
	defer store.Close()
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
	<-ctx.Done()
	if errors.Is(ctx.Err(), context.Canceled) {
		return nil
	}
	return ctx.Err()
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
