package dashboard

import (
	"crypto/sha256"
	"encoding/json"
	"maps"
	"slices"
	"sync/atomic"
	"time"
)

// A generation keeps what the projections read, derived once per row as the
// row arrives, instead of the rows themselves:
//
//   - Runtime: per row its sequence and digest prefix (revalidation and
//     on-demand loads); the rows other than Portfolio ledger events (about 25
//     a day), with their projection and, for the event types a projection
//     decodes, their payload; the Portfolio ledger fold, continued over each
//     appended entry; and per date the belongs-date aggregate, the positions
//     of the kept rows that belong to it, have a timeline item on it or are
//     its daily selection, the number and latest time of its timeline items,
//     and its ledger rows' cycle ids, which an on-demand load reads.
//   - Operation Log: per trading_date value the row count, a chained digest
//     and the execution-failure fold; per history date the aggregate, the
//     rows that can affect agent data, and its timeline count and latest
//     time; the rows without a trading date; the strategy-identity
//     accumulator and each cycle's latest history date.
//
// Every structure only grows by appending in sequence order, or is a fold
// over rows in sequence order, so an append continues it and a published
// generation is never changed: slices are capped views, maps and per-date
// entries are copied before a builder's first change.

// builderStamps identifies a builder; an entry whose owner is another stamp
// belongs to a published generation and is copied before it changes.
var builderStamps atomic.Uint64

func nextBuilderStamp() uint64 { return builderStamps.Add(1) }

// cowMap is a map a builder changes copy-on-write.
type cowMap[K comparable, V any] struct {
	m     map[K]V
	owned bool
}

func newCowMap[K comparable, V any]() cowMap[K, V] {
	return cowMap[K, V]{m: map[K]V{}, owned: true}
}

func sharedCowMap[K comparable, V any](m map[K]V) cowMap[K, V] {
	if m == nil {
		return newCowMap[K, V]()
	}
	return cowMap[K, V]{m: m}
}

func (c *cowMap[K, V]) get(key K) (V, bool) {
	value, found := c.m[key]
	return value, found
}

func (c *cowMap[K, V]) own() {
	if !c.owned {
		c.m = maps.Clone(c.m)
		c.owned = true
	}
}

func (c *cowMap[K, V]) set(key K, value V) {
	c.own()
	c.m[key] = value
}

func (c *cowMap[K, V]) delete(key K) {
	if _, found := c.m[key]; !found {
		return
	}
	c.own()
	delete(c.m, key)
}

// publish hands the map to a generation; a later change copies it again.
func (c *cowMap[K, V]) publish() map[K]V {
	c.owned = false
	return c.m
}

// runtimeGeneration is the verified Runtime chain up to key.tail, kept as the
// structures above.
type runtimeGeneration struct {
	key     generationKey
	id      uint64
	lineage uint64
	chain   chainState
	index   []indexEntry
	// records are the rows other than Portfolio ledger events.
	records    []runtimeEvent
	days       map[string]*runtimeDay
	observed   map[string]bool
	reports    map[string]brokerProfitLossObservation
	strategies []strategyContribution
	portfolio  *portfolioProjection
	// ledger is the trusted Portfolio ledger fold (ledger_fold.go); only its
	// trusted rows reach portfolio.
	ledger *ledgerFold
	// dayResults is the trading date each cycle's latest agent day result
	// declares (the dating rule for observation trades without a Portfolio
	// cycle id).
	dayResults map[string]string
	// facts are the status facts of the verified rows (status_facts.go).
	facts     runtimeFacts
	accounted int64
	// backing holds the same arrays as index, records and strategies at full
	// capacity, for the next builder of this lineage (the only writer).
	backing runtimeBacking
}

type runtimeBacking struct {
	index      []indexEntry
	records    []runtimeEvent
	strategies []strategyContribution
}

// runtimeDay is one date's part of a Runtime generation. Positions index the
// generation's records.
type runtimeDay struct {
	owner uint64
	// agg folds every row whose belongs date is the date.
	agg       runtimeDayAggregate
	belongs   []int32
	selection []int32
	regime    []int32
	// timeline lists the kept rows with a timeline item on the date;
	// timelineItems also counts the ledger rows' items.
	timeline       []int32
	timelineItems  int
	timelineLatest time.Time
	// ledgerCycles counts the Portfolio ledger rows whose cycle date is the
	// date, by cycle id.
	ledgerCycles map[string]int
}

// warnings are the Runtime acquisition warnings, as v1 reported them for the
// same rows.
func (g *runtimeGeneration) warnings() []string {
	warnings := []string{}
	if g.chain.timestampInvalid {
		warnings = append(warnings, "runtime_event_timestamp_invalid")
	}
	if !g.chain.valid {
		warnings = append(warnings, "runtime_event_chain_invalid")
	}
	return warnings
}

// position finds the index entry of a sequence (the index is in strictly
// increasing sequence order: event_sequence is the primary key).
func (g *runtimeGeneration) position(sequence int64) (int, bool) {
	position, found := slices.BinarySearchFunc(g.index, sequence, func(entry indexEntry, target int64) int {
		switch {
		case entry.seq < target:
			return -1
		case entry.seq > target:
			return 1
		}
		return 0
	})
	return position, found
}

// retainedPayloadTypes are the event types whose payload a projection decodes
// after ingest: agent data, audits, the timeline, daily selection and its
// regime audit, and the daily reviews. Every other row keeps only its columns
// and its prepared projection.
var retainedPayloadTypes = map[string]bool{
	"tmf.audit":                      true,
	"paper.cycle":                    true,
	"paper.agent_session.state":      true,
	"paper.agent_session.day_result": true,
	"paper.agent_decision":           true,
	dailyDecisionAcceptedEvent:       true,
	dailyRegimeAuditEvent:            true,
	dailyResearchReviewEventType:     true,
}

const portfolioLedgerEventType = "paper.portfolio_ledger"

type runtimeBuilder struct {
	owner      uint64
	chain      chainState
	digester   *canonicalDigester
	index      []indexEntry
	records    []runtimeEvent
	strategies []strategyContribution
	days       cowMap[string, *runtimeDay]
	observed   cowMap[string, bool]
	reports    cowMap[string, brokerProfitLossObservation]
	portfolio  *portfolioProjectionBuilder
	ledger     *ledgerFoldBuilder
	dayResults cowMap[string, string]
	facts      runtimeFacts
	accounted  int64
	budget     int64
}

func newRuntimeBuilder(budget int64) *runtimeBuilder {
	owner := nextBuilderStamp()
	return &runtimeBuilder{owner: owner, chain: newChainState(), digester: newCanonicalDigester(),
		index: make([]indexEntry, 0, 1024), records: make([]runtimeEvent, 0, 256),
		days: newCowMap[string, *runtimeDay](), observed: newCowMap[string, bool](), reports: newCowMap[string, brokerProfitLossObservation](),
		portfolio: newPortfolioProjectionBuilder(nil, owner), ledger: newLedgerFoldBuilder(nil, owner), dayResults: newCowMap[string, string](),
		accounted: runtimeGenerationBaseBytes + ledgerFoldBaseBytes, budget: budget}
}

// continueRuntimeBuilder starts a builder that appends to base.
func continueRuntimeBuilder(base *runtimeGeneration, budget int64) *runtimeBuilder {
	owner := nextBuilderStamp()
	return &runtimeBuilder{owner: owner, chain: base.chain, digester: newCanonicalDigester(),
		index: base.backing.index[:len(base.index)], records: base.backing.records[:len(base.records)], strategies: base.backing.strategies[:len(base.strategies)],
		days: sharedCowMap(base.days), observed: sharedCowMap(base.observed), reports: sharedCowMap(base.reports),
		portfolio: newPortfolioProjectionBuilder(base.portfolio, owner), ledger: newLedgerFoldBuilder(base.ledger, owner), dayResults: sharedCowMap(base.dayResults),
		facts: base.facts, accounted: base.accounted, budget: budget}
}

// day returns the builder's own copy of a date's entry, creating it.
func (b *runtimeBuilder) day(date string) *runtimeDay {
	day, found := b.days.get(date)
	switch {
	case !found:
		day = &runtimeDay{owner: b.owner}
		b.days.set(date, day)
		b.accounted += runtimeDayBytes + int64(len(date))
	case day.owner != b.owner:
		copied := *day
		copied.owner = b.owner
		copied.belongs = slices.Clip(day.belongs)
		copied.selection = slices.Clip(day.selection)
		copied.regime = slices.Clip(day.regime)
		copied.timeline = slices.Clip(day.timeline)
		copied.ledgerCycles = maps.Clone(day.ledgerCycles)
		b.days.set(date, &copied)
		day = &copied
	}
	return day
}

// add verifies one row on top of the chain and folds it into the generation.
// It fails only when the generation would exceed its budget.
func (b *runtimeBuilder) add(event *runtimeEvent) error {
	own := b.chain.add(b.digester, event)
	if !b.chain.valid {
		// No row at or after the first chain break is trusted ledger
		// evidence: its type and columns are digest inputs themselves.
		b.ledger.cutChain(b.chain.firstInvalidSeq)
	}
	b.index = append(b.index, indexEntry{seq: event.sequence, row: rowPrefix(own)})
	b.accounted += indexEntryBytes
	projection := prepareEventProjection(*event)
	event.projection = projection
	for _, date := range projection.historyDates {
		if _, err := parseHistoryDate(date); err == nil {
			if _, seen := b.observed.get(date); !seen {
				b.observed.set(date, true)
				b.accounted += observedDateBytes
			}
		}
	}
	if projection.belongsDate != "" {
		b.day(projection.belongsDate).agg.add(event)
	}
	if event.eventType == portfolioLedgerEventType {
		b.addLedger(event)
	} else {
		b.addRecord(event, projection)
	}
	if b.accounted > b.budget {
		return overBudgetError{part: "runtime", bytes: b.accounted}
	}
	return nil
}

// addLedger folds a Portfolio ledger row. Every ledger row is replayed by the
// ledger fold, which decides whether it is trusted; only a trusted row
// reaches the daily Portfolio projection. The row has a timeline item (at its
// created_at) only on its cycle date, and none without one; its payload is
// decoded once for the fold, the projection and the timeline. A payload the
// full decode rejects falls back to the timeline's own decode.
func (b *runtimeBuilder) addLedger(event *runtimeEvent) {
	payload, decoded := decodePortfolioLedgerPayload(event)
	before := b.ledger.bytes
	trusted := b.ledger.add(event, payload, decoded)
	b.accounted += b.ledger.bytes - before
	date := portfolioCycleDate(event.cycleID)
	if date == "" {
		return
	}
	day := b.day(date)
	if day.ledgerCycles == nil {
		day.ledgerCycles = map[string]int{}
	}
	if day.ledgerCycles[event.cycleID] == 0 {
		b.accounted += ledgerCycleBytes + int64(len(event.cycleID))
	}
	day.ledgerCycles[event.cycleID]++
	if slices.Contains(runtimeTimelineDates(event), date) {
		var item bool
		if decoded {
			_, item = ledgerTimelineStage(payload.Schema, payload.Reason)
		} else {
			_, _, _, _, item = runtimeTimelineStage(*event, date)
		}
		if item {
			day.timelineItems++
			if event.createdAt.After(day.timelineLatest) {
				day.timelineLatest = event.createdAt
			}
		}
	}
	if trusted {
		before := b.portfolio.bytes
		b.portfolio.addEntry(event, portfolioLedgerEntry{event: event, date: date, payload: payload})
		b.accounted += b.portfolio.bytes - before
	}
}

func (b *runtimeBuilder) addRecord(event *runtimeEvent, projection *eventProjection) {
	position := int32(len(b.records))
	kept := runtimeEvent{projection: projection, sequence: event.sequence, eventID: event.eventID, eventType: event.eventType, releaseID: event.releaseID, cycleID: event.cycleID, scheduleID: event.scheduleID, createdAt: event.createdAt}
	if retainedPayloadTypes[event.eventType] {
		kept.payload = event.payload
	}
	b.records = append(b.records, kept)
	b.accounted += runtimeRecordBytes(&kept)
	if projection.belongsDate != "" {
		day := b.day(projection.belongsDate)
		day.belongs = append(day.belongs, position)
		b.accounted += positionBytes
	}
	if projection.selectionDate != "" {
		switch event.eventType {
		case dailyDecisionAcceptedEvent:
			day := b.day(projection.selectionDate)
			day.selection = append(day.selection, position)
			b.accounted += positionBytes
		case dailyRegimeAuditEvent:
			day := b.day(projection.selectionDate)
			day.regime = append(day.regime, position)
			b.accounted += positionBytes
		}
	}
	for _, date := range runtimeTimelineDates(event) {
		if _, at, _, _, ok := runtimeTimelineStage(*event, date); ok {
			day := b.day(date)
			day.timeline = append(day.timeline, position)
			day.timelineItems++
			if at.After(day.timelineLatest) {
				day.timelineLatest = at
			}
			b.accounted += positionBytes
		}
	}
	if observation := projection.profitLoss; observation != nil {
		prior, found := b.reports.get(observation.tradingDate)
		if !found || observation.sequence > prior.sequence || observation.sequence == prior.sequence && observation.at.After(prior.at) {
			if !found {
				b.accounted += brokerReportBytes(observation)
			}
			b.reports.set(observation.tradingDate, *observation)
		}
	}
	if contribution, ok := runtimeStrategyContribution(event); ok {
		b.strategies = append(b.strategies, contribution)
		b.accounted += strategyContributionBytes + int64(len(contribution.cycleID)+len(contribution.id)+len(contribution.version))
	}
	if cycleID, date, ok := dayResultDeclaration(event); ok {
		if _, found := b.dayResults.get(cycleID); !found {
			b.accounted += cycleDateBytes + int64(len(cycleID))
		}
		b.dayResults.set(cycleID, date)
	}
	if b.chain.valid {
		b.accounted += b.facts.add(event)
	}
}

// dayResultDeclaration is the trading date an agent day result declares for
// its cycle.
func dayResultDeclaration(event *runtimeEvent) (string, string, bool) {
	if event.eventType != "paper.agent_session.day_result" || event.cycleID == "" {
		return "", "", false
	}
	var payload struct {
		Result struct {
			TradingDate string `json:"trading_date"`
		} `json:"result"`
	}
	if !decodeJSON(event.payload, &payload) || !validDate(payload.Result.TradingDate) {
		return "", "", false
	}
	return event.cycleID, payload.Result.TradingDate, true
}

func (b *runtimeBuilder) generation(key generationKey, id, lineage uint64) *runtimeGeneration {
	return &runtimeGeneration{
		key: key, id: id, lineage: lineage, chain: b.chain,
		index: slices.Clip(b.index), records: slices.Clip(b.records), strategies: slices.Clip(b.strategies),
		days: b.days.publish(), observed: b.observed.publish(), reports: b.reports.publish(),
		portfolio: b.portfolio.projection(), ledger: b.ledger.publish(), dayResults: b.dayResults.publish(), facts: b.facts.clip(), accounted: b.accounted,
		backing: runtimeBacking{index: b.index, records: b.records, strategies: b.strategies},
	}
}

// operationGeneration is the Operation Log of this Reader's mode up to the
// table tail, kept as the structures above.
type operationGeneration struct {
	key     generationKey
	id      uint64
	lineage uint64
	// rows counts every row of the mode, accepted or not.
	rows       int64
	warned     operationWarnings
	groups     map[string]*operationGroup
	days       map[string]*operationDay
	empty      []operationEvent
	strategies map[string]strategyIdentity
	cycleDates map[string]string
	observed   map[string]bool
	// commands are the command stage folds (status_facts.go).
	commands map[string]commandFold
	// stray are the session rows whose trading_date is not a canonical date
	// (straySession), in sequence order.
	stray     []straySession
	accounted int64
	// emptyBacking is empty at full capacity, for the next builder.
	emptyBacking []operationEvent
}

// operationGroup is every row with one trading_date value, accepted or not:
// the rows an on-demand load selects with idx_operation_log_day.
type operationGroup struct {
	owner    uint64
	rows     int
	digest   [8]byte
	failures operationFailureFold
	// sessionRows counts the paper-day.session rows by their raw stage,
	// accepted or not: evidence of a Paper day session outside the Portfolio
	// ledger (non_portfolio_sources.go).
	sessionRows int
}

// operationDay is one history date (operationEventDate) of the accepted rows.
type operationDay struct {
	owner          uint64
	agg            operationDayAggregate
	agent          []operationEvent
	timelineItems  int
	timelineLatest time.Time
}

// operationWarnings records which acquisition warnings the rows produced.
type operationWarnings struct {
	timestamp, details, mode, tradingDate bool
}

func (w *operationWarnings) add(code string) {
	switch code {
	case "operation_log_timestamp_invalid":
		w.timestamp = true
	case "operation_log_details_invalid":
		w.details = true
	case "operation_log_mode_mismatch":
		w.mode = true
	case "operation_log_trading_date_invalid":
		w.tradingDate = true
	}
}

func (w operationWarnings) list() []string {
	warnings := []string{}
	if w.timestamp {
		warnings = append(warnings, "operation_log_timestamp_invalid")
	}
	if w.details {
		warnings = append(warnings, "operation_log_details_invalid")
	}
	if w.mode {
		warnings = append(warnings, "operation_log_mode_mismatch")
	}
	if w.tradingDate {
		warnings = append(warnings, "operation_log_trading_date_invalid")
	}
	return warnings
}

// chainGroupDigest continues a group's digest with one row's digest; rows are
// chained in sequence order.
func chainGroupDigest(previous [8]byte, row [sha256.Size]byte) [8]byte {
	var input [8 + sha256.Size]byte
	copy(input[:8], previous[:])
	copy(input[8:], row[:])
	return rowPrefix(sha256.Sum256(input[:]))
}

type operationBuilder struct {
	owner      uint64
	rows       int64
	warned     operationWarnings
	groups     cowMap[string, *operationGroup]
	days       cowMap[string, *operationDay]
	empty      []operationEvent
	strategies cowMap[string, strategyIdentity]
	cycleDates cowMap[string, string]
	observed   cowMap[string, bool]
	commands   cowMap[string, commandFold]
	stray      []straySession
	accounted  int64
	budget     int64
}

func newOperationBuilder(budget int64) *operationBuilder {
	return &operationBuilder{owner: nextBuilderStamp(), groups: newCowMap[string, *operationGroup](), days: newCowMap[string, *operationDay](),
		strategies: newCowMap[string, strategyIdentity](), cycleDates: newCowMap[string, string](), observed: newCowMap[string, bool](),
		commands: newCowMap[string, commandFold](), accounted: operationGenerationBaseBytes, budget: budget}
}

func continueOperationBuilder(base *operationGeneration, budget int64) *operationBuilder {
	return &operationBuilder{owner: nextBuilderStamp(), rows: base.rows, warned: base.warned,
		groups: sharedCowMap(base.groups), days: sharedCowMap(base.days), empty: base.emptyBacking[:len(base.empty)],
		strategies: sharedCowMap(base.strategies), cycleDates: sharedCowMap(base.cycleDates), observed: sharedCowMap(base.observed),
		commands: sharedCowMap(base.commands), stray: base.stray[:len(base.stray):len(base.stray)], accounted: base.accounted, budget: budget}
}

func (b *operationBuilder) group(tradingDate string) *operationGroup {
	group, found := b.groups.get(tradingDate)
	switch {
	case !found:
		group = &operationGroup{owner: b.owner}
		b.groups.set(tradingDate, group)
		b.accounted += operationGroupBytes + int64(len(tradingDate))
	case group.owner != b.owner:
		copied := *group
		copied.owner = b.owner
		copied.failures = group.failures.clone()
		b.groups.set(tradingDate, &copied)
		group = &copied
	}
	return group
}

func (b *operationBuilder) day(date string) *operationDay {
	day, found := b.days.get(date)
	switch {
	case !found:
		day = &operationDay{owner: b.owner}
		b.days.set(date, day)
		b.accounted += operationDayBytes + int64(len(date))
	case day.owner != b.owner:
		copied := *day
		copied.owner = b.owner
		copied.agent = slices.Clip(day.agent)
		b.days.set(date, &copied)
		day = &copied
	}
	return day
}

// add folds one row of the mode. It fails only when the generation would
// exceed its budget.
func (b *operationBuilder) add(row operationRow) error {
	b.rows++
	group := b.group(row.tradingDate)
	group.rows++
	group.digest = chainGroupDigest(group.digest, operationRowDigest(row))
	if row.paperDaySession() {
		group.sessionRows++
		if !validDate(row.tradingDate) {
			b.stray = append(b.stray, newStraySession(row))
			b.accounted += straySessionBytes
		}
	}
	event, warning, keep := row.classify()
	b.warned.add(warning)
	if !keep {
		return b.checkBudget()
	}
	before := len(group.failures.latest)
	if group.failures.add(&event, row.tradingDate) && len(group.failures.latest) > before {
		b.accounted += failureEntryBytes
	}
	b.accounted += addCommand(&b.commands, &event)
	date := operationEventDate(event)
	if date != "" {
		day := b.day(date)
		day.agg.add(&event)
		if operationAffectsAgent(&event) {
			day.agent = append(day.agent, event)
			b.accounted += operationEventBytes(&event, len(row.details))
		}
		if _, ok := operationTimelineStage(event.stage, event.details); ok {
			day.timelineItems++
			if event.at.After(day.timelineLatest) {
				day.timelineLatest = event.at
			}
		}
		if _, err := parseHistoryDate(date); err == nil {
			if _, seen := b.observed.get(date); !seen {
				b.observed.set(date, true)
				b.accounted += observedDateBytes
			}
		}
	}
	if event.tradingDate == "" {
		// An on-demand load selects rows by trading_date; these rows belong
		// to the date of their occurred_at, so they are kept.
		b.empty = append(b.empty, event)
		b.accounted += operationEventBytes(&event, len(row.details))
	}
	if event.cycleID != "" {
		if id := stringValue(event.details, "strategy_id"); id != "" {
			if _, found := b.strategies.get(event.cycleID); !found {
				b.accounted += strategyIdentityBytes + int64(len(event.cycleID))
			}
			b.strategies.own()
			addStrategyUse(b.strategies.m, event.cycleID, id, stringValue(event.details, "strategy_version"), event.at)
		}
		if current, found := b.cycleDates.get(event.cycleID); date > current {
			if !found {
				b.accounted += cycleDateBytes + int64(len(event.cycleID))
			}
			b.cycleDates.set(event.cycleID, date)
		}
	}
	return b.checkBudget()
}

func (b *operationBuilder) checkBudget() error {
	if b.accounted > b.budget {
		return overBudgetError{part: "operation log", bytes: b.accounted}
	}
	return nil
}

func (b *operationBuilder) generation(key generationKey, id, lineage uint64) *operationGeneration {
	return &operationGeneration{
		key: key, id: id, lineage: lineage, rows: b.rows, warned: b.warned,
		groups: b.groups.publish(), days: b.days.publish(), empty: slices.Clip(b.empty),
		strategies: b.strategies.publish(), cycleDates: b.cycleDates.publish(), observed: b.observed.publish(),
		commands: b.commands.publish(), stray: slices.Clip(b.stray), accounted: b.accounted, emptyBacking: b.empty,
	}
}

// decodeJSON is json.Unmarshal of a payload string, reporting success.
func decodeJSON(payload string, value any) bool {
	return json.Unmarshal([]byte(payload), value) == nil
}
