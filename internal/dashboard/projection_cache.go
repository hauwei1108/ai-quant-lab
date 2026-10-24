package dashboard

// eventProjection is what the projections read from a Runtime row's payload,
// prepared once when the row is read. projectionCache belongs to one request:
// its per-date projections are never reused by a later request, which
// projects from its own verified generation.
type eventProjection struct {
	belongsDate   string
	selectionDate string
	historyDates  []string
	profitLoss    *brokerProfitLossObservation
}

type projectionCache struct {
	dates []string
	days  map[string]dashboardData
	// trades, ledger, nonPortfolio and trial memoize the request's trade rows,
	// its projection of the ledger fold's trips, its non-Portfolio evidence by
	// day and its Trial context read.
	trades       []HistoricalTrade
	tradesReady  bool
	ledger       *ledgerView
	nonPortfolio map[string]bool
	trial        *trialContextState
}

func prepareEventProjection(event runtimeEvent) *eventProjection {
	projection := &eventProjection{
		selectionDate: dailySelectionEventDate(event),
		historyDates:  runtimeEventDates(event),
	}
	if observation, ok := brokerProfitLossFromEvent(event); ok {
		projection.profitLoss = &observation
		projection.belongsDate = observation.tradingDate
	} else if projection.selectionDate != "" {
		projection.belongsDate = projection.selectionDate
	} else if !event.createdAt.IsZero() {
		projection.belongsDate = event.createdAt.In(taipei).Format("2006-01-02")
	}
	return projection
}

func (s evidenceSnapshot) canceled() bool {
	return s.ctx != nil && s.ctx.Err() != nil
}
