package opsruntime

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestPortfolioRehearsalReleaseRequiresAnEmptyIsolatedDatabase(t *testing.T) {
	store, err := Open(context.Background(), OpenConfig{Path: filepath.Join(t.TempDir(), "rehearsal.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	now := time.Date(2026, 9, 23, 14, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	input := PortfolioRehearsalReleaseInput{ReleaseID: "portfolio-rehearsal-sector-0.1.0", ContextPath: "workspace/context/sector.json", ContextSHA256: strings.Repeat("a", 64), At: now}
	if err = store.InitializePortfolioRehearsalRelease(context.Background(), input); err != nil {
		t.Fatal(err)
	}
	var state string
	if err = store.db.QueryRow(`SELECT state FROM releases WHERE release_id=?`, input.ReleaseID).Scan(&state); err != nil || state != "canary" {
		t.Fatalf("state=%q err=%v", state, err)
	}
	if err = store.InitializePortfolioRehearsalRelease(context.Background(), input); err == nil {
		t.Fatal("an existing control plane accepted rehearsal initialization")
	}
}
