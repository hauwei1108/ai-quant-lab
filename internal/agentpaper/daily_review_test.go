package agentpaper

import "testing"

func TestDailyReviewPlanCapturesSelectedStrategyConditions(t *testing.T) {
	plan := BuildDailyReviewPlan(DailyProposal{Phase: PhasePremarket, Action: "select"}, Decision{Action: ActionEnter})
	if plan.SchemaVersion != 1 || len(plan.Checks) != 2 || plan.Checks[0].Code != "market_regime_verified" || plan.Checks[1].Code != "net_pnl_nonnegative" || plan.Source != "accepted_decision" {
		t.Fatalf("premarket checks were not captured: %+v", plan)
	}
	noSignal := BuildDailyReviewPlan(DailyProposal{Phase: PhasePremarket, Action: "select"}, Decision{Action: ActionCash})
	if len(noSignal.Checks) != 2 || noSignal.Checks[1].Code != "cash_no_fill" {
		t.Fatalf("selected strategy without a signal needs a cash check: %+v", noSignal)
	}
}

func TestDailyReviewPlanCoversCashWithoutInventingMarketView(t *testing.T) {
	plan := BuildDailyReviewPlan(DailyProposal{Phase: PhasePremarket, Action: "cash"}, Decision{Action: ActionCash})
	if len(plan.Checks) != 1 || plan.Checks[0].Code != "cash_no_fill" || plan.Source != "accepted_decision" {
		t.Fatalf("cash review plan is not bounded: %+v", plan)
	}
}
