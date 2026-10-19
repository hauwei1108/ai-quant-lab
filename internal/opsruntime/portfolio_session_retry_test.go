package opsruntime

import (
	"context"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func TestNightSessionRetryRetainsFirstProofOnlyAcrossFlatReconciliation(t *testing.T) {
	for _, mode := range []string{"reconcile", "program_changed", "same_revision_different_hash", "invalidated", "other_transition"} {
		t.Run(mode, func(t *testing.T) {
			store, q, _, _ := portfolioObservationFixture(t)
			ctx := context.Background()
			at := time.Date(2026, 9, 11, 4, 55, 0, 0, q.Now.Location())
			original := PortfolioNightSessionObservation{TradingDate: q.TradingDate, ReleaseID: q.Binding.ReleaseID, ProgramSHA256: q.Binding.ProgramSHA256, LedgerRevision: 1, ResultSHA256: testSHA256, CompletedAt: at}
			if err := store.RecordPortfolioNightSession(ctx, original); err != nil {
				t.Fatal(err)
			}
			var before, hash string
			if err := store.db.QueryRowContext(ctx, `SELECT payload_json,event_hash FROM runtime_events WHERE event_type=?`, portfolioNightSessionEvent).Scan(&before, &hash); err != nil {
				t.Fatal(err)
			}
			current := original
			current.CompletedAt = at.Add(time.Minute)
			current.ResultSHA256 = strings.Repeat("b", 64)
			if mode != "same_revision_different_hash" {
				update := PortfolioLedgerUpdate{ReleaseID: q.Binding.ReleaseID, CycleID: "agent-paper-20260911", ExpectedRevision: 1, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: current.CompletedAt, Account: &multidaypaper.AccountSnapshot{SnapshotID: "retry-flat", CapturedAt: current.CompletedAt, VerifiedEquityTWD: 250000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}}
				if mode == "other_transition" {
					update.Reason = "completed_trading_date"
					update.Account = nil
					update.TradingDate = q.TradingDate
					update.SessionClosedAt = time.Date(2026, 9, 11, 13, 45, 0, 0, at.Location())
					update.At = at.Add(10 * time.Hour)
					current.CompletedAt = update.At
				}
				ledger, err := store.RecordPortfolioLedger(ctx, update)
				if err != nil {
					t.Fatal(err)
				}
				current.LedgerRevision = ledger.Revision
			}
			if mode == "program_changed" {
				current.ProgramSHA256 = strings.Repeat("c", 64)
			}
			if mode == "invalidated" {
				if err := store.InvalidatePortfolioReviewSource(ctx, hash, "session_result_invalid", at.Add(time.Second)); err != nil {
					t.Fatal(err)
				}
			}
			err := store.RecordPortfolioNightSession(ctx, current)
			if (err == nil) != (mode == "reconcile") {
				t.Fatalf("mode=%s error=%v", mode, err)
			}
			var after string
			var count int
			if err = store.db.QueryRowContext(ctx, `SELECT payload_json FROM runtime_events WHERE event_type=?`, portfolioNightSessionEvent).Scan(&after); err != nil {
				t.Fatal(err)
			}
			if err = store.db.QueryRowContext(ctx, `SELECT count(*) FROM runtime_events WHERE event_type=?`, portfolioNightSessionEvent).Scan(&count); err != nil {
				t.Fatal(err)
			}
			if after != before || count != 1 {
				t.Fatal("retry changed immutable first closing proof")
			}
		})
	}
}
