package dashboard

// These caches belong to one acquisition/request, never to Reader. A later
// request always reads and verifies fresh SQLite evidence. The original event
// bytes and hash chain remain authoritative.
type eventProjection struct {
	belongsDate   string
	selectionDate string
	historyDates  []string
	profitLoss    *brokerProfitLossObservation
}

type projectionCache struct {
	dates []string
	days  map[string]dashboardData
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
