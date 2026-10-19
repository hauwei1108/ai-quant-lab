//go:build linux

package main

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
)

func TestNightFinalizeRetryRetainsFirstSQLiteEvidence(t *testing.T) {
	f := newLifecycleFixture(t, agentpaperexecution.Buy)
	t.Setenv("AIQL_IMAGE_DIGEST", f.config.RunningImageDigest)
	f.config.TradingDate, f.config.Session = "2026-10-14", "night"
	readEvidence := func() (string, string) {
		t.Helper()
		db, err := sql.Open("sqlite", "file:"+f.config.DBPath+"?mode=ro")
		if err != nil {
			t.Fatal(err)
		}
		defer db.Close()
		var count int
		if err = db.QueryRow("SELECT count(*) FROM runtime_events WHERE event_type='paper.portfolio_night_session_observed'").Scan(&count); err != nil || count != 1 {
			t.Fatal("night completion evidence was duplicated", count, err)
		}
		var payload, hash string
		if err = db.QueryRow("SELECT payload_json,event_hash FROM runtime_events WHERE event_type='paper.portfolio_night_session_observed'").Scan(&payload, &hash); err != nil {
			t.Fatal(err)
		}
		return payload, hash
	}
	var firstPayload, firstHash, firstResultSHA string
	var firstRevision uint64
	for _, minute := range []int{55, 56} {
		f.clock(4, minute)
		closed, err := closePortfolioSessionWithBroker(context.Background(), f.config, f.factory)
		if err != nil {
			t.Fatal("real close-session failed", err)
		}
		raw, err := json.Marshal(closed)
		if err != nil {
			t.Fatal(err)
		}
		sum := sha256.Sum256(raw)
		resultSHA := hex.EncodeToString(sum[:])
		observed, err := runPortfolioReviewCommand(context.Background(), portfolioReviewCommandConfig{Action: "observe-night-session", RepositoryRoot: f.root, DBPath: f.config.DBPath, ProgramPath: f.config.ProgramContextPath, TradingDate: f.config.TradingDate, ResultSHA: resultSHA, Now: func() time.Time { return f.at }})
		if err != nil || observed["status"] != "night_session_observed" || observed["first_close_evidence_retained"] != true || observed["current_ledger_revision"] != closed["ledger_revision"] {
			t.Fatalf("legitimate 04:%02d timer became an observation failure: %v %v", minute, observed, err)
		}
		payload, hash := readEvidence()
		var event struct {
			Observation struct {
				LedgerRevision uint64    `json:"ledger_revision"`
				ResultSHA      string    `json:"result_sha256"`
				CompletedAt    time.Time `json:"completed_at"`
			} `json:"observation"`
		}
		if json.Unmarshal([]byte(payload), &event) != nil {
			t.Fatal("invalid stored observation")
		}
		if minute == 55 {
			firstPayload, firstHash, firstResultSHA, firstRevision = payload, hash, resultSHA, event.Observation.LedgerRevision
		} else if payload != firstPayload || hash != firstHash || event.Observation.ResultSHA != firstResultSHA || event.Observation.CompletedAt.Minute() != 55 || event.Observation.LedgerRevision != firstRevision || f.ledger(t).Revision <= firstRevision || resultSHA == firstResultSHA {
			t.Fatal("retry rewrote the first close or did not exercise a fresh reconciliation")
		}
	}
	if f.submissions() != 0 {
		t.Fatal("flat finalize retry created an order")
	}
}
