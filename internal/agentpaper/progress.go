package agentpaper

type DayResult struct {
	TradingDate       string `json:"trading_date"`
	IntradayRechecked bool   `json:"intraday_rechecked"`
	EndOfDayFlat      bool   `json:"end_of_day_flat"`
	Reconciled        bool   `json:"reconciled"`
	FillCount         int    `json:"fill_count"`
}

type Progress struct {
	ConsecutiveDays int  `json:"consecutive_days"`
	HasFill         bool `json:"has_fill"`
	AutoPause       bool `json:"auto_pause"`
}

// EvaluateProgress receives the authoritative ordered trading-date sequence.
// Weekends and holidays are therefore neither guessed nor counted.
func EvaluateProgress(tradingDates []string, results []DayResult) Progress {
	byDate := make(map[string]DayResult, len(results))
	for _, result := range results {
		byDate[result.TradingDate] = result
	}
	progress := Progress{}
	for _, tradingDate := range tradingDates {
		result, exists := byDate[tradingDate]
		if !exists || !result.IntradayRechecked || !result.EndOfDayFlat || !result.Reconciled {
			progress.ConsecutiveDays = 0
			progress.HasFill = false
			continue
		}
		progress.ConsecutiveDays++
		if result.FillCount > 0 {
			progress.HasFill = true
		}
	}
	// A human activation authorizes one official trading day only.  A cash-only
	// day does not satisfy the fill goal, but it must still pause so another day
	// cannot start without a fresh human activation.
	progress.AutoPause = progress.ConsecutiveDays >= 1
	return progress
}
