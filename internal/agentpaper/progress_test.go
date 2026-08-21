package agentpaper

import "testing"

func TestSafeTradingDayWithFillKeepsDailyPaperAvailable(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-21"},
		[]DayResult{
			{TradingDate: "2026-08-21", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2},
		},
	)
	if progress.ConsecutiveDays != 1 || !progress.HasFill {
		t.Fatalf("a safe daily Paper result should remain complete without requiring a new activation: %+v", progress)
	}
}

func TestSafeCashOnlyDayCountsAsDailyCompletion(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-21"},
		[]DayResult{
			{TradingDate: "2026-08-21", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
		},
	)
	if progress.HasFill || progress.ConsecutiveDays != 1 {
		t.Fatalf("a cash-only day is a normal completed daily observation: %+v", progress)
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
	if progress.ConsecutiveDays != 1 {
		t.Fatalf("unsafe day must break the streak while a later safe day can complete normally: %+v", progress)
	}
}
