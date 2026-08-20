package agentpaper

import "testing"

func TestFirstSafeTradingDayWithFillAutoPauses(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-21"},
		[]DayResult{
			{TradingDate: "2026-08-21", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2},
		},
	)
	if !progress.AutoPause || progress.ConsecutiveDays != 1 || !progress.HasFill {
		t.Fatalf("the first safe trading day with a fill should auto-pause: %+v", progress)
	}
}

func TestFirstSafeCashOnlyDayAutoPausesWithoutCompletingFillGoal(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-21"},
		[]DayResult{
			{TradingDate: "2026-08-21", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
		},
	)
	if !progress.AutoPause || progress.HasFill || progress.ConsecutiveDays != 1 {
		t.Fatalf("cash-only observation must auto-pause but cannot satisfy the fill goal: %+v", progress)
	}
}

func TestUnsafeDayBreaksConsecutiveProgress(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-13", "2026-08-14", "2026-08-17"},
		[]DayResult{
			{TradingDate: "2026-08-13", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2},
			{TradingDate: "2026-08-14", IntradayRechecked: false, EndOfDayFlat: true, Reconciled: true},
			{TradingDate: "2026-08-17", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
		},
	)
	if !progress.AutoPause || progress.ConsecutiveDays != 1 {
		t.Fatalf("unsafe day must break the streak while the next safe day still auto-pauses: %+v", progress)
	}
}
