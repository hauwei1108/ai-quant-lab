package dashboard

import (
	"context"
	"iter"
	"strings"
	"time"
)

// evidenceSource is the seam between a request's Evidence snapshot and where
// the Evidence is kept. The production source reads a verified generation
// (evidence_cache.go), which keeps no Portfolio ledger payloads and none of the
// high-volume Operation Log rows; it loads the rows a detailed day view needs
// on demand and checks them against the generation (evidence_ondemand.go).
// The projections in reader.go and history.go only see these methods, so a
// source holding every row (the test reference) projects the same Evidence to
// the same views.
type evidenceSource interface {
	// runtimeRows is the number of Runtime rows in the acquisition.
	runtimeRows() int64
	// addObservedDates reports the history dates of every Runtime and
	// Operation Log row; the caller validates them.
	addObservedDates(add func(string))
	// day is the summary of one date: enough for agent data, P&L, completion,
	// failure and position, but not for the timeline or the session views.
	day(date string) dayInputs
	// portfolio is the acquisition-wide Portfolio ledger fold.
	portfolio() *portfolioProjection
	// brokerReports is the latest broker profit-loss report per trading date.
	brokerReports() map[string]brokerProfitLossObservation
	// records are the Runtime rows other than Portfolio ledger events, in
	// sequence order, with their projection prepared (audits and reviews).
	records() []runtimeEvent
	// strategyIdentities is the strategy-identity accumulator, before
	// conflicts are normalized.
	strategyIdentities() map[string]strategyIdentity
	// cycleOperationDate is the greatest Operation Log history date of the
	// cycle ("" when none).
	cycleOperationDate(cycleID string) string
	// timelineStats is the number of timeline items of the date and the latest
	// of their times.
	timelineStats(date string) (int, time.Time)
	// ledger is the trusted Portfolio ledger fold (ledger_fold.go).
	ledger() *ledgerFold
	// ledgerCycle reports a cycle with Portfolio ledger rows, trusted or not.
	ledgerCycle(cycleID string) bool
	// dayResultDate is the trading date the cycle's latest agent day result
	// declares ("" when none).
	dayResultDate(cycleID string) string
	// sessionRows counts the paper-day.session Operation Log rows of a
	// trading_date value, accepted or not (a malformed row still shows a
	// session ran); known is false when the source does not hold the rows of
	// that date.
	sessionRows(date string) (rows int, known bool)
	// tailSequence is the last Runtime row's sequence (0 without rows).
	tailSequence() int64
}

// detailSource is a source that also loads a detailed day. Only the historical
// acquisition is one (generationSource): the daily acquisition serves
// /portfolio/positions, which reads summaries only.
type detailSource interface {
	evidenceSource
	// detail is the full day: every Operation Log row of the date and every
	// Runtime row with a timeline item on it. It may read the store and fails
	// when the rows it reads differ from the generation.
	detail(ctx context.Context, date string) (dayInputs, error)
}

// dayInputs is what one date's projection reads from the source.
type dayInputs struct {
	// belongs yields, in sequence order, at least every Runtime row whose
	// belongs date is the date.
	belongs iter.Seq[runtimeEvent]
	// selection holds the accepted daily decisions and the regime audits that
	// can match the date, in sequence order within each kind.
	selection []runtimeEvent
	// operations holds at least every Operation Log row that can affect agent
	// data (operationAffectsAgent); a detail holds every row of the date.
	operations []operationEvent
	runtime    runtimeDayAggregate
	operation  operationDayAggregate
	failures   operationFailureFold
	// detail is set only by detailSource.detail.
	detail *dayDetail
}

// dayDetail holds every row of one date the timeline and session views read.
type dayDetail struct {
	operations []operationEvent
	// timeline holds, in sequence order, every Runtime row with a timeline
	// item on the date (runtimeTimelineStage); other rows may be present.
	timeline []runtimeEvent
}

// runtimeDayAggregate folds every Runtime row that belongs to a date (the rows
// v1 latestCycleID and evidenceAsOf scanned), in sequence order.
type runtimeDayAggregate struct {
	// bestAt and bestCycle are the greatest (created_at, cycle_id) of the rows
	// with a cycle id.
	bestAt    time.Time
	bestCycle string
	// latest is the greatest created_at, the first row in sequence order that
	// has it (its instant and its location).
	latest time.Time
}

func (a *runtimeDayAggregate) add(event *runtimeEvent) {
	if event.cycleID != "" && !event.createdAt.Before(a.bestAt) && (event.createdAt.After(a.bestAt) || event.cycleID > a.bestCycle) {
		a.bestAt, a.bestCycle = event.createdAt, event.cycleID
	}
	if event.createdAt.After(a.latest) {
		a.latest = event.createdAt
	}
}

// operationDayAggregate folds a date's Operation Log rows the same way.
type operationDayAggregate struct {
	bestAt    time.Time
	bestCycle string
	latest    time.Time
}

func (a *operationDayAggregate) add(event *operationEvent) {
	if event.cycleID != "" && !event.at.Before(a.bestAt) && (event.at.After(a.bestAt) || event.cycleID > a.bestCycle) {
		a.bestAt, a.bestCycle = event.at, event.cycleID
	}
	if !event.replay && event.at.After(a.latest) {
		a.latest = event.at
	}
}

// operationFailureFold is the order-dependent part of executionFailure: for
// the Operation Log rows of one trading date (by the trading_date column), the
// latest row of every execution stage per cycle and the latest successful
// input capture per scope. Rows are folded in sequence order.
type operationFailureFold struct {
	latest         map[string]operationEvent
	captureSuccess map[string]time.Time
}

// add folds one row; it reports whether the fold changed. The kept row
// carries no details: the decision step does not read them.
func (f *operationFailureFold) add(event *operationEvent, date string) bool {
	if event.replay || event.tradingDate != date {
		return false
	}
	stage := event.stage
	if stage == "agent.decision" && stringValue(event.details, "phase") == "intraday" {
		// A proposal is not execution. Its absence remains visible in the
		// advisory/diagnostic views; the session result determines execution.
		return false
	}
	changed := false
	if stage == "paper-day.capture-input" && event.status == "succeeded" {
		key := captureScope(event.cycleID, event.tradingDate)
		if event.at.After(f.captureSuccess[key]) {
			if f.captureSuccess == nil {
				f.captureSuccess = map[string]time.Time{}
			}
			f.captureSuccess[key] = event.at
			changed = true
		}
	}
	if stage != "paper-day.capture-input" && stage != "paper-day.session" && stage != "paper-day.eod-safety" && stage != "agent.decision" && !strings.HasPrefix(stage, "paper-portfolio.") && !strings.HasPrefix(stage, "input.capture.") && !strings.HasPrefix(stage, "broker.") {
		return changed
	}
	key := event.cycleID + ":" + stage
	previous, exists := f.latest[key]
	if !exists || !event.at.Before(previous.at) {
		if f.latest == nil {
			f.latest = map[string]operationEvent{}
		}
		kept := *event
		kept.details = nil
		f.latest[key] = kept
		changed = true
	}
	return changed
}

// clone copies the fold's maps, so a builder can change its copy.
func (f operationFailureFold) clone() operationFailureFold {
	result := operationFailureFold{}
	if f.latest != nil {
		result.latest = make(map[string]operationEvent, len(f.latest))
		for key, value := range f.latest {
			result.latest[key] = value
		}
	}
	if f.captureSuccess != nil {
		result.captureSuccess = make(map[string]time.Time, len(f.captureSuccess))
		for key, value := range f.captureSuccess {
			result.captureSuccess[key] = value
		}
	}
	return result
}

// operationAffectsAgent reports whether an Operation Log row can change the
// agent data of its date (extractAgentDataFrom). It is conservative: every
// stage collectIntent or collectObservation names, and any row whose details
// carry a position. Other rows are inert there: collectIntent and
// collectObservation return without effect for them, and removing them keeps
// the stable (at, sequence) order of the rest.
func operationAffectsAgent(event *operationEvent) bool {
	if event.cycleID == "" {
		return false
	}
	if _, ok := event.details["position"]; ok {
		return true
	}
	switch event.stage {
	case "agent.decision", "order.intent", "order.exit_intent", "entry.result", "broker.exit_reconcile",
		"agent_entry_submitted", "agent_exit_submitted", "agent_pending_entry_cancelled",
		"agent_entry_reconciled", "agent_entry_fill_observed", "agent_exit_reconciled", "agent_entry_reduced_to_cash", "agent_end_of_day_safety_completed":
		return true
	}
	return strings.Contains(event.stage, "opening_observation")
}

// addStrategyUse is one step of the strategy-identity accumulator (v1
// strategyIdentities): a cycle keeps one strategy id and version until a
// different one appears, which makes it a conflict for good.
func addStrategyUse(result map[string]strategyIdentity, cycleID, id, version string, at time.Time) {
	if cycleID == "" || id == "" {
		return
	}
	identity := result[cycleID]
	if identity.id != nil && *identity.id != id {
		identity.conflict = true
		identity.id = nil
		identity.version = nil
	} else if !identity.conflict {
		identity.id = stringPtr(id)
		if version != "" {
			if identity.version != nil && *identity.version != version {
				identity.conflict = true
				identity.id = nil
				identity.version = nil
			} else {
				identity.version = stringPtr(version)
			}
		}
	}
	if !at.IsZero() && (identity.lastUsedAt == nil || at.After(*identity.lastUsedAt)) {
		value := at
		identity.lastUsedAt = &value
	}
	result[cycleID] = identity
}

// strategyContribution is one Runtime row's step of the accumulator.
type strategyContribution struct {
	cycleID, id, version string
	at                   time.Time
}

// runtimeStrategyContribution decodes the strategy identity a Runtime row
// contributes, exactly as v1 strategyIdentities did.
func runtimeStrategyContribution(event *runtimeEvent) (strategyContribution, bool) {
	var id, version string
	switch event.eventType {
	case "paper.agent_decision":
		var payload struct {
			Decision struct {
				StrategyID      string `json:"strategy_id"`
				StrategyVersion string `json:"strategy_version"`
			} `json:"decision"`
		}
		if !decodeJSON(event.payload, &payload) {
			return strategyContribution{}, false
		}
		id, version = payload.Decision.StrategyID, payload.Decision.StrategyVersion
	case "paper.agent_session.state":
		var payload struct {
			Details map[string]any `json:"details"`
		}
		if !decodeJSON(event.payload, &payload) {
			return strategyContribution{}, false
		}
		id, version = stringValue(payload.Details, "strategy_id"), stringValue(payload.Details, "strategy_version")
	default:
		return strategyContribution{}, false
	}
	if event.cycleID == "" || id == "" {
		return strategyContribution{}, false
	}
	return strategyContribution{cycleID: event.cycleID, id: id, version: version, at: event.createdAt}, true
}

// normalizeStrategyIdentities applies the accumulator's final step.
func normalizeStrategyIdentities(result map[string]strategyIdentity) map[string]strategyIdentity {
	for cycleID, identity := range result {
		if identity.conflict {
			result[cycleID] = strategyIdentity{conflict: true, lastUsedAt: identity.lastUsedAt}
		}
	}
	return result
}

// runtimeTimelineDates are the dates on which a Runtime row can have a
// timeline item: runtimeTimelineStage matches a row only on its belongs date,
// its selection date, its created_at date, its Portfolio cycle date or its
// audit trading date, and the last two are its history date.
func runtimeTimelineDates(event *runtimeEvent) []string {
	projection := event.projection
	if projection == nil {
		projection = prepareEventProjection(*event)
	}
	dates := make([]string, 0, 3)
	add := func(date string) {
		if date == "" {
			return
		}
		for _, existing := range dates {
			if existing == date {
				return
			}
		}
		dates = append(dates, date)
	}
	add(projection.belongsDate)
	add(projection.selectionDate)
	if !event.createdAt.IsZero() {
		add(event.createdAt.In(taipei).Format(time.DateOnly))
	}
	for _, date := range projection.historyDates {
		add(date)
	}
	return dates
}
