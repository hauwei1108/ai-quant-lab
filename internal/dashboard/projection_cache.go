package dashboard

import (
	"context"
	"iter"
)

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
	index *evidenceIndex
}

// evidenceIndex groups one acquisition's Evidence by date once, so a per-date
// projection reads only the rows that can affect that date. Each list keeps the
// acquisition (sequence) order of the rows it names.
type evidenceIndex struct {
	runtimeByDate    map[string][]int
	operationsByDate map[string][]int
	selectionByDate  map[string][]int
	regimeAudits     []int
	portfolio        *portfolioProjection
}

func (s evidenceSnapshot) evidenceIndex() *evidenceIndex {
	if s.cache != nil && s.cache.index != nil {
		return s.cache.index
	}
	ctx := s.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	index := &evidenceIndex{runtimeByDate: map[string][]int{}, operationsByDate: map[string][]int{}, selectionByDate: map[string][]int{}}
	for position, event := range s.runtimeEvents {
		projection := event.projection
		if projection == nil {
			projection = prepareEventProjection(event)
		}
		if projection.belongsDate != "" {
			index.runtimeByDate[projection.belongsDate] = append(index.runtimeByDate[projection.belongsDate], position)
		}
		switch event.eventType {
		case dailyDecisionAcceptedEvent:
			index.selectionByDate[projection.selectionDate] = append(index.selectionByDate[projection.selectionDate], position)
		case dailyRegimeAuditEvent:
			index.regimeAudits = append(index.regimeAudits, position)
		}
	}
	for position, event := range s.operationEvents {
		date := operationEventDate(event)
		index.operationsByDate[date] = append(index.operationsByDate[date], position)
	}
	index.portfolio = buildPortfolioProjection(ctx, s.runtimeEvents)
	if s.cache != nil && !s.canceled() {
		s.cache.index = index
	}
	return index
}

// dayRuntimeEvents yields, in sequence order, the Runtime events that belong
// to date.
func (s evidenceSnapshot) dayRuntimeEvents(index *evidenceIndex, date string) iter.Seq[runtimeEvent] {
	return func(yield func(runtimeEvent) bool) {
		for _, position := range index.runtimeByDate[date] {
			if !yield(s.runtimeEvents[position]) {
				return
			}
		}
	}
}

// selectionEvents returns every accepted daily decision for date and every
// regime audit, in sequence order within each kind; dailySelection reads only
// these event types.
func (s evidenceSnapshot) selectionEvents(index *evidenceIndex, date string) []runtimeEvent {
	accepted := index.selectionByDate[date]
	result := make([]runtimeEvent, 0, len(accepted)+len(index.regimeAudits))
	for _, position := range accepted {
		result = append(result, s.runtimeEvents[position])
	}
	for _, position := range index.regimeAudits {
		result = append(result, s.runtimeEvents[position])
	}
	return result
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
