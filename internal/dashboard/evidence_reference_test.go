package dashboard

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"
)

// The reference acquisition is the Dashboard's v1 Evidence path: every request
// reads every Runtime row and verifies the whole chain, reads the whole
// Operation Log (or the daily rows), and projects from the full lists. It
// lives only in tests, as the oracle the generation-backed acquisition must
// equal byte for byte: a Reader with referenceEvidence set serves every route
// through the same route code from the full lists.

// readRuntimeEvents is v1's full Runtime read.
func readRuntimeEvents(ctx context.Context, db queryer) ([]runtimeEvent, bool, []string, error) {
	rows, err := db.QueryContext(ctx, `SELECT `+runtimeEventColumns+` FROM runtime_events ORDER BY event_sequence`)
	if err != nil {
		return nil, false, nil, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	events := []runtimeEvent{}
	warnings := []string{}
	for rows.Next() {
		event, timestampValid, scanErr := scanRuntimeEvent(rows)
		if scanErr != nil {
			return nil, false, warnings, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
		}
		if !timestampValid {
			warnings = appendUnique(warnings, "runtime_event_timestamp_invalid")
		}
		events = append(events, event)
	}
	if err = rows.Err(); err != nil {
		return nil, false, warnings, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
	}
	valid := verifyRuntimeEventChain(ctx, events)
	if err := ctx.Err(); err != nil {
		return nil, false, nil, err
	}
	if !valid {
		warnings = appendUnique(warnings, "runtime_event_chain_invalid")
	}
	return events, valid, warnings, nil
}

// verifyRuntimeEventChain verifies a whole chain read in sequence order. It
// reports false for an incomplete (canceled) verification; callers check ctx.
func verifyRuntimeEventChain(ctx context.Context, events []runtimeEvent) bool {
	position := 0
	state, err := verifyFrom(ctx, newChainState(), newCanonicalDigester(), func() (*runtimeEvent, bool, error) {
		if position == len(events) {
			return nil, false, nil
		}
		position++
		return &events[position-1], true, nil
	})
	return err == nil && state.valid
}

// verifyFrom continues the verification in state with the rows next yields,
// in sequence order, until next reports no more rows. A context or read error
// returns err: the verification is then incomplete, never "invalid".
func verifyFrom(ctx context.Context, state chainState, digester *canonicalDigester, next func() (*runtimeEvent, bool, error)) (chainState, error) {
	for {
		if err := ctx.Err(); err != nil {
			return state, err
		}
		event, ok, err := next()
		if err != nil {
			return state, err
		}
		if !ok {
			return state, nil
		}
		state.add(digester, event)
	}
}

func readOperationEvents(ctx context.Context, path string, mode Mode, date string) operationRead {
	return readOperationEventsQuery(ctx, path, mode, date)
}

func readAllOperationEvents(ctx context.Context, path string, mode Mode) operationRead {
	return readOperationEventsQuery(ctx, path, mode, "")
}

func readOperationEventsQuery(ctx context.Context, path string, mode Mode, date string) operationRead {
	if strings.TrimSpace(path) == "" {
		return operationRead{warnings: []string{}}
	}
	db, err := openReadOnly(ctx, path)
	if err != nil {
		return operationRead{warnings: []string{"operation_log_unavailable"}}
	}
	defer db.Close()
	return readOperationEventsFrom(ctx, db, mode, date)
}

// latestBrokerProfitLoss is v1's per-request scan for the latest broker
// report of every trading date.
func latestBrokerProfitLoss(events []runtimeEvent) map[string]brokerProfitLossObservation {
	result := map[string]brokerProfitLossObservation{}
	for _, event := range events {
		observation, ok := brokerProfitLossFromEvent(event)
		if !ok {
			continue
		}
		prior, found := result[observation.tradingDate]
		if !found || observation.sequence > prior.sequence || observation.sequence == prior.sequence && observation.at.After(prior.at) {
			result[observation.tradingDate] = observation
		}
	}
	return result
}

func extractAgentData(ctx context.Context, events []runtimeEvent, operations []operationEvent, date string) agentData {
	return extractAgentDataFrom(ctx, slices.Values(events), operations, date, buildPortfolioProjection(ctx, events), false)
}

// buildPortfolioProjection is the daily Portfolio projection of the trusted
// ledger rows among events, without the hash chain (in-memory fixtures).
func buildPortfolioProjection(ctx context.Context, events []runtimeEvent) *portfolioProjection {
	projection, _ := buildLedgerEvidence(ctx, events, false)
	return projection
}

// buildLedgerEvidence folds every row in one pass, as a generation does row by
// row: the ledger fold replays every Portfolio ledger row (cut at the first
// hash-chain break when verifyChain is set) and only its trusted rows reach
// the daily Portfolio projection.
func buildLedgerEvidence(ctx context.Context, events []runtimeEvent, verifyChain bool) (*portfolioProjection, *ledgerFold) {
	owner := nextBuilderStamp()
	portfolio := newPortfolioProjectionBuilder(nil, owner)
	fold := newLedgerFoldBuilder(nil, owner)
	chain := newChainState()
	digester := newCanonicalDigester()
	for position := range events {
		if ctx.Err() != nil {
			return &portfolioProjection{canceled: true, days: map[string]*portfolioDaySeed{}}, emptyLedgerFold()
		}
		event := &events[position]
		if verifyChain {
			chain.add(digester, event)
			if !chain.valid {
				fold.cutChain(chain.firstInvalidSeq)
			}
		}
		if event.eventType != portfolioLedgerEventType {
			continue
		}
		payload, decoded := decodePortfolioLedgerPayload(event)
		if fold.add(event, payload, decoded) {
			portfolio.addEntry(event, portfolioLedgerEntry{event: event, date: portfolioCycleDate(event.cycleID), payload: payload})
		}
	}
	return portfolio.projection(), fold.publish()
}

func nullableString(value string) any {
	if value == "" {
		return nil
	}
	return value
}

func encodeJSONWithoutHTML(value any) []byte {
	var buffer bytes.Buffer
	encoder := json.NewEncoder(&buffer)
	encoder.SetEscapeHTML(false)
	_ = encoder.Encode(value)
	return bytes.TrimSuffix(buffer.Bytes(), []byte("\n"))
}

// referenceSource holds every row of an acquisition: all Runtime rows with
// their projection and payload, and every accepted Operation Log row of the
// acquisition (the whole log, or the daily rows).
type referenceSource struct {
	events     []runtimeEvent
	operations []operationEvent
	// operationDate is the trading_date of a daily acquisition's Operation
	// Log rows ("" for the whole log).
	operationDate string
	// sessions counts the paper-day.session rows read from a file, accepted
	// or not; nil for in-memory rows, which are all accepted.
	sessions map[string]int
	// stray are the file's session rows whose trading_date is not a
	// canonical date, placed with calendars.
	stray      []straySession
	calendars  *calendarSet
	fold       *portfolioProjection
	ledgerFold *ledgerFold
	reports    map[string]brokerProfitLossObservation
}

// newReferenceSource holds in-memory rows without a hash chain: every ledger
// row is replayed, none is cut by the chain.
func newReferenceSource(ctx context.Context, events []runtimeEvent, operations []operationEvent) *referenceSource {
	return buildReferenceSource(ctx, events, operations, "", false)
}

func buildReferenceSource(ctx context.Context, events []runtimeEvent, operations []operationEvent, operationDate string, verifyChain bool) *referenceSource {
	prepared := append([]runtimeEvent(nil), events...)
	for index := range prepared {
		prepared[index].projection = prepareEventProjection(prepared[index])
	}
	projection, fold := buildLedgerEvidence(ctx, prepared, verifyChain)
	return &referenceSource{events: prepared, operations: operations, operationDate: operationDate, fold: projection, ledgerFold: fold, reports: latestBrokerProfitLoss(prepared)}
}

func (s *referenceSource) runtimeRows() int64 { return int64(len(s.events)) }

func (s *referenceSource) addObservedDates(add func(string)) {
	for _, event := range s.operations {
		add(operationEventDate(event))
	}
	for _, event := range s.events {
		for _, date := range runtimeEventDates(event) {
			add(date)
		}
	}
}

func (s *referenceSource) dateOperations(date string) []operationEvent {
	result := make([]operationEvent, 0)
	for _, event := range s.operations {
		if operationEventDate(event) == date {
			result = append(result, event)
		}
	}
	return result
}

// day projects from every row: the agent data reads every Runtime row and
// every Operation Log row of the date, and the selection every Runtime row.
func (s *referenceSource) day(date string) dayInputs {
	operations := s.dateOperations(date)
	in := dayInputs{belongs: slices.Values(s.events), selection: s.events, operations: operations}
	for index := range s.events {
		if runtimeEventBelongsToDate(s.events[index], date) {
			in.runtime.add(&s.events[index])
		}
	}
	for index := range operations {
		in.operation.add(&operations[index])
		in.failures.add(&operations[index], date)
	}
	in.detail = &dayDetail{operations: operations, timeline: s.events}
	return in
}

func (s *referenceSource) detail(_ context.Context, date string) (dayInputs, error) {
	return s.day(date), nil
}

func (s *referenceSource) portfolio() *portfolioProjection { return s.fold }

func (s *referenceSource) brokerReports() map[string]brokerProfitLossObservation { return s.reports }

func (s *referenceSource) records() []runtimeEvent { return s.events }

// strategyIdentities is v1's body.
func (s *referenceSource) strategyIdentities() map[string]strategyIdentity {
	result := map[string]strategyIdentity{}
	add := func(cycleID, id, version string, at time.Time) {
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
	for _, event := range s.operations {
		add(event.cycleID, stringValue(event.details, "strategy_id"), stringValue(event.details, "strategy_version"), event.at)
	}
	for _, event := range s.events {
		switch event.eventType {
		case "paper.agent_decision":
			var payload struct {
				Decision struct {
					StrategyID      string `json:"strategy_id"`
					StrategyVersion string `json:"strategy_version"`
				} `json:"decision"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil {
				add(event.cycleID, payload.Decision.StrategyID, payload.Decision.StrategyVersion, event.createdAt)
			}
		case "paper.agent_session.state":
			var payload struct {
				Details map[string]any `json:"details"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil {
				add(event.cycleID, stringValue(payload.Details, "strategy_id"), stringValue(payload.Details, "strategy_version"), event.createdAt)
			}
		}
	}
	for cycleID, identity := range result {
		if identity.conflict {
			result[cycleID] = strategyIdentity{conflict: true, lastUsedAt: identity.lastUsedAt}
		}
	}
	return result
}

func (s *referenceSource) cycleOperationDate(cycleID string) string {
	date := ""
	for _, event := range s.operations {
		if event.cycleID == cycleID && operationEventDate(event) > date {
			date = operationEventDate(event)
		}
	}
	return date
}

func (s *referenceSource) ledger() *ledgerFold { return s.ledgerFold }

func (s *referenceSource) ledgerCycle(cycleID string) bool {
	if portfolioCycleDate(cycleID) == "" {
		return false
	}
	for _, event := range s.events {
		if event.eventType == portfolioLedgerEventType && event.cycleID == cycleID {
			return true
		}
	}
	return false
}

func (s *referenceSource) dayResultDate(cycleID string) string {
	date := ""
	for index := range s.events {
		if cycle, declared, ok := dayResultDeclaration(&s.events[index]); ok && cycle == cycleID {
			date = declared
		}
	}
	return date
}

func (s *referenceSource) sessionRows(date string) (int, bool) {
	if s.operationDate != "" && s.operationDate != date {
		return 0, false
	}
	if s.sessions != nil {
		stray, known := straySessionRows(s.stray, date, s.calendars)
		return s.sessions[date] + stray, known
	}
	rows := 0
	for _, event := range s.operations {
		if event.tradingDate == date && event.stage == paperDaySessionStage {
			rows++
		}
	}
	return rows, true
}

func (s *referenceSource) tailSequence() int64 {
	if len(s.events) == 0 {
		return 0
	}
	return s.events[len(s.events)-1].sequence
}

func (s *referenceSource) timelineStats(date string) (int, time.Time) {
	events := v1DayData{tradingDate: date, runtimeEvents: s.events, operationEvents: s.dateOperations(date)}.timeline()
	latest := time.Time{}
	for _, event := range events {
		if event.At.After(latest) {
			latest = event.At
		}
	}
	return len(events), latest
}

// referenceAcquisition is v1's loadEvidenceUncached on r's files.
func referenceAcquisition(r *Reader) func(context.Context, string) (evidenceSnapshot, error) {
	return func(ctx context.Context, tradingDate string) (evidenceSnapshot, error) {
		events, chainValid, warnings, err := readRuntimeEvents(ctx, r.db)
		if err != nil {
			return evidenceSnapshot{}, err
		}
		mutable, err := readMutableEvidence(ctx, r.db, tradingDate)
		if err != nil {
			return evidenceSnapshot{}, err
		}
		var read operationRead
		if tradingDate == "" {
			read = readAllOperationEvents(ctx, r.operationLogDBPath, r.mode)
		} else {
			read = readOperationEvents(ctx, r.operationLogDBPath, r.mode, tradingDate)
		}
		source := buildReferenceSource(ctx, events, read.events, tradingDate, true)
		source.sessions, source.stray, source.calendars = read.sessionRows, read.stray, &r.calendars
		return r.assembleSnapshot(ctx, source, chainValid, warnings, mutable, read.available, read.warnings)
	}
}

// useReference makes r serve every route from the reference acquisition.
func useReference(r *Reader) *Reader {
	r.referenceEvidence = referenceAcquisition(r)
	return r
}

// referenceSnapshot acquires one reference snapshot from r's files.
func referenceSnapshot(r *Reader, tradingDate string) (evidenceSnapshot, error) {
	return referenceAcquisition(r)(context.Background(), tradingDate)
}

// fullSnapshot is a reference snapshot over in-memory rows.
func fullSnapshot(events []runtimeEvent, operations []operationEvent) evidenceSnapshot {
	ctx := context.Background()
	source := newReferenceSource(ctx, events, operations)
	return evidenceSnapshot{ctx: ctx, cache: &projectionCache{days: map[string]dashboardData{}}, mode: ModePaper, source: source, runtimeChainValid: true, operationAvailable: true, fold: source.ledger(), integrity: integrityView(true, source.ledger(), source.tailSequence()), calendars: &calendarSet{}}
}

// withDayEvidence sets data's Evidence aggregates and detail from full lists,
// as the reference source does, for unit tests of the day views.
func withDayEvidence(data dashboardData, events []runtimeEvent, operations []operationEvent) dashboardData {
	source := newReferenceSource(context.Background(), events, operations)
	in := source.day(data.tradingDate)
	data.runtimeDay, data.operationDay, data.failures, data.reports, data.detail = in.runtime, in.operation, in.failures, source.reports, in.detail
	data.ledger, data.calendars = source.ledger(), &calendarSet{}
	return data
}

// v1DayData holds the full lists v1's day views scanned; its methods are
// verbatim copies of the v1 bodies the generation replaced with aggregates.
type v1DayData struct {
	tradingDate     string
	cycles          []cycleRow
	runtimeEvents   []runtimeEvent
	operationEvents []operationEvent
	agent           agentData
	decision        *DecisionSummary
}

func (d v1DayData) latestCycleID() string {
	latestAt := time.Time{}
	latest := ""
	for _, cycle := range d.cycles {
		if cycle.updatedAt.After(latestAt) || cycle.updatedAt.Equal(latestAt) && cycle.cycleID > latest {
			latestAt, latest = cycle.updatedAt, cycle.cycleID
		}
	}
	for _, event := range d.runtimeEvents {
		if event.cycleID == "" || !runtimeEventBelongsToDate(event, d.tradingDate) || event.createdAt.Before(latestAt) {
			continue
		}
		if event.createdAt.After(latestAt) || event.createdAt.Equal(latestAt) && event.cycleID > latest {
			latestAt, latest = event.createdAt, event.cycleID
		}
	}
	for _, event := range d.operationEvents {
		if event.cycleID == "" || event.at.Before(latestAt) {
			continue
		}
		if event.at.After(latestAt) || event.at.Equal(latestAt) && event.cycleID > latest {
			latestAt, latest = event.at, event.cycleID
		}
	}
	return latest
}

func (d v1DayData) evidenceAsOf() *time.Time {
	var latest time.Time
	for _, event := range d.runtimeEvents {
		if runtimeEventBelongsToDate(event, d.tradingDate) && event.createdAt.After(latest) {
			latest = event.createdAt
		}
	}
	for _, event := range d.operationEvents {
		if !event.replay && event.at.After(latest) {
			latest = event.at
		}
	}
	if d.agent.portfolioPNL != nil && d.agent.portfolioPNL.asOf != nil && d.agent.portfolioPNL.asOf.After(latest) {
		latest = *d.agent.portfolioPNL.asOf
	}
	if latest.IsZero() {
		return nil
	}
	return timePtr(latest)
}

func (d v1DayData) executionFailure() *operationEvent {
	latest := map[string]operationEvent{}
	captureSuccess := map[string]time.Time{}
	for _, event := range d.operationEvents {
		if event.replay || event.tradingDate != d.tradingDate {
			continue
		}
		stage := event.stage
		if stage == "agent.decision" && stringValue(event.details, "phase") == "intraday" {
			continue
		}
		if stage == "paper-day.capture-input" && event.status == "succeeded" {
			key := captureScope(event.cycleID, event.tradingDate)
			if event.at.After(captureSuccess[key]) {
				captureSuccess[key] = event.at
			}
		}
		if stage != "paper-day.capture-input" && stage != "paper-day.session" && stage != "paper-day.eod-safety" && stage != "agent.decision" && !strings.HasPrefix(stage, "paper-portfolio.") && !strings.HasPrefix(stage, "input.capture.") && !strings.HasPrefix(stage, "broker.") {
			continue
		}
		key := event.cycleID + ":" + stage
		previous, exists := latest[key]
		if !exists || !event.at.Before(previous.at) {
			latest[key] = event
		}
	}
	var failure *operationEvent
	for _, event := range latest {
		if event.status != "failed" {
			continue
		}
		if strings.HasPrefix(event.stage, "input.capture.") || event.stage == "paper-day.capture-input" {
			if at, ok := captureSuccess[captureScope(event.cycleID, event.tradingDate)]; ok && !at.Before(event.at) {
				continue
			}
			if d.agent.advice != nil && d.agent.advice.PositionEffect == "none" && d.agent.advice.At != nil && d.decision != nil && d.decision.At != nil && event.at.After(*d.decision.At) && !event.at.After(*d.agent.advice.At) {
				continue
			}
		}
		if failure == nil || event.at.After(failure.at) || event.at.Equal(failure.at) && strings.HasPrefix(event.stage, "input.capture.") {
			copy := event
			failure = &copy
		}
	}
	return failure
}

func (d v1DayData) timeline() []TimelineEvent {
	items := []timelineItem{}
	for _, event := range d.operationEvents {
		stage, ok := operationTimelineStage(event.stage, event.details)
		if !ok {
			continue
		}
		items = append(items, timelineItem{at: event.at, sequence: event.sequence, event: TimelineEvent{ID: event.eventID, Stage: stage, Source: "operation_log", OriginalStage: event.stage, CycleID: event.cycleID, Status: event.status, ErrorCode: event.errorCode, At: event.at}})
	}
	for _, event := range d.runtimeEvents {
		stage, at, status, original, ok := runtimeTimelineStage(event, d.tradingDate)
		if !ok {
			continue
		}
		items = append(items, timelineItem{at: at, sequence: event.sequence, event: TimelineEvent{ID: event.eventID, Stage: stage, Source: "runtime_evidence", OriginalStage: original, CycleID: event.cycleID, Status: status, At: at}})
	}
	sort.SliceStable(items, func(i, j int) bool {
		if items[i].at.Equal(items[j].at) {
			return items[i].sequence < items[j].sequence
		}
		return items[i].at.Before(items[j].at)
	})
	result := make([]TimelineEvent, 0, len(items))
	for _, item := range items {
		result = append(result, item.event)
	}
	return result
}

// v1HistoricalOperations is v1's body: every date's timeline, then a stable
// sort and the page.
func v1HistoricalOperations(r *Reader, ctx context.Context, snapshot evidenceSnapshot, request HistoryRequest) (HistoricalOperationsResponse, error) {
	window, err := r.resolveHistoryWindow(snapshot, request)
	if err != nil {
		return HistoricalOperationsResponse{}, err
	}
	events := make([]HistoricalOperation, 0)
	for _, date := range window.dates() {
		if snapshot.canceled() {
			break
		}
		data, err := snapshot.detailForDate(date)
		if err != nil {
			return HistoricalOperationsResponse{}, err
		}
		for _, event := range data.timeline() {
			events = append(events, HistoricalOperation{ID: event.ID, TradingDate: date, CycleID: event.CycleID, Stage: event.Stage, OriginalStage: event.OriginalStage, Status: event.Status, HumanStatus: humanOperationStatus(event.Status), ErrorCode: event.ErrorCode, At: event.At, Source: event.Source})
		}
	}
	sort.SliceStable(events, func(i, j int) bool {
		if events[i].At.Equal(events[j].At) {
			return events[i].ID > events[j].ID
		}
		return events[i].At.After(events[j].At)
	})
	start, end := historyPagination(request, len(events))
	visible := events[start:end]
	meta := snapshot.historyMeta(window, window.dates(), false)
	var totalPtr *int
	if meta.DataStatus != APIDataEmpty && len(window.dates()) > 0 {
		totalPtr = intPtr(len(events))
	}
	return HistoricalOperationsResponse{HistoryMeta: meta, Events: visible, TotalRecords: totalPtr}, ctx.Err()
}
