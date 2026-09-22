package opsruntime

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

func TestPortfolioLedgerPersistsAndFencesConcurrentWriters(t *testing.T) {
	store, now := dailyStoreFixture(t)
	ctx := context.Background()
	initial := multidaypaper.Ledger{RealizedPNLTWD: -100, StoppedAtByStrategy: map[string]time.Time{"multi@1": now}}
	first, err := store.RecordPortfolioLedger(ctx, PortfolioLedgerUpdate{ReleaseID: "daily-release", InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: testSHA256, At: now})
	if err != nil || first.Revision != 1 {
		t.Fatalf("initial ledger failed: %+v %v", first, err)
	}
	closedAt := time.Date(2026, 9, 10, 13, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	request := PortfolioLedgerUpdate{ReleaseID: "daily-release", ExpectedRevision: 1, TradingDate: "2026-09-10", SessionClosedAt: closedAt, Reason: "completed_trading_date", SourceSHA256: testSHA256, At: closedAt}
	results := make(chan error, 2)
	var group sync.WaitGroup
	for range 2 {
		group.Add(1)
		go func() { defer group.Done(); _, err := store.RecordPortfolioLedger(ctx, request); results <- err }()
	}
	group.Wait()
	close(results)
	succeeded, conflicted := 0, 0
	for err := range results {
		if err == nil {
			succeeded++
		} else if errors.Is(err, ErrConflict) {
			conflicted++
		} else {
			t.Fatal(err)
		}
	}
	if succeeded != 1 || conflicted != 1 {
		t.Fatalf("concurrent writes were not fenced: %d %d", succeeded, conflicted)
	}
	actual, found, err := store.PortfolioLedger(ctx)
	if err != nil || !found || actual.Revision != 2 || actual.State.RealizedPNLTWD != -100 || !actual.State.StoppedAtByStrategy["multi@1"].Equal(now) {
		t.Fatalf("ledger projection differs: %+v %v", actual, err)
	}
	var count int
	if err := store.db.QueryRow("SELECT count(*) FROM runtime_events WHERE event_type=?", portfolioLedgerEvent).Scan(&count); err != nil || count != 2 {
		t.Fatal("portfolio transitions were overwritten or duplicated")
	}
	request.ReleaseID, request.ExpectedRevision = "unknown-release", 2
	_, err = store.RecordPortfolioLedger(ctx, request)
	if err == nil {
		t.Fatal("ledger mutation without a Paper release was accepted")
	}
}

func TestPortfolioTransitionCannotReplaceLedgerThroughAReset(t *testing.T) {
	at := time.Date(2026, 9, 16, 4, 0, 0, 0, time.UTC)
	previous := multidaypaper.Ledger{RealizedPNLTWD: -5432, StoppedAtByStrategy: map[string]time.Time{"multi@1": at.Add(-time.Hour), "other@1": at.Add(-time.Hour)}}
	empty := multidaypaper.Ledger{}
	request := PortfolioLedgerUpdate{Reason: "completed_trend_reset", ResetStrategyID: "multi", ResetStrategyVersion: "1", ResetObservedAt: at, At: at, InitialState: &empty}
	if _, err := applyPortfolioTransition(previous, request); err == nil {
		t.Fatal("reset accepted a replacement initial state")
	}
	request.InitialState = nil
	updated, err := applyPortfolioTransition(previous, request)
	if err != nil || updated.RealizedPNLTWD != -5432 || !updated.StoppedAtByStrategy["multi@1"].IsZero() || updated.StoppedAtByStrategy["other@1"].IsZero() || previous.StoppedAtByStrategy["multi@1"].IsZero() {
		t.Fatal("reset altered unrelated ledger facts", updated, err)
	}
}

func TestPortfolioInitializationCannotInventAccountHighWater(t *testing.T) {
	initial := multidaypaper.Ledger{AccountHighWaterTWD: 240000}
	request := PortfolioLedgerUpdate{Reason: "initial_reconciliation", InitialState: &initial}
	if _, err := applyPortfolioTransition(multidaypaper.Ledger{}, request); err == nil {
		t.Fatal("initial state invented account high water without a verified snapshot transition")
	}
}

func TestPortfolioResetCannotUsePreStopOrFutureObservation(t *testing.T) {
	store, now := dailyStoreFixture(t)
	initial := multidaypaper.Ledger{StoppedAtByStrategy: map[string]time.Time{"multi@1": now}}
	_, err := store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: testSHA256, At: now})
	if err != nil {
		t.Fatal(err)
	}
	request := PortfolioLedgerUpdate{ReleaseID: "daily-release", ExpectedRevision: 1, Reason: "completed_trend_reset", ResetStrategyID: "multi", ResetStrategyVersion: "1", ResetObservedAt: now.Add(-time.Hour), SourceSHA256: testSHA256, At: now}
	updated, err := store.RecordPortfolioLedger(context.Background(), request)
	if err != nil || !updated.State.StoppedAtByStrategy["multi@1"].Equal(now) {
		t.Fatal("old reset cleared a newer stop", err)
	}
	request.ExpectedRevision, request.ResetObservedAt = 2, now.Add(time.Hour)
	if _, err := store.RecordPortfolioLedger(context.Background(), request); err == nil {
		t.Fatal("future reset evidence was accepted")
	}
}

func TestPortfolioLedgerAppendsVerifiedAccountHighWater(t *testing.T) {
	store, now := dailyStoreFixture(t)
	initial := multidaypaper.Ledger{}
	first, err := store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", InitialState: &initial, Reason: "initial_reconciliation", SourceSHA256: testSHA256, At: now})
	if err != nil {
		t.Fatal(err)
	}
	snapshot := multidaypaper.AccountSnapshot{SnapshotID: "broker-account-peak", CapturedAt: now, VerifiedEquityTWD: 240000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	updated, err := store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", ExpectedRevision: first.Revision, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: now, Account: &snapshot})
	if err != nil || updated.State.AccountHighWaterTWD != 240000 {
		t.Fatalf("account high water was not appended: %+v err=%v", updated, err)
	}
	snapshot.SnapshotID = "broker-account-lower"
	snapshot.VerifiedEquityTWD = 210000
	snapshot.CapturedAt = now.Add(time.Minute)
	updated, err = store.RecordPortfolioLedger(context.Background(), PortfolioLedgerUpdate{ReleaseID: "daily-release", ExpectedRevision: updated.Revision, Reason: "verified_account_snapshot", SourceSHA256: testSHA256, At: snapshot.CapturedAt, Account: &snapshot})
	if err != nil || updated.State.AccountHighWaterTWD != 240000 {
		t.Fatalf("lower equity replaced the historical peak: %+v err=%v", updated, err)
	}
}
