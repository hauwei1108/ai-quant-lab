package agentpaper

import "testing"

func TestThreeConsecutiveTradingDaysWithFillAutoPause(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-13", "2026-08-14", "2026-08-17"},
		[]DayResult{
			{TradingDate: "2026-08-13", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
			{TradingDate: "2026-08-14", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true, FillCount: 2},
			{TradingDate: "2026-08-17", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
		},
	)
	if !progress.AutoPause || progress.ConsecutiveDays != 3 || !progress.HasFill {
		t.Fatalf("three safe trading days with a fill should auto-pause: %+v", progress)
	}
}

func TestThreeCashOnlyDaysDoNotComplete(t *testing.T) {
	progress := EvaluateProgress(
		[]string{"2026-08-13", "2026-08-14", "2026-08-17"},
		[]DayResult{
			{TradingDate: "2026-08-13", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
			{TradingDate: "2026-08-14", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
			{TradingDate: "2026-08-17", IntradayRechecked: true, EndOfDayFlat: true, Reconciled: true},
		},
	)
	if progress.AutoPause || progress.HasFill {
		t.Fatalf("cash-only observation must remain active: %+v", progress)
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
	if progress.AutoPause || progress.ConsecutiveDays != 1 {
		t.Fatalf("unsafe day must break the streak: %+v", progress)
	}
}
