package agentpaper

type DayResult struct {
	TradingDate       string `json:"trading_date"`
	IntradayRechecked bool   `json:"intraday_rechecked"`
	EndOfDayFlat      bool   `json:"end_of_day_flat"`
	Reconciled        bool   `json:"reconciled"`
	FillCount         int    `json:"fill_count"`
}
