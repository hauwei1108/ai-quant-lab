package opsruntime

import (
	"context"
	"fmt"
	"path/filepath"
	"strings"
	"time"
)

type PortfolioRehearsalReleaseInput struct {
	ReleaseID     string
	ContextPath   string
	ContextSHA256 string
	At            time.Time
}

// InitializePortfolioRehearsalRelease creates the release authority required
// by the portfolio ledger only in a completely empty, isolated database. It
// cannot add authority to an existing Paper control plane.
func (s *Store) InitializePortfolioRehearsalRelease(ctx context.Context, input PortfolioRehearsalReleaseInput) error {
	clean := filepath.ToSlash(filepath.Clean(input.ContextPath))
	if s == nil || !strings.HasPrefix(input.ReleaseID, "portfolio-rehearsal-") || !validIdentifier(input.ReleaseID) || clean != input.ContextPath || !strings.HasPrefix(clean, "workspace/context/") || !sha256Pattern.MatchString(input.ContextSHA256) || input.At.IsZero() {
		return ErrConflict
	}
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback()
	for _, table := range []string{"releases", "runtime_events", "cycles", "schedule_runs"} {
		var count int
		if err = tx.QueryRowContext(ctx, "SELECT count(*) FROM "+table).Scan(&count); err != nil || count != 0 {
			return fmt.Errorf("%w: rehearsal database is not empty", ErrConflict)
		}
	}
	_, err = tx.ExecContext(ctx, `INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, input.ReleaseID, "1.0.0", "canary", clean, input.ContextSHA256, input.ContextSHA256, stamp(input.At), stamp(input.At))
	if err != nil {
		return err
	}
	return tx.Commit()
}
