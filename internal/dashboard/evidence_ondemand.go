package dashboard

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"iter"
	"slices"
	"sort"
	"time"
	"unsafe"
)

// A detailed day view (the timeline and the session views) needs rows the
// generation does not keep: the day's Portfolio ledger events and the day's
// Operation Log rows. They are read on demand, bounded by the generation's
// tails, and checked against it before they are used:
//
//   - Runtime: the ledger rows of the date's cycle ids, through
//     idx_events_cycle. Every row's recomputed digest must equal the
//     generation's index entry at its sequence, and each cycle id must return
//     exactly the generation's count.
//   - Operation Log: the rows of the trading_date value, through
//     idx_operation_log_day; their count and chained digest must equal the
//     generation's group. Rows without a trading date are kept by the
//     generation and added from there.
//   - The day's timeline item counts must equal the generation's.
//
// Any difference discards the generation (the next request rebuilds) and the
// request fails as unavailable: rows that cannot be checked never become an
// empty day.

// generationSource is the Evidence source of a historical acquisition.
type generationSource struct {
	reader     *Reader
	runtime    *runtimeGeneration
	operations *operationGeneration // nil when the Operation Log is unavailable
}

func (s generationSource) runtimeRows() int64 { return s.runtime.chain.cursor.rows }

func (s generationSource) addObservedDates(add func(string)) {
	for date := range s.runtime.observed {
		add(date)
	}
	if s.operations != nil {
		for date := range s.operations.observed {
			add(date)
		}
	}
}

func (s generationSource) runtimeDay(date string) (*runtimeDay, dayInputs) {
	in := dayInputs{belongs: emptyBelongs()}
	day := s.runtime.days[date]
	if day == nil {
		return nil, in
	}
	records := s.runtime.records
	belongs := day.belongs
	in.belongs = func(yield func(runtimeEvent) bool) {
		for _, position := range belongs {
			if !yield(records[position]) {
				return
			}
		}
	}
	in.selection = make([]runtimeEvent, 0, len(day.selection)+len(day.regime))
	for _, position := range day.selection {
		in.selection = append(in.selection, records[position])
	}
	for _, position := range day.regime {
		in.selection = append(in.selection, records[position])
	}
	in.runtime = day.agg
	return day, in
}

func (s generationSource) day(date string) dayInputs {
	_, in := s.runtimeDay(date)
	if s.operations == nil {
		return in
	}
	if day := s.operations.days[date]; day != nil {
		in.operations, in.operation = day.agent, day.agg
	}
	if group := s.operations.groups[date]; group != nil {
		in.failures = group.failures
	}
	return in
}

func (s generationSource) detail(ctx context.Context, date string) (dayInputs, error) {
	in := s.day(date)
	budget := &detailBudget{limit: s.reader.cache.dayDetailBudget}
	timeline, err := s.reader.loadRuntimeDetail(ctx, s.runtime, date, budget)
	if err != nil {
		if isDetailMismatch(err) {
			s.reader.cache.discardRuntime(s.runtime, err.Error())
		}
		return dayInputs{}, err
	}
	var operations []operationEvent
	if s.operations != nil {
		if operations, err = s.reader.loadOperationDetail(ctx, s.operations, date, budget); err != nil {
			if isDetailMismatch(err) {
				s.reader.cache.discardOperations(s.operations, err.Error())
			}
			return dayInputs{}, err
		}
		in.operations = operations
	} else {
		in.operations = nil
	}
	in.detail = &dayDetail{operations: in.operations, timeline: timeline}
	// The day's timeline must have exactly the items the generation counted
	// when the rows arrived.
	runtimeItems, operationItems := detailTimelineItems(in.detail, date)
	wantRuntime, wantOperations := 0, 0
	if day := s.runtime.days[date]; day != nil {
		wantRuntime = day.timelineItems
	}
	if s.operations != nil {
		if day := s.operations.days[date]; day != nil {
			wantOperations = day.timelineItems
		}
	}
	if runtimeItems != wantRuntime {
		err := detailMismatch(fmt.Sprintf("runtime timeline of %s has %d items, generation %d", date, runtimeItems, wantRuntime))
		s.reader.cache.discardRuntime(s.runtime, err.Error())
		return dayInputs{}, err
	}
	if operationItems != wantOperations {
		err := detailMismatch(fmt.Sprintf("operation log timeline of %s has %d items, generation %d", date, operationItems, wantOperations))
		s.reader.cache.discardOperations(s.operations, err.Error())
		return dayInputs{}, err
	}
	return in, nil
}

// detailTimelineItems counts a detail's timeline items by source with the
// timeline's own rules.
func detailTimelineItems(detail *dayDetail, date string) (int, int) {
	runtimeItems, operationItems := 0, 0
	for index := range detail.timeline {
		if _, _, _, _, ok := runtimeTimelineStage(detail.timeline[index], date); ok {
			runtimeItems++
		}
	}
	for index := range detail.operations {
		if _, ok := operationTimelineStage(detail.operations[index].stage, detail.operations[index].details); ok {
			operationItems++
		}
	}
	return runtimeItems, operationItems
}

func (s generationSource) portfolio() *portfolioProjection { return s.runtime.portfolio }

func (s generationSource) brokerReports() map[string]brokerProfitLossObservation {
	return s.runtime.reports
}

func (s generationSource) records() []runtimeEvent { return s.runtime.records }

func (s generationSource) strategyIdentities() map[string]strategyIdentity {
	result := map[string]strategyIdentity{}
	if s.operations != nil {
		for cycleID, identity := range s.operations.strategies {
			result[cycleID] = identity
		}
	}
	for _, contribution := range s.runtime.strategies {
		addStrategyUse(result, contribution.cycleID, contribution.id, contribution.version, contribution.at)
	}
	return result
}

func (s generationSource) cycleOperationDate(cycleID string) string {
	if s.operations == nil {
		return ""
	}
	return s.operations.cycleDates[cycleID]
}

func (s generationSource) timelineStats(date string) (int, time.Time) {
	items, latest := 0, time.Time{}
	if day := s.runtime.days[date]; day != nil {
		items, latest = day.timelineItems, day.timelineLatest
	}
	if s.operations != nil {
		if day := s.operations.days[date]; day != nil {
			items += day.timelineItems
			if day.timelineLatest.After(latest) {
				latest = day.timelineLatest
			}
		}
	}
	return items, latest
}

func (s generationSource) ledger() *ledgerFold { return s.runtime.ledger }

func (s generationSource) ledgerCycle(cycleID string) bool {
	day := s.runtime.days[portfolioCycleDate(cycleID)]
	return day != nil && day.ledgerCycles[cycleID] > 0
}

func (s generationSource) dayResultDate(cycleID string) string { return s.runtime.dayResults[cycleID] }

func (s generationSource) sessionRows(date string) (int, bool) {
	if s.operations == nil {
		return 0, false
	}
	rows := 0
	if group := s.operations.groups[date]; group != nil {
		rows = group.sessionRows
	}
	stray, known := straySessionRows(s.operations.stray, date, s.calendars())
	return rows + stray, known
}

// calendars is the Reader's calendar set (nil without a Reader).
func (s generationSource) calendars() *calendarSet {
	if s.reader == nil {
		return nil
	}
	return &s.reader.calendars
}

func (s generationSource) tailSequence() int64 {
	if s.runtime.chain.cursor.rows == 0 {
		return 0
	}
	return s.runtime.chain.cursor.seq
}

// dailySource is the Evidence source of a daily acquisition: the Runtime
// generation and the date's Operation Log rows by the trading_date column.
type dailySource struct {
	generationSource
	date       string
	operations []operationEvent
	// sessions is the date's paper-day.session rows, accepted or not
	// (operationRead.sessionRows); stray the mode's session rows whose
	// trading_date is not a canonical date (operationRead.stray).
	sessions  int
	stray     []straySession
	operation operationDayAggregate
	failures  operationFailureFold
}

func newDailySource(r *Reader, gen *runtimeGeneration, date string, operations []operationEvent, sessions int, stray []straySession) dailySource {
	source := dailySource{generationSource: generationSource{reader: r, runtime: gen}, date: date, operations: operations, sessions: sessions, stray: stray}
	for index := range operations {
		event := &operations[index]
		if operationEventDate(*event) != date {
			continue
		}
		source.operation.add(event)
		source.failures.add(event, date)
	}
	return source
}

// dateOperations are the acquisition's rows whose history date is date (all
// of them for the acquisition's own date).
func (s dailySource) dateOperations(date string) []operationEvent {
	if date == s.date {
		return s.operations
	}
	result := []operationEvent{}
	for _, event := range s.operations {
		if operationEventDate(event) == date {
			result = append(result, event)
		}
	}
	return result
}

func (s dailySource) day(date string) dayInputs {
	_, in := s.runtimeDay(date)
	in.operations = s.dateOperations(date)
	if date == s.date {
		in.operation, in.failures = s.operation, s.failures
		return in
	}
	for index := range in.operations {
		in.operation.add(&in.operations[index])
		in.failures.add(&in.operations[index], date)
	}
	return in
}

func (s dailySource) detail(ctx context.Context, date string) (dayInputs, error) {
	in := s.day(date)
	budget := &detailBudget{limit: s.reader.cache.dayDetailBudget}
	timeline, err := s.reader.loadRuntimeDetail(ctx, s.runtime, date, budget)
	if err != nil {
		if isDetailMismatch(err) {
			s.reader.cache.discardRuntime(s.runtime, err.Error())
		}
		return dayInputs{}, err
	}
	in.detail = &dayDetail{operations: in.operations, timeline: timeline}
	runtimeItems, _ := detailTimelineItems(&dayDetail{timeline: timeline}, date)
	want := 0
	if day := s.runtime.days[date]; day != nil {
		want = day.timelineItems
	}
	if runtimeItems != want {
		err := detailMismatch(fmt.Sprintf("runtime timeline of %s has %d items, generation %d", date, runtimeItems, want))
		s.reader.cache.discardRuntime(s.runtime, err.Error())
		return dayInputs{}, err
	}
	return in, nil
}

// The daily acquisition's Operation Log holds only its date's rows; these
// historical aggregates are never read from it.
func (s dailySource) strategyIdentities() map[string]strategyIdentity {
	result := map[string]strategyIdentity{}
	for _, event := range s.operations {
		addStrategyUse(result, event.cycleID, stringValue(event.details, "strategy_id"), stringValue(event.details, "strategy_version"), event.at)
	}
	for _, contribution := range s.runtime.strategies {
		addStrategyUse(result, contribution.cycleID, contribution.id, contribution.version, contribution.at)
	}
	return result
}

func (s dailySource) addObservedDates(add func(string)) {
	for date := range s.runtime.observed {
		add(date)
	}
	for _, event := range s.operations {
		add(operationEventDate(event))
	}
}

func (s dailySource) cycleOperationDate(cycleID string) string {
	date := ""
	for _, event := range s.operations {
		if event.cycleID == cycleID && operationEventDate(event) > date {
			date = operationEventDate(event)
		}
	}
	return date
}

// sessionRows is known only for the acquisition's own date, whose rows it
// read by the trading_date column, with the stray session rows placed on it.
func (s dailySource) sessionRows(date string) (int, bool) {
	if date != s.date {
		return 0, false
	}
	stray, known := straySessionRows(s.stray, date, s.calendars())
	return s.sessions + stray, known
}

func (s dailySource) timelineStats(date string) (int, time.Time) {
	items, latest := 0, time.Time{}
	if day := s.runtime.days[date]; day != nil {
		items, latest = day.timelineItems, day.timelineLatest
	}
	for _, event := range s.dateOperations(date) {
		if _, ok := operationTimelineStage(event.stage, event.details); ok {
			items++
			if event.at.After(latest) {
				latest = event.at
			}
		}
	}
	return items, latest
}

// errDetailMismatch marks rows read on demand that differ from the
// generation.
type errDetailMismatch struct{ reason string }

func (e errDetailMismatch) Error() string { return e.reason }

func detailMismatch(reason string) error {
	return fmt.Errorf("%w: %w", ErrDatabaseUnavailable, errDetailMismatch{reason: reason})
}

func isDetailMismatch(err error) bool {
	var mismatch errDetailMismatch
	return errors.As(err, &mismatch)
}

// loadRuntimeDetail returns, in sequence order, the kept rows with a timeline
// item on date and the date's Portfolio ledger rows, read and checked.
func (r *Reader) loadRuntimeDetail(ctx context.Context, gen *runtimeGeneration, date string, budget *detailBudget) ([]runtimeEvent, error) {
	day := gen.days[date]
	if day == nil {
		return []runtimeEvent{}, nil
	}
	timeline := make([]runtimeEvent, 0, len(day.timeline))
	for _, position := range day.timeline {
		timeline = append(timeline, gen.records[position])
	}
	if len(day.ledgerCycles) == 0 {
		return timeline, nil
	}
	cycles := make([]string, 0, len(day.ledgerCycles))
	for cycleID := range day.ledgerCycles {
		cycles = append(cycles, cycleID)
	}
	sort.Strings(cycles)
	digester := newCanonicalDigester()
	ledger := []runtimeEvent{}
	for _, cycleID := range cycles {
		rows, err := r.buildDB.QueryContext(ctx, `SELECT `+runtimeEventColumns+` FROM runtime_events WHERE cycle_id=? AND event_sequence<=? AND event_type='`+portfolioLedgerEventType+`' ORDER BY event_sequence`, cycleID, gen.key.tail.seq)
		if err != nil {
			return nil, fmt.Errorf("%w: runtime day detail", ErrDatabaseUnavailable)
		}
		count, err := r.scanLedgerDetail(rows, gen, digester, budget, &ledger)
		_ = rows.Close()
		if err != nil {
			return nil, err
		}
		if want := day.ledgerCycles[cycleID]; count != want {
			return nil, detailMismatch(fmt.Sprintf("runtime ledger rows of %s: %d, generation %d", cycleID, count, want))
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	result := make([]runtimeEvent, 0, len(timeline)+len(ledger))
	result = append(result, timeline...)
	result = append(result, ledger...)
	slices.SortFunc(result, func(a, b runtimeEvent) int {
		switch {
		case a.sequence < b.sequence:
			return -1
		case a.sequence > b.sequence:
			return 1
		}
		return 0
	})
	return result, nil
}

func (r *Reader) scanLedgerDetail(rows *sql.Rows, gen *runtimeGeneration, digester *canonicalDigester, budget *detailBudget, ledger *[]runtimeEvent) (int, error) {
	count := 0
	for rows.Next() {
		event, _, err := scanRuntimeEvent(rows)
		if err != nil {
			return count, fmt.Errorf("%w: runtime day detail", ErrDatabaseUnavailable)
		}
		position, found := gen.position(event.sequence)
		if !found || gen.index[position].row != rowPrefix(digester.sum(&event, event.previousEventHash)) {
			return count, detailMismatch(fmt.Sprintf("runtime row changed at sequence %d", event.sequence))
		}
		if err = budget.add(int64(unsafe.Sizeof(runtimeEvent{})) + int64(len(event.payload)+len(event.eventID)+len(event.eventHash)+len(event.previousEventHash)+len(event.createdRaw)+len(event.cycleID))); err != nil {
			r.cache.logf("%s", err)
			return count, fmt.Errorf("%w: %v", ErrDatabaseUnavailable, err)
		}
		event.eventHash, event.previousEventHash, event.createdRaw = "", "", ""
		*ledger = append(*ledger, event)
		count++
	}
	if err := rows.Err(); err != nil {
		return count, fmt.Errorf("%w: runtime day detail", ErrDatabaseUnavailable)
	}
	return count, nil
}

// loadOperationDetail returns, in sequence order, every accepted Operation Log
// row whose history date is date, read and checked.
func (r *Reader) loadOperationDetail(ctx context.Context, gen *operationGeneration, date string, budget *detailBudget) ([]operationEvent, error) {
	db, identity, err := r.opLog.handle(ctx)
	if err != nil {
		return nil, fmt.Errorf("%w: operation log day detail", ErrDatabaseUnavailable)
	}
	if !identity.same(gen.key.identity) {
		return nil, detailMismatch("operation log replaced")
	}
	rows, err := db.QueryContext(ctx, `SELECT `+operationEventColumns+` FROM operation_log_events WHERE mode=? AND trading_date=? AND event_sequence<=? ORDER BY event_sequence`, string(r.mode), date, gen.key.tail.seq)
	if err != nil {
		return nil, fmt.Errorf("%w: operation log day detail", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	result := []operationEvent{}
	var digest [8]byte
	count := 0
	for rows.Next() {
		row, err := scanOperationRow(rows)
		if err != nil {
			return nil, fmt.Errorf("%w: operation log day detail", ErrDatabaseUnavailable)
		}
		count++
		digest = chainGroupDigest(digest, operationRowDigest(row))
		event, _, keep := row.classify()
		if !keep {
			continue
		}
		if err = budget.add(operationEventBytes(&event, len(row.details))); err != nil {
			r.cache.logf("%s", err)
			return nil, fmt.Errorf("%w: %v", ErrDatabaseUnavailable, err)
		}
		result = append(result, event)
	}
	if err = rows.Err(); err != nil {
		return nil, fmt.Errorf("%w: operation log day detail", ErrDatabaseUnavailable)
	}
	wantRows, wantDigest := 0, [8]byte{}
	if group := gen.groups[date]; group != nil {
		wantRows, wantDigest = group.rows, group.digest
	}
	if count != wantRows || digest != wantDigest {
		return nil, detailMismatch(fmt.Sprintf("operation log rows of %s changed (%d rows, generation %d)", date, count, wantRows))
	}
	merged := false
	for _, event := range gen.empty {
		if operationEventDate(event) == date {
			result = append(result, event)
			merged = true
		}
	}
	if merged {
		slices.SortStableFunc(result, func(a, b operationEvent) int {
			switch {
			case a.sequence < b.sequence:
				return -1
			case a.sequence > b.sequence:
				return 1
			}
			return 0
		})
	}
	return result, nil
}

// emptyBelongs is the iterator of a date without Runtime rows.
func emptyBelongs() iter.Seq[runtimeEvent] { return func(func(runtimeEvent) bool) {} }
