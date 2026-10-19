package opsruntime

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

func portfolioReviewFixture(t *testing.T) (*Store, time.Time, tradingcalendar.Calendar, PortfolioReviewBinding) {
	t.Helper()
	store, prior := dailyStoreFixture(t)
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	decision, accepted := dailyAcceptedFixture(t, prior)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: prior.Format(time.DateOnly), Phase: agentpaper.PhasePremarket, Action: "cash", Rationale: "safe cash"}
	accepted.ProposalBytes, _ = json.Marshal(proposal)
	accepted.ReviewPlan = agentpaper.BuildDailyReviewPlan(proposal, decision)
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, prior); err != nil {
		t.Fatal(err)
	}
	binding := PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"night@1": true, "multi@1": true}}
	return store, prior, calendar, binding
}

func recordReviewLedgerEvent(t *testing.T, store *Store, at time.Time, revision uint64, state multidaypaper.Ledger, reason string, transition PortfolioLedgerUpdate, cycleDay string) {
	recordReviewLedgerEventForRelease(t, store, at, revision, state, reason, transition, cycleDay, "daily-release")
}

func recordReviewLedgerEventForRelease(t *testing.T, store *Store, at time.Time, revision uint64, state multidaypaper.Ledger, reason string, transition PortfolioLedgerUpdate, cycleDay, releaseID string) {
	t.Helper()
	if state.Validate() != nil {
		t.Fatal("invalid test ledger", state.Validate())
	}
	tx, err := store.begin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	if err := store.recordEvent(context.Background(), tx, portfolioLedgerEvent, releaseID, "agent-paper-"+timeDateCompact(cycleDay), portfolioLedgerKey, map[string]any{"portfolio_ledger_schema_version": 1, "ledger": PortfolioLedger{Revision: revision, State: state}, "reason": reason, "source_sha256": testSHA256, "transition": transition}, at); err != nil {
		t.Fatal(err)
	}
	if err := tx.Commit(); err != nil {
		t.Fatal(err)
	}
}

func recordReviewCashEvidence(t *testing.T, store *Store, prior time.Time, revision uint64, state multidaypaper.Ledger) {
	t.Helper()
	day := prior.Format(time.DateOnly)
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, revision, state, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: day, SessionClosedAt: closed, At: closed}, day)
	nightDay := prior.AddDate(0, 0, 1).Format(time.DateOnly)
	if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: nightDay, SignalDate: day, ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "flat", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: nightDay, ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: revision, ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
		t.Fatal(err)
	}
}

func TestPortfolioDailyReviewCashAcrossDayAndNightIsIdempotent(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	recordReviewCashEvidence(t, store, prior, 1, multidaypaper.Ledger{})
	reviewAt := prior.Add(23*time.Hour + 45*time.Minute)
	first, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", reviewAt, calendar, binding)
	if err != nil || first.Status != "complete" || first.NotificationDue || len(first.Subjects) != 2 || first.Subjects[0].Result != "cash" || first.Subjects[1].Result != "cash" {
		t.Fatalf("cash review: %+v err=%v", first, err)
	}
	second, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", reviewAt.Add(time.Minute), calendar, binding)
	if err != nil || second.ReviewID != first.ReviewID || second.Revision != 1 {
		t.Fatalf("retry changed immutable review: %+v err=%v", second, err)
	}
	var count int
	if err := store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, dailyResearchReviewEvent).Scan(&count); err != nil || count != 1 {
		t.Fatalf("review count=%d err=%v", count, err)
	}
}

func TestPortfolioDailyReviewMissingNightEvidenceDoesNotClaimCash(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-10", SessionClosedAt: closed, At: closed}, "2026-09-10")
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
	if err != nil || review.Status != "partial" || !review.NotificationDue || review.Subjects[1].Result != "unknown" || len(review.MissingEvidence) == 0 {
		t.Fatalf("missing night evidence was hidden: %+v err=%v", review, err)
	}
}

func TestPortfolioDailyReviewStillRecordsPartialAfterActiveDayLosesProgram(t *testing.T) {
	store, prior, calendar, _ := portfolioReviewFixture(t)
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-10", SessionClosedAt: closed, At: closed}, "2026-09-10")
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, PortfolioReviewBinding{})
	if err != nil || review.Status != "partial" || !review.NotificationDue || review.Subjects[0].Result != "cash" || review.Subjects[1].Result == "cash" {
		t.Fatalf("active day was skipped after safety deactivation: %+v %v", review, err)
	}
}

func TestPortfolioDailyReviewAppendsCorrectionWhenNightEvidenceArrives(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-10", SessionClosedAt: closed, At: closed}, "2026-09-10")
	reviewAt := prior.Add(23*time.Hour + 45*time.Minute)
	first, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", reviewAt, calendar, binding)
	if err != nil || first.Status != "partial" {
		t.Fatalf("first review: %+v %v", first, err)
	}
	nightDay := "2026-09-11"
	if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: nightDay, SignalDate: "2026-09-10", ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "flat", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: nightDay, ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: 1, ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
		t.Fatal(err)
	}
	second, err := store.RunPortfolioDailyResearchReview(context.Background(), nightDay, "2026-09-10", reviewAt.Add(time.Minute), calendar, binding)
	if err != nil || second.Status != "complete" || second.Revision != 2 || second.SupersedesReviewID != first.ReviewID {
		t.Fatalf("append-only correction: %+v %v", second, err)
	}
}

func TestPortfolioDailyReviewAppendOnlySourceInvalidationCorrectsTheReport(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	recordReviewCashEvidence(t, store, prior, 1, multidaypaper.Ledger{})
	reviewAt := prior.Add(23*time.Hour + 45*time.Minute)
	first, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", reviewAt, calendar, binding)
	if err != nil || first.Status != "complete" {
		t.Fatalf("first: %+v %v", first, err)
	}
	var sourceHash string
	if err := store.db.QueryRow(`SELECT event_hash FROM runtime_events WHERE event_type=?`, portfolioNightSignalEvent).Scan(&sourceHash); err != nil {
		t.Fatal(err)
	}
	if err := store.InvalidatePortfolioReviewSource(context.Background(), sourceHash, "signal_source_invalid", reviewAt.Add(time.Minute)); err != nil {
		t.Fatal(err)
	}
	if err := store.InvalidatePortfolioReviewSource(context.Background(), sourceHash, "signal_source_invalid", reviewAt.Add(2*time.Minute)); err != nil {
		t.Fatal(err)
	}
	second, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", reviewAt.Add(2*time.Minute), calendar, binding)
	if err != nil || second.Status != "partial" || second.Subjects[1].Result == "cash" || second.Revision != 2 || second.SupersedesReviewID != first.ReviewID {
		t.Fatalf("invalid source was not corrected append-only: %+v %v", second, err)
	}
	var sources, invalidations int
	_ = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, portfolioNightSignalEvent).Scan(&sources)
	_ = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, portfolioReviewSourceInvalidatedEvent).Scan(&invalidations)
	if sources != 1 || invalidations != 1 {
		t.Fatalf("original or invalidation was overwritten: sources=%d invalidations=%d", sources, invalidations)
	}
}

func TestPortfolioDailyReviewMarksChangedProgramInsteadOfRelabelingOldEvidence(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	recordReviewCashEvidence(t, store, prior, 1, multidaypaper.Ledger{})
	binding.ReleaseID, binding.ProgramSHA256 = "next-release", strings.Repeat("d", 64)
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
	if err != nil || review.Status != "partial" || review.Subjects[1].Result == "cash" {
		t.Fatalf("old Portfolio evidence was relabeled as the new Program: %+v %v", review, err)
	}
	found := false
	for _, item := range review.MissingEvidence {
		found = found || item == "day_source_release_mismatch"
	}
	if !found {
		t.Fatalf("source release mismatch was not made explicit: %+v", review.MissingEvidence)
	}
}

func heldReviewPosition(prior time.Time) multidaypaper.FilledPosition {
	return multidaypaper.FilledPosition{Risk: multidaypaper.Position{PositionID: "multi-position", Lane: multidaypaper.MultiDayLane, StrategyID: "multi", StrategyVersion: "1", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 5000, OpenedAt: prior.AddDate(0, 0, -1), MaximumHoldingDays: 20, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}, OwnerTaskID: "multi-task", EntryCycleID: "agent-paper-20260909", EntryOrderID: "multi-entry", FillEvidenceSHA: strings.Repeat("a", 64), RuleSHA: strings.Repeat("b", 64), EntryPricePoints: 1000, StopPricePoints: 600, CostsTWD: 160}
}

func TestPortfolioDailyReviewHeldMultidayExitIsNotObserved(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	held := heldReviewPosition(prior)
	state := multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{held}}
	recordReviewCashEvidence(t, store, prior, 1, state)
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
	if err != nil || review.Status != "complete" || len(review.Subjects) != 3 || review.Subjects[2].Result != "not_observed" || review.Subjects[2].RealizedNetPNLTWD != nil || review.Subjects[2].Checks[0].Outcome != "not_observed" {
		t.Fatalf("held lot claimed a realized exit: %+v err=%v", review, err)
	}
}

func TestPortfolioDailyReviewAttributesClosedMultidayLot(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	held := heldReviewPosition(prior)
	state := multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{held}}
	recordReviewLedgerEvent(t, store, prior.Add(time.Hour), 1, state, "confirmed_open", PortfolioLedgerUpdate{Reason: "confirmed_open", At: prior.Add(time.Hour)}, "2026-09-10")
	closeAt := prior.Add(2 * time.Hour)
	close := multidaypaper.CloseConfirmation{Lane: multidaypaper.MultiDayLane, PositionID: held.Risk.PositionID, EntryOrderID: held.EntryOrderID, ExitPricePoints: 980, FilledAt: closeAt}
	recordReviewLedgerEvent(t, store, closeAt, 2, multidaypaper.Ledger{RealizedPNLTWD: -360}, "confirmed_close", PortfolioLedgerUpdate{Reason: "confirmed_close", Close: &close, At: closeAt}, "2026-09-10")
	recordReviewCashEvidence(t, store, prior, 3, multidaypaper.Ledger{RealizedPNLTWD: -360})
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
	if err != nil || len(review.Subjects) != 3 || review.Subjects[2].PositionID != "multi-position" || review.Subjects[2].ExchangeTradingDate != "2026-09-10" || review.Subjects[2].RealizedNetPNLTWD == nil || *review.Subjects[2].RealizedNetPNLTWD != -360 || review.Subjects[2].Checks[0].Outcome != "questioned" {
		t.Fatalf("closed lot was misattributed: %+v err=%v", review, err)
	}
}

func TestPortfolioDailyReviewAttributesNightCrossMidnightTrade(t *testing.T) {
	store, prior, calendar, binding := portfolioReviewFixture(t)
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-10", SessionClosedAt: closed, At: closed}, "2026-09-10")
	held := heldReviewPosition(prior)
	held.Risk.PositionID, held.Risk.Lane, held.Risk.StrategyID, held.Risk.OpenedAt, held.Risk.MaximumHoldingDays = "night-position", multidaypaper.DayLane, "night", prior.Add(7*time.Hour), 1
	held.Risk.PlannedLossTWD, held.StopPricePoints = 4000, 620
	held.EntryCycleID, held.EntryOrderID = "agent-paper-20260911", "night-entry"
	state := multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{held}}
	opened := prior.Add(7*time.Hour + time.Minute)
	recordReviewLedgerEvent(t, store, opened, 2, state, "confirmed_open", PortfolioLedgerUpdate{Reason: "confirmed_open", Open: reviewOpenConfirmation(held), At: opened}, "2026-09-11")
	closeAt := prior.Add(20*time.Hour + 50*time.Minute)
	close := multidaypaper.CloseConfirmation{Lane: multidaypaper.DayLane, PositionID: held.Risk.PositionID, EntryOrderID: held.EntryOrderID, ExitPricePoints: 1030, FilledAt: closeAt}
	recordReviewLedgerEvent(t, store, closeAt, 3, multidaypaper.Ledger{RealizedPNLTWD: 140}, "confirmed_close", PortfolioLedgerUpdate{Reason: "confirmed_close", Close: &close, At: closeAt}, "2026-09-11")
	if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: "2026-09-11", SignalDate: "2026-09-10", ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "long", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: "2026-09-11", ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: 3, ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
		t.Fatal(err)
	}
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
	if err != nil || review.Status != "complete" || review.Subjects[1].StrategyID != "night" || review.Subjects[1].RealizedNetPNLTWD == nil || *review.Subjects[1].RealizedNetPNLTWD != 140 || review.Subjects[1].Result != "realized" {
		t.Fatalf("night trade lost its identity or result: %+v err=%v", review, err)
	}
}

func TestPortfolioDailyReviewNeverAttributesAnotherNightLotToTheSignal(t *testing.T) {
	for _, variant := range []struct {
		name, ledgerRelease, ledgerStrategy, missing string
		unbound                                      bool
	}{
		{"other_strategy", "daily-release", "other", "night_lot_identity", false},
		{"other_release_without_program", "other-release", "night", "night_signal_ledger_release_mismatch", true},
	} {
		t.Run(variant.name, func(t *testing.T) {
			store, prior, calendar, binding := portfolioReviewFixture(t)
			if variant.unbound {
				binding = PortfolioReviewBinding{}
			} else {
				binding.Strategies["other@1"] = true
			}
			dayClose := prior.Add(5*time.Hour + 46*time.Minute)
			recordReviewLedgerEvent(t, store, dayClose, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-10", SessionClosedAt: dayClose, At: dayClose}, "2026-09-10")
			held := heldReviewPosition(prior)
			held.Risk.PositionID, held.Risk.Lane, held.Risk.StrategyID, held.Risk.OpenedAt, held.Risk.MaximumHoldingDays = "night-position", multidaypaper.DayLane, variant.ledgerStrategy, prior.Add(7*time.Hour), 1
			held.Risk.PlannedLossTWD, held.StopPricePoints = 4000, 620
			held.EntryCycleID, held.EntryOrderID = "agent-paper-20260911", "night-entry"
			opened := prior.Add(7*time.Hour + time.Minute)
			recordReviewLedgerEventForRelease(t, store, opened, 2, multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{held}}, "confirmed_open", PortfolioLedgerUpdate{Reason: "confirmed_open", Open: reviewOpenConfirmation(held), At: opened}, "2026-09-11", variant.ledgerRelease)
			closeAt := prior.Add(20*time.Hour + 50*time.Minute)
			close := multidaypaper.CloseConfirmation{Lane: multidaypaper.DayLane, PositionID: held.Risk.PositionID, EntryOrderID: held.EntryOrderID, ExitPricePoints: 1030, FilledAt: closeAt}
			recordReviewLedgerEventForRelease(t, store, closeAt, 3, multidaypaper.Ledger{RealizedPNLTWD: 140}, "confirmed_close", PortfolioLedgerUpdate{Reason: "confirmed_close", Close: &close, At: closeAt}, "2026-09-11", variant.ledgerRelease)
			if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: "2026-09-11", SignalDate: "2026-09-10", ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "long", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
				t.Fatal(err)
			}
			if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: "2026-09-11", ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: 3, ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
				t.Fatal(err)
			}
			review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", prior.Add(23*time.Hour+45*time.Minute), calendar, binding)
			if err != nil || review.Subjects[1].RealizedNetPNLTWD != nil || review.Subjects[1].Result == "realized" {
				t.Fatalf("other lot PNL was assigned to the signal: %+v %v", review, err)
			}
			found := false
			for _, item := range review.MissingEvidence {
				found = found || item == variant.missing
			}
			if !found {
				t.Fatalf("missing exact attribution conflict: %+v", review.MissingEvidence)
			}
		})
	}
}

func TestPortfolioDailyReviewFridayNightBelongsToMonday(t *testing.T) {
	store, _ := dailyStoreFixture(t)
	calendar, err := tradingcalendar.Load("../../rules/calendars/taifex-2026.json")
	if err != nil {
		t.Fatal(err)
	}
	friday := time.Date(2026, 9, 11, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	decision, accepted := dailyAcceptedFixture(t, friday)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: "2026-09-11", Phase: agentpaper.PhasePremarket, Action: "cash"}
	accepted.ProposalBytes, _ = json.Marshal(proposal)
	accepted.ReviewPlan = agentpaper.BuildDailyReviewPlan(proposal, decision)
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, friday); err != nil {
		t.Fatal(err)
	}
	closeAt := friday.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closeAt, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-09-11", SessionClosedAt: closeAt, At: closeAt}, "2026-09-11")
	binding := PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"night@1": true}}
	if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: "2026-09-14", SignalDate: "2026-09-11", ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "flat", SourceSHA256: testSHA256, ObservedAt: friday.Add(7 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: "2026-09-14", ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: 1, ResultSHA256: testSHA256, CompletedAt: friday.Add(20*time.Hour + 55*time.Minute)}); err != nil {
		t.Fatal(err)
	}
	monday := friday.AddDate(0, 0, 3).Add(-15 * time.Minute)
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-14", "2026-09-11", monday, calendar, binding)
	if err != nil || review.Status != "complete" || review.Subjects[1].ExchangeTradingDate != "2026-09-14" || review.Subjects[1].Result != "cash" {
		t.Fatalf("Friday night was assigned to the wrong exchange date: %+v %v", review, err)
	}
}

func TestPortfolioDailyReviewRepeatsOnlySameNightConditionAcrossReports(t *testing.T) {
	store, thursday, calendar, binding := portfolioReviewFixture(t)
	for index, prior := range []time.Time{thursday, thursday.AddDate(0, 0, 1)} {
		if index == 1 {
			decision, accepted := dailyAcceptedFixture(t, prior)
			proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: prior.Format(time.DateOnly), Phase: agentpaper.PhasePremarket, Action: "cash"}
			accepted.ProposalBytes, _ = json.Marshal(proposal)
			accepted.ReviewPlan = agentpaper.BuildDailyReviewPlan(proposal, decision)
			if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, prior); err != nil {
				t.Fatal(err)
			}
		}
		closed := prior.Add(5*time.Hour + 46*time.Minute)
		recordReviewLedgerEvent(t, store, closed, uint64(index+1), multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: prior.Format(time.DateOnly), SessionClosedAt: closed, At: closed}, prior.Format(time.DateOnly))
		reportDay := "2026-09-11"
		reviewAt := thursday.Add(23*time.Hour + 45*time.Minute)
		if index == 1 {
			reportDay = "2026-09-14"
			reviewAt = prior.AddDate(0, 0, 3).Add(-15 * time.Minute)
		}
		if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: reportDay, SignalDate: prior.Format(time.DateOnly), ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "long", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
			t.Fatal(err)
		}
		if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: reportDay, ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: uint64(index + 1), ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
			t.Fatal(err)
		}
		review, err := store.RunPortfolioDailyResearchReview(context.Background(), reportDay, prior.Format(time.DateOnly), reviewAt, calendar, binding)
		if err != nil || len(review.Questions) != 1 || review.Questions[0].Code != "night_signal_respected" || review.Questions[0].Occurrences != index+1 || review.NotificationDue != (index == 1) {
			t.Fatalf("repeat %d: %+v err=%v", index, review, err)
		}
	}
	var firstSignalHash string
	if err := store.db.QueryRow(`SELECT event_hash FROM runtime_events WHERE event_type=? AND schedule_id=?`, portfolioNightSignalEvent, portfolioNightSignalEvent+":2026-09-11").Scan(&firstSignalHash); err != nil {
		t.Fatal(err)
	}
	correctedAt := time.Date(2026, 9, 14, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	if err := store.InvalidatePortfolioReviewSource(context.Background(), firstSignalHash, "signal_source_invalid", correctedAt); err != nil {
		t.Fatal(err)
	}
	following, err := store.FollowingPortfolioReviewDates(context.Background(), "2026-09-11")
	if err != nil || len(following) != 1 || following[0] != "2026-09-14" {
		t.Fatalf("bounded correction dates: %v %v", following, err)
	}
	firstBinding, err := store.PortfolioReviewBindingForDate(context.Background(), "2026-09-11")
	if err != nil || firstBinding.ProgramSHA256 != testSHA256 || !firstBinding.Strategies["night@1"] {
		t.Fatalf("frozen review binding unavailable: %+v %v", firstBinding, err)
	}
	if _, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-11", "2026-09-10", correctedAt, calendar, firstBinding); err != nil {
		t.Fatal(err)
	}
	secondBinding, err := store.PortfolioReviewBindingForDate(context.Background(), "2026-09-14")
	if err != nil {
		t.Fatal(err)
	}
	corrected, err := store.RunPortfolioDailyResearchReview(context.Background(), "2026-09-14", "2026-09-11", correctedAt, calendar, secondBinding)
	if err != nil || corrected.Status != "complete" || corrected.NotificationDue || len(corrected.Questions) != 1 || corrected.Questions[0].Occurrences != 1 || corrected.Questions[0].Repeated {
		t.Fatalf("later recurrence stayed stale after source correction: %+v %v", corrected, err)
	}
}

func TestPortfolioDailyReviewUsesPriorYearDayOnFirstTradingDay(t *testing.T) {
	store, _ := dailyStoreFixture(t)
	calendar, err := tradingcalendar.Decode([]byte(`{"calendar_id":"taifex-futures-market-calendar","version":"test","year":2027,"market":"TAIFEX","known_through":"2027-12-31","scheduled_non_trading_dates":["2027-01-01"],"extraordinary_non_trading_dates":[],"sources":[],"runtime_policy":{"weekends_are_non_trading":true,"future_scheduled_dates_are_verified_as_of_known_through":true,"emergency_closure_monitoring_still_required":true,"unknown_year_effect":"fail_closed"}}`))
	if err != nil {
		t.Fatal(err)
	}
	prior := time.Date(2026, 12, 31, 8, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	decision, accepted := dailyAcceptedFixture(t, prior)
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: "2026-12-31", Phase: agentpaper.PhasePremarket, Action: "cash"}
	accepted.ProposalBytes, _ = json.Marshal(proposal)
	accepted.ReviewPlan = agentpaper.BuildDailyReviewPlan(proposal, decision)
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, prior); err != nil {
		t.Fatal(err)
	}
	closed := prior.Add(5*time.Hour + 46*time.Minute)
	recordReviewLedgerEvent(t, store, closed, 1, multidaypaper.Ledger{}, "completed_trading_date", PortfolioLedgerUpdate{Reason: "completed_trading_date", TradingDate: "2026-12-31", SessionClosedAt: closed, At: closed}, "2026-12-31")
	if err := store.RecordPortfolioNightSignal(context.Background(), PortfolioNightSignalObservation{TradingDate: "2027-01-04", SignalDate: "2026-12-31", ReleaseID: "daily-release", ProgramSHA256: testSHA256, StrategyID: "night", StrategyVersion: "1", RawSignal: "flat", SourceSHA256: testSHA256, ObservedAt: prior.Add(7 * time.Hour)}); err != nil {
		t.Fatal(err)
	}
	if err := store.RecordPortfolioNightSession(context.Background(), PortfolioNightSessionObservation{TradingDate: "2027-01-04", ReleaseID: "daily-release", ProgramSHA256: testSHA256, LedgerRevision: 1, ResultSHA256: testSHA256, CompletedAt: prior.Add(20*time.Hour + 55*time.Minute)}); err != nil {
		t.Fatal(err)
	}
	reviewAt := time.Date(2027, 1, 4, 7, 45, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	review, err := store.RunPortfolioDailyResearchReview(context.Background(), "2027-01-04", "2026-12-31", reviewAt, calendar, PortfolioReviewBinding{ReleaseID: "daily-release", ProgramSHA256: testSHA256, Strategies: map[string]bool{"night@1": true}})
	if err != nil || review.Status != "complete" || review.DayTradingDate != "2026-12-31" || review.NightTradingDate != "2027-01-04" {
		t.Fatalf("cross-year daily review failed: %+v %v", review, err)
	}
}

// Actual confirmed-open input carries identity in Request; Risk is bound only
// into the resulting ledger. A fixture with Fill.Risk hid the old reader bug.
func reviewOpenConfirmation(held multidaypaper.FilledPosition) *PortfolioOpenConfirmation {
	input := &PortfolioOpenConfirmation{Request: multidaypaper.OpenRequest{PositionID: held.Risk.PositionID, Lane: held.Risk.Lane}, Fill: held}
	input.Fill.Risk = multidaypaper.Position{}
	return input
}
