package opsruntime

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

func acceptReviewDay(t *testing.T, store *Store, at time.Time, action agentpaper.Action, strategy string) {
	t.Helper()
	decision, accepted := dailyAcceptedFixture(t, at)
	decision.Action = action
	decision.Rationale = "frozen selection"
	if action == agentpaper.ActionEnter {
		decision.Strategy.ID, decision.Strategy.Version = strategy, "1.0.0"
	}
	accepted.DecisionBytes, _ = json.Marshal(decision)
	proposalAction := "cash"
	if strategy != "" {
		proposalAction = "select"
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: decision.TradingDate, Phase: agentpaper.PhasePremarket, Action: proposalAction, Rationale: "frozen selection"}
	if strategy != "" {
		proposal.StrategyID, proposal.StrategyVersion = strategy, "1.0.0"
	}
	accepted.ProposalBytes, _ = json.Marshal(proposal)
	accepted.ReviewPlan = agentpaper.BuildDailyReviewPlan(proposal, decision)
	if _, err := store.AcceptDailyDecision(context.Background(), "daily-release", decision, accepted, at); err != nil {
		t.Fatal(err)
	}
}

func recordExactReviewPNL(t *testing.T, store *Store, at time.Time, exitPrice float64) {
	t.Helper()
	day, cycleID := at.Format(time.DateOnly), "agent-paper-"+at.Format("20060102")
	gross := (exitPrice - 100) * 10
	details := map[string]any{
		"trading_date": day, "ledger_available": true, "ambiguous_cycle_tags": false,
		"simulation": true, "production_accessed": false, "read_only": true,
		"source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred",
		"fills": []map[string]any{
			{"client_order_id": cycleID + "-entry", "effect": "entry", "contract": "TMF202609", "side": "Buy", "quantity": 1, "fill_price_twd": 100.0, "filled_at": day + "T09:00:00+08:00"},
			{"client_order_id": cycleID + "-exit", "effect": "exit", "contract": "TMF202609", "side": "Sell", "quantity": 1, "fill_price_twd": exitPrice, "filled_at": day + "T13:43:00+08:00"},
		},
		"records":    []map[string]any{{"code": "TMF202609", "date": day, "direction": "Buy", "quantity": 1, "entry_price": 100.0, "cover_price": exitPrice, "gross_pnl_twd": gross, "net_pnl_twd": gross - 25}},
		"round_trip": map[string]any{"contract": "TMF202609", "side": "Buy", "quantity": 1, "entry_price_twd": 100.0, "exit_price_twd": exitPrice, "gross_pnl_twd": gross, "fees_twd": 10.0, "tax_twd": 15.0, "net_pnl_twd": gross - 25},
	}
	if err := store.RecordAgentPaperState(context.Background(), AgentPaperStateInput{ReleaseID: "daily-release", CycleID: cycleID, State: "broker_profit_loss_observed", At: at.Add(6 * time.Hour), Details: details}); err != nil {
		t.Fatal(err)
	}
}

func recordZeroReviewBrokerReport(t *testing.T, store *Store, at time.Time) {
	t.Helper()
	details := map[string]any{"trading_date": at.Format(time.DateOnly), "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []any{}, "records": []any{}, "round_trip": nil}
	if err := store.RecordAgentPaperState(context.Background(), AgentPaperStateInput{ReleaseID: "daily-release", CycleID: "agent-paper-" + at.Format("20060102"), State: "broker_profit_loss_observed", At: at.Add(6 * time.Hour), Details: details}); err != nil {
		t.Fatal(err)
	}
}

func recordReviewDayResult(t *testing.T, store *Store, at time.Time, fills int) {
	t.Helper()
	day := at.Format(time.DateOnly)
	if err := store.RecordAgentPaperDayResult(context.Background(), AgentPaperDayResultInput{ReleaseID: "daily-release", CycleID: "agent-paper-" + at.Format("20060102"), At: at.Add(6 * time.Hour), Result: agentpaper.DayResult{TradingDate: day, IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: fills}}); err != nil {
		t.Fatal(err)
	}
}

func recordReviewRegimeAudit(t *testing.T, store *Store, at time.Time, matched bool) {
	t.Helper()
	day := at.Format(time.DateOnly)
	accepted, found, err := store.AcceptedDailyDecision(context.Background(), day, agentpaper.PhasePremarket)
	if err != nil || !found {
		t.Fatalf("accepted proposal unavailable: %v", err)
	}
	observation := DailyRegimeShadowObservation{SchemaVersion: 1, Status: "observed", TradingDate: day, SourceProduct: "TX", SourceAsOf: at.AddDate(0, 0, -1).Format(time.DateOnly), SpecID: "tmf-daily-tx-source-two-dimensional", SpecVersion: "2.1.0", SpecSHA256: testSHA256, Direction: "Bull", Volatility: "Normal", EvidenceSHA256: testSHA256, ActiveRegimeObserved: true, ActiveDirection: "Bull", ActiveVolatility: "Normal", DirectionMatch: &matched, VolatilityMatch: &matched, SelectorEffect: "none", PaperEffect: "none", LiveEffect: "none"}
	raw, _ := json.Marshal(observation)
	if _, err := store.RecordDailyRegimeShadow(context.Background(), day, accepted.ProposalBytes, raw, at.Add(time.Minute)); err != nil {
		t.Fatal(err)
	}
}

func TestDailyResearchReviewCashIsCompleteAndIdempotent(t *testing.T) {
	store, at := dailyStoreFixture(t)
	acceptReviewDay(t, store, at, agentpaper.ActionCash, "")
	recordReviewDayResult(t, store, at, 0)
	recordZeroReviewBrokerReport(t, store, at)
	ctx := context.Background()
	reviewAt := at.Add(23*time.Hour + 45*time.Minute)
	first, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), reviewAt)
	if err != nil || first.Status != "complete" || len(first.Questions) != 0 || first.NotificationDue || len(first.Checks) != 1 || first.Checks[0].Outcome != "supported" {
		t.Fatalf("complete cash was not reviewed faithfully: %+v err=%v", first, err)
	}
	second, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), reviewAt.Add(time.Minute))
	if err != nil || second.ReviewID != first.ReviewID || second.Revision != 1 {
		t.Fatalf("retry did not reuse the immutable review: %+v err=%v", second, err)
	}
	var count int
	if err = store.db.QueryRow(`SELECT count(*) FROM runtime_events WHERE event_type=?`, dailyResearchReviewEvent).Scan(&count); err != nil || count != 1 {
		t.Fatalf("review event count=%d err=%v", count, err)
	}
}

func TestDailyResearchReviewTracksRepeatedQuestions(t *testing.T) {
	store, at := dailyStoreFixture(t)
	ctx := context.Background()
	for i := 0; i < 2; i++ {
		dayAt := at.AddDate(0, 0, i)
		acceptReviewDay(t, store, dayAt, agentpaper.ActionEnter, "tmf-strategy")
		recordReviewRegimeAudit(t, store, dayAt, true)
		recordReviewDayResult(t, store, dayAt, 2)
		recordExactReviewPNL(t, store, dayAt, 102)
		review, err := store.RunDailyResearchReview(ctx, dayAt.Format(time.DateOnly), dayAt.Add(23*time.Hour+45*time.Minute))
		if err != nil || len(review.Questions) != 1 || review.Questions[0].Code != "net_pnl_nonnegative" || review.NotificationDue != (i == 1) {
			t.Fatalf("recurrence day %d: %+v err=%v", i, review, err)
		}
	}
}

func TestDailyResearchReviewDoesNotCountMissingAsAdverseOutcome(t *testing.T) {
	store, at := dailyStoreFixture(t)
	ctx := context.Background()
	acceptReviewDay(t, store, at, agentpaper.ActionEnter, "tmf-strategy")
	recordReviewRegimeAudit(t, store, at, true)
	recordReviewDayResult(t, store, at, 2)
	missing, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || missing.Questions[0].Outcome != "unknown" || !missing.NotificationDue {
		t.Fatalf("first day's missing evidence not classified: %+v err=%v", missing, err)
	}
	next := at.AddDate(0, 0, 1)
	acceptReviewDay(t, store, next, agentpaper.ActionEnter, "tmf-strategy")
	recordReviewRegimeAudit(t, store, next, true)
	recordReviewDayResult(t, store, next, 2)
	recordExactReviewPNL(t, store, next, 102)
	adverse, err := store.RunDailyResearchReview(ctx, next.Format(time.DateOnly), next.Add(23*time.Hour))
	if err != nil || len(adverse.Questions) != 1 || adverse.Questions[0].Outcome != "questioned" || adverse.Questions[0].Occurrences != 1 || adverse.NotificationDue {
		t.Fatalf("missing and adverse outcomes were wrongly merged: %+v err=%v", adverse, err)
	}
}

func TestDailyResearchReviewMissingEvidenceIsExplicit(t *testing.T) {
	store, at := dailyStoreFixture(t)
	acceptReviewDay(t, store, at, agentpaper.ActionEnter, "tmf-strategy")
	review, err := store.RunDailyResearchReview(context.Background(), at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || review.Status != "partial" || !review.NotificationDue || len(review.MissingEvidence) == 0 {
		t.Fatalf("missing evidence was hidden: %+v err=%v", review, err)
	}
}

func TestDailyResearchReviewAppendsCorrectionWhenEvidenceArrives(t *testing.T) {
	store, at := dailyStoreFixture(t)
	ctx := context.Background()
	acceptReviewDay(t, store, at, agentpaper.ActionCash, "")
	first, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || first.Status != "partial" || !first.NotificationDue {
		t.Fatalf("missing result not recorded: %+v err=%v", first, err)
	}
	recordReviewDayResult(t, store, at, 0)
	recordZeroReviewBrokerReport(t, store, at)
	corrected, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), at.Add(24*time.Hour))
	if err != nil || corrected.Revision != 2 || corrected.SupersedesReviewID != first.ReviewID || len(corrected.Questions) != 0 || corrected.NotificationDue || corrected.Status != "complete" {
		t.Fatalf("correction did not append a new conclusion: %+v err=%v", corrected, err)
	}
}

func TestDailyResearchReviewDoesNotTrustUnreconciledFillCount(t *testing.T) {
	store, at := dailyStoreFixture(t)
	acceptReviewDay(t, store, at, agentpaper.ActionCash, "")
	if err := store.RecordAgentPaperDayResult(context.Background(), AgentPaperDayResultInput{ReleaseID: "daily-release", CycleID: "agent-paper-" + at.Format("20060102"), At: at.Add(6 * time.Hour), Result: agentpaper.DayResult{TradingDate: at.Format(time.DateOnly), FillCount: 0}}); err != nil {
		t.Fatal(err)
	}
	review, err := store.RunDailyResearchReview(context.Background(), at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || review.Status != "partial" || review.Checks[0].Outcome != "unknown" || review.CycleNetPNLTWD != nil {
		t.Fatalf("unreconciled result was treated as verified: %+v err=%v", review, err)
	}
}

func TestDailyResearchReviewLinksOnlyVerifiedCyclePNL(t *testing.T) {
	store, at := dailyStoreFixture(t)
	ctx := context.Background()
	acceptReviewDay(t, store, at, agentpaper.ActionEnter, "tmf-strategy")
	recordReviewRegimeAudit(t, store, at, true)
	recordReviewDayResult(t, store, at, 2)
	recordExactReviewPNL(t, store, at, 102)
	review, err := store.RunDailyResearchReview(ctx, at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || review.Status != "complete" || len(review.Questions) != 1 || review.Questions[0].Code != "net_pnl_nonnegative" || review.CycleNetPNLTWD == nil || *review.CycleNetPNLTWD != -5 || review.NotificationDue {
		t.Fatalf("verified adverse cycle outcome was not treated as a bounded question: %+v err=%v", review, err)
	}
}

func TestDailyResearchReviewRejectsBrokerFillContradiction(t *testing.T) {
	store, at := dailyStoreFixture(t)
	acceptReviewDay(t, store, at, agentpaper.ActionCash, "")
	recordReviewDayResult(t, store, at, 0)
	recordExactReviewPNL(t, store, at, 102)
	review, err := store.RunDailyResearchReview(context.Background(), at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || review.Status != "partial" || !review.NotificationDue || review.Checks[0].Outcome != "unknown" || review.CycleNetPNLTWD != nil {
		t.Fatalf("contradictory broker fills were treated as safe cash: %+v err=%v", review, err)
	}
}

func TestDailyResearchReviewDoesNotCallSharedAccountTradesCash(t *testing.T) {
	store, at := dailyStoreFixture(t)
	acceptReviewDay(t, store, at, agentpaper.ActionCash, "")
	recordReviewDayResult(t, store, at, 0)
	details := map[string]any{"trading_date": at.Format(time.DateOnly), "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []any{}, "records": []map[string]any{{"code": "TMF202609", "date": at.Format(time.DateOnly)}}, "round_trip": nil}
	if err := store.RecordAgentPaperState(context.Background(), AgentPaperStateInput{ReleaseID: "daily-release", CycleID: "agent-paper-" + at.Format("20060102"), State: "broker_profit_loss_observed", At: at.Add(6 * time.Hour), Details: details}); err != nil {
		t.Fatal(err)
	}
	review, err := store.RunDailyResearchReview(context.Background(), at.Format(time.DateOnly), at.Add(23*time.Hour))
	if err != nil || review.Status != "partial" || review.Checks[0].Outcome != "unknown" || !review.NotificationDue {
		t.Fatalf("shared-account trade was mislabeled as cash: %+v err=%v", review, err)
	}
}
