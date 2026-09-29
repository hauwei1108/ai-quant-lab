package agentpaper

// DailyReviewPlan is observation only. It never participates in selection,
// signal evaluation, Risk, or Broker authorization.
type DailyReviewPlan struct {
	SchemaVersion int                `json:"daily_review_plan_schema_version"`
	Source        string             `json:"source"`
	Checks        []DailyReviewCheck `json:"checks"`
}

type DailyReviewCheck struct {
	Code     string `json:"code"`
	Question string `json:"question"`
}

func BuildDailyReviewPlan(proposal DailyProposal, decision Decision) DailyReviewPlan {
	if proposal.Phase != PhasePremarket {
		return DailyReviewPlan{}
	}
	plan := DailyReviewPlan{SchemaVersion: 1, Source: "accepted_decision"}
	if proposal.Action == "select" {
		plan.Checks = append(plan.Checks, DailyReviewCheck{Code: "market_regime_verified", Question: "盤前市場狀態是否通過相同資料的確定性核對？"})
		if decision.Action == ActionEnter {
			plan.Checks = append(plan.Checks, DailyReviewCheck{Code: "net_pnl_nonnegative", Question: "同一精確委託週期的成本後結果是否為非負，負結果是否需要跨日研究？"})
		} else {
			plan.Checks = append(plan.Checks, DailyReviewCheck{Code: "cash_no_fill", Question: "選擇後沒有有效訊號，當日是否確實維持零成交？"})
		}
	} else {
		plan.Checks = []DailyReviewCheck{{Code: "cash_no_fill", Question: "選擇 cash 後，當日是否確實沒有成交？"}}
	}
	return plan
}
