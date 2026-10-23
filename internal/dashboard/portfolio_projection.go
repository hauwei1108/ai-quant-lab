package dashboard

import (
	"context"
	"encoding/json"
	"slices"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const portfolioPaperCapitalTWD = 200_000.0

type portfolioPNL struct {
	todayRealized, todayFees                float64
	cumulativeRealized, cumulativeFees      float64
	unrealized                              *float64
	todayNet, cumulativeNet                 *float64
	asOf                                    *time.Time
	currentDayObserved, currentDayCompleted bool
	// baseline is the total at the last entry dated before the requested
	// date (nil when none); lots, pending and account are the folded book's
	// lots, pending intent and latest verified account (the mark).
	baseline *float64
	lots     int
	pending  bool
	// account is the mark: the latest verified account recorded at or after
	// the last change of the folded book (portfolioCumulative.markAccount).
	account *multidaypaper.AccountSnapshot
}

type portfolioLedgerPayload struct {
	Schema     int                              `json:"portfolio_ledger_schema_version"`
	Ledger     opsruntime.PortfolioLedger       `json:"ledger"`
	Reason     string                           `json:"reason"`
	Transition opsruntime.PortfolioLedgerUpdate `json:"transition"`
}

// portfolioLedgerEntry is one decodable, schema-valid paper.portfolio_ledger
// event with the exchange trading date its cycle belongs to.
type portfolioLedgerEntry struct {
	event   *runtimeEvent
	date    string
	payload portfolioLedgerPayload
}

func decodePortfolioLedgerEntry(event *runtimeEvent) (portfolioLedgerEntry, bool) {
	if event.eventType != "paper.portfolio_ledger" {
		return portfolioLedgerEntry{}, false
	}
	logicalDate := portfolioCycleDate(event.cycleID)
	if logicalDate == "" {
		return portfolioLedgerEntry{}, false
	}
	payload, decoded := decodePortfolioLedgerPayload(event)
	return portfolioLedgerEntryOf(event, logicalDate, payload, decoded)
}

// decodePortfolioLedgerPayload decodes a ledger event's payload; decoded is
// whether json.Unmarshal succeeded.
func decodePortfolioLedgerPayload(event *runtimeEvent) (portfolioLedgerPayload, bool) {
	var payload portfolioLedgerPayload
	return payload, json.Unmarshal([]byte(event.payload), &payload) == nil
}

// portfolioLedgerEntryOf applies the entry rules to a decoded payload.
func portfolioLedgerEntryOf(event *runtimeEvent, date string, payload portfolioLedgerPayload, decoded bool) (portfolioLedgerEntry, bool) {
	if !decoded || payload.Schema != 1 || payload.Ledger.Revision == 0 || payload.Ledger.State.Validate() != nil {
		return portfolioLedgerEntry{}, false
	}
	return portfolioLedgerEntry{event: event, date: date, payload: payload}, true
}

// portfolioCumulative is the part of the ledger fold that does not depend on
// the requested date: only on which entries were folded, in sequence order.
type portfolioCumulative struct {
	latest, previous opsruntime.PortfolioLedger
	latestAccount    *multidaypaper.AccountSnapshot
	// accountPricesBook is whether latestAccount was recorded at or after the
	// last entry that changed the book (the first row, an open or a close).
	accountPricesBook                  bool
	currentTotal                       *float64
	cumulativeRealized, cumulativeFees float64
	asOf                               *time.Time
	latestDate, latestReason           string
	found                              bool
}

// portfolioStep carries what folding one entry produced for the date-dependent
// part of the fold.
type portfolioStep struct {
	closed      bool
	held        multidaypaper.FilledPosition
	gross, fees float64
	totalOK     bool
	total       float64
}

func (c *portfolioCumulative) advance(entry *portfolioLedgerEntry) portfolioStep {
	var step portfolioStep
	payload := &entry.payload
	c.previous, c.latest = c.latest, payload.Ledger
	c.latestDate, c.latestReason = entry.date, payload.Reason
	c.found = true
	switch payload.Reason {
	case "initial_reconciliation", "confirmed_open", "confirmed_close":
		c.accountPricesBook = false
	}
	if account := portfolioTransitionAccount(*payload); account != nil && account.EquityVerified && account.Reconciled {
		copy := *account
		c.latestAccount = &copy
		c.accountPricesBook = true
	}
	if payload.Reason == "confirmed_close" && payload.Transition.Close != nil {
		if held, ok := portfolioClosedLot(c.previous, *payload.Transition.Close); ok {
			gross, fees := portfolioClosedPNL(held, payload.Transition.Close.ExitPricePoints)
			c.cumulativeRealized += gross
			c.cumulativeFees += fees
			step.closed, step.held, step.gross, step.fees = true, held, gross, fees
		}
	}
	if total, ok := portfolioTotalNet(c.latest, c.latestAccount); ok {
		value := total
		c.currentTotal = &value
		step.totalOK, step.total = true, total
	}
	if !entry.event.createdAt.IsZero() {
		c.asOf = timePtr(entry.event.createdAt)
	}
	return step
}

// markAccount is the latest verified account recorded at or after the last
// change of the folded book, or nil: an older one priced another set of lots
// (ledgerFold.markSnapshot over the same entries).
func (c *portfolioCumulative) markAccount() *multidaypaper.AccountSnapshot {
	if !c.accountPricesBook {
		return nil
	}
	return c.latestAccount
}

// portfolioDay is the part of the fold that depends on the requested date.
type portfolioDay struct {
	observed, completed bool
	realized, fees      float64
	trades              []TradeView
	filled              bool
	baseline            *float64
}

func (d *portfolioDay) apply(entry *portfolioLedgerEntry, step portfolioStep, requestedDate string) {
	payload := &entry.payload
	if entry.date == requestedDate {
		d.observed = true
		d.completed = d.completed || payload.Reason == "completed_trading_date"
		if payload.Reason == "confirmed_open" && payload.Transition.Open != nil {
			d.trades = append(d.trades, portfolioOpenTrade(*entry.event, *payload.Transition.Open, payload.Ledger.State))
			d.filled = true
		}
		if step.closed {
			d.realized += step.gross
			d.fees += step.fees
			d.trades = append(d.trades, portfolioCloseTrade(*entry.event, step.held, *payload.Transition.Close, step.gross, step.fees))
			d.filled = true
		}
	}
	if step.totalOK && entry.date < requestedDate {
		baseline := step.total
		d.baseline = &baseline
	}
}

// portfolioProjection folds every ledger event of one acquisition once. The
// view for a requested date R is the fold, in sequence order, of the entries
// dated on or before R. Every entry before the first entry dated after R is
// part of that fold, so the shared fold at that point (a record) is exact for
// R; only entries that arrive after a later-dated entry (late entries) need a
// per-date continuation, and they are kept decoded for it.
//
// A projection is immutable once built: an Evidence generation shares it with
// every request, and portfolioProjectionBuilder continues it copy-on-write.
type portfolioProjection struct {
	canceled bool
	count    int
	records  []portfolioRecord
	final    portfolioCumulative
	days     map[string]*portfolioDaySeed
	late     []portfolioLateEntry
}

// portfolioRecord is an entry dated after every earlier entry, with the shared
// fold just before it.
type portfolioRecord struct {
	index  int
	date   string
	before portfolioCumulative
}

// portfolioDaySeed holds the contributions of a date's in-order entries and the
// last known total before the first of them. owner is the builder that may
// still change it; any other builder copies it first.
type portfolioDaySeed struct {
	owner  uint64
	first  int
	before *float64
	day    portfolioDay
}

type portfolioLateEntry struct {
	index   int
	entry   portfolioLedgerEntry
	totalOK bool
	total   float64
}

// portfolioProjectionBuilder continues a projection one event at a time, in
// sequence order. It never changes the projection it started from: the
// records and late entries it shares are capped, and the date map and every
// seed are copied before their first change.
type portfolioProjectionBuilder struct {
	owner   uint64
	count   int
	maxDate string
	shared  portfolioCumulative
	records []portfolioRecord
	days    cowMap[string, *portfolioDaySeed]
	late    []portfolioLateEntry
	// bytes is the accounted size of what add retained (cache_budget.go).
	bytes int64
}

func newPortfolioProjectionBuilder(base *portfolioProjection, owner uint64) *portfolioProjectionBuilder {
	builder := &portfolioProjectionBuilder{owner: owner, days: newCowMap[string, *portfolioDaySeed]()}
	if base == nil {
		return builder
	}
	builder.count, builder.shared = base.count, base.final
	builder.records = base.records[:len(base.records):len(base.records)]
	builder.late = base.late[:len(base.late):len(base.late)]
	if len(base.records) > 0 {
		builder.maxDate = base.records[len(base.records)-1].date
	}
	builder.days = sharedCowMap(base.days)
	return builder
}

// add folds one Runtime event; events that are not decodable Portfolio
// ledger entries leave the projection unchanged. The kept entry points at a
// copy of the event without its payload and hashes.
func (b *portfolioProjectionBuilder) add(event *runtimeEvent) {
	if entry, ok := decodePortfolioLedgerEntry(event); ok {
		b.addEntry(event, entry)
	}
}

// addEntry folds an entry decoded from event.
func (b *portfolioProjectionBuilder) addEntry(event *runtimeEvent, entry portfolioLedgerEntry) {
	entry.event = &runtimeEvent{sequence: event.sequence, eventID: event.eventID, eventType: event.eventType, releaseID: event.releaseID, cycleID: event.cycleID, scheduleID: event.scheduleID, createdAt: event.createdAt}
	index := b.count
	b.count++
	late := index > 0 && entry.date < b.maxDate
	if index == 0 || entry.date > b.maxDate {
		b.records = append(b.records, portfolioRecord{index: index, date: entry.date, before: b.shared})
		b.maxDate = entry.date
		b.bytes += portfolioRecordBytes(b.shared)
	}
	var seed *portfolioDaySeed
	if !late {
		seed = b.seed(entry.date)
		if seed == nil {
			seed = &portfolioDaySeed{owner: b.owner, first: index, before: b.shared.currentTotal}
			b.days.set(entry.date, seed)
			b.bytes += portfolioSeedBytes
		}
	}
	step := b.shared.advance(&entry)
	if late {
		b.late = append(b.late, portfolioLateEntry{index: index, entry: entry, totalOK: step.totalOK, total: step.total})
		b.bytes += portfolioLateBytes(event)
	} else {
		trades := len(seed.day.trades)
		seed.day.apply(&entry, step, entry.date)
		b.bytes += int64(len(seed.day.trades)-trades) * tradeViewBytes
	}
}

// seed returns the builder's own copy of a date's seed, or nil.
func (b *portfolioProjectionBuilder) seed(date string) *portfolioDaySeed {
	seed, found := b.days.get(date)
	if !found {
		return nil
	}
	if seed.owner != b.owner {
		copied := *seed
		copied.owner = b.owner
		copied.day.trades = slices.Clip(seed.day.trades)
		b.days.set(date, &copied)
		seed = &copied
	}
	return seed
}

// projection publishes the builder's state. The builder must not be used
// afterwards.
func (b *portfolioProjectionBuilder) projection() *portfolioProjection {
	return &portfolioProjection{count: b.count, records: slices.Clip(b.records), final: b.shared, days: b.days.publish(), late: slices.Clip(b.late)}
}

// fold returns the ledger fold for requestedDate: every entry dated on or
// before it, in sequence order, exactly as a fold over only those entries.
func (p *portfolioProjection) fold(requestedDate string) (portfolioCumulative, portfolioDay) {
	end, state := p.count, p.final
	if at := sort.Search(len(p.records), func(i int) bool { return p.records[i].date > requestedDate }); at < len(p.records) {
		end, state = p.records[at].index, p.records[at].before
	}
	var day portfolioDay
	if seed := p.days[requestedDate]; seed != nil {
		day = seed.day
		day.trades = slices.Clip(day.trades)
		day.baseline = seed.before
		for _, late := range p.late {
			if late.index > seed.first && late.index < end && late.entry.date < requestedDate && late.totalOK {
				baseline := late.total
				day.baseline = &baseline
			}
		}
	} else {
		day.baseline = state.currentTotal
	}
	for index := range p.late {
		late := &p.late[index]
		if late.index < end || late.entry.date > requestedDate {
			continue
		}
		step := state.advance(&late.entry)
		day.apply(&late.entry, step, requestedDate)
	}
	return state, day
}

// applyPortfolio adds the Portfolio ledger fold of requestedDate. On a date
// the ledger can no longer be trusted (untrusted) only the trusted rows'
// trades are listed: no Portfolio P&L or position is derived.
func (d *agentData) applyPortfolio(ctx context.Context, projection *portfolioProjection, requestedDate string, untrusted bool) {
	if projection == nil || projection.canceled || ctx.Err() != nil {
		return
	}
	latest, day := projection.fold(requestedDate)
	d.trades = append(d.trades, day.trades...)
	d.hasObservedFill = d.hasObservedFill || day.filled
	if untrusted {
		d.portfolioUntrusted = true
		return
	}
	if !latest.found {
		return
	}
	mark := latest.markAccount()
	pnl := &portfolioPNL{todayRealized: day.realized, todayFees: day.fees, cumulativeRealized: latest.cumulativeRealized, cumulativeFees: latest.cumulativeFees, asOf: latest.asOf, currentDayObserved: day.observed, currentDayCompleted: day.completed,
		baseline: day.baseline, lots: len(latest.latest.State.Positions), pending: latest.latest.Pending != nil, account: mark}
	if len(latest.latest.State.Positions) == 0 {
		zero := 0.0
		pnl.unrealized = &zero
	} else if mark != nil {
		value := float64(mark.VerifiedEquityTWD) - portfolioPaperCapitalTWD - latest.latest.State.RealizedPNLTWD
		pnl.unrealized = &value
	}
	if latest.currentTotal != nil {
		value := *latest.currentTotal
		pnl.cumulativeNet = &value
		base := 0.0
		if day.baseline != nil {
			base = *day.baseline
		}
		today := value - base
		pnl.todayNet = &today
	}
	d.portfolioPNL = pnl
	d.positions = append(d.positions, portfolioPosition(latest.latest, mark, pnl.unrealized, pnl.asOf))
	if latest.latestDate == requestedDate && len(latest.latest.State.Positions) == 0 && latest.latest.Pending == nil {
		d.explicitCash = d.explicitCash || len(d.trades) == 0
		d.completed = d.completed || latest.latestReason == "completed_trading_date"
	}
}

func portfolioTransitionAccount(payload portfolioLedgerPayload) *multidaypaper.AccountSnapshot {
	if payload.Transition.Account != nil {
		return payload.Transition.Account
	}
	if payload.Transition.Open != nil {
		return &payload.Transition.Open.After
	}
	if payload.Transition.Close != nil {
		return &payload.Transition.Close.After
	}
	return nil
}

func portfolioCycleDate(cycleID string) string {
	const prefix = "agent-paper-"
	if !strings.HasPrefix(cycleID, prefix) || len(cycleID) != len(prefix)+8 {
		return ""
	}
	raw := strings.TrimPrefix(cycleID, prefix)
	parsed, err := time.Parse("20060102", raw)
	if err != nil {
		return ""
	}
	return parsed.Format(time.DateOnly)
}

func portfolioTotalNet(ledger opsruntime.PortfolioLedger, account *multidaypaper.AccountSnapshot) (float64, bool) {
	if len(ledger.State.Positions) == 0 {
		return ledger.State.RealizedPNLTWD, true
	}
	if account == nil || !account.EquityVerified || !account.Reconciled {
		return 0, false
	}
	return float64(account.VerifiedEquityTWD) - portfolioPaperCapitalTWD, true
}

// portfolioPosition is the Portfolio book's position with the account mark
// (account, nil without one) that prices it. Its unrealized value is not yet
// checked against the mark's age: dashboardData.choosePosition does that for
// the requested date. A held book is as of the mark's capture, not the time
// of the latest ledger row (at), and names that capture as its mark; a flat
// book's 0 is proven by the ledger, not by a snapshot, so it names none.
func portfolioPosition(ledger opsruntime.PortfolioLedger, account *multidaypaper.AccountSnapshot, unrealized *float64, at *time.Time) positionEvidence {
	positions := ledger.State.Positions
	result := positionEvidence{known: true, portfolio: true, cycleID: "portfolio", source: "runtime_evidence", at: at, asOf: at, unrealized: unrealized, verified: account != nil && account.EquityVerified && account.Reconciled && ledger.Pending == nil}
	if len(positions) > 0 && account != nil && !account.CapturedAt.IsZero() {
		result.asOf = timePtr(account.CapturedAt)
		result.markCapturedAt, result.markBasis = timePtr(account.CapturedAt), markBasisAccountSnapshot
	}
	product := "TMF"
	result.product = &product
	if len(positions) == 0 {
		direction := "flat"
		result.direction = &direction
		return result
	}
	result.contracts = len(positions)
	first := positions[0]
	direction := "long"
	if first.Risk.Side == multidaypaper.Short {
		direction = "short"
	}
	result.direction = &direction
	contract := first.Risk.ContractID
	sameContract, sameSide := true, true
	for _, held := range positions[1:] {
		sameContract = sameContract && held.Risk.ContractID == contract
		sameSide = sameSide && held.Risk.Side == first.Risk.Side
	}
	if sameContract {
		result.contract = &contract
	}
	if !sameSide {
		result.conflict = true
		result.verified = false
	}
	if len(positions) == 1 {
		result.entryPrice = float64Ptr(first.EntryPricePoints)
		result.stopPrice = float64Ptr(first.StopPricePoints)
		result.cycleID = first.EntryCycleID
	}
	return result
}

func portfolioClosedLot(ledger opsruntime.PortfolioLedger, close multidaypaper.CloseConfirmation) (multidaypaper.FilledPosition, bool) {
	for _, held := range ledger.State.Positions {
		if held.Risk.PositionID == close.PositionID && held.EntryOrderID == close.EntryOrderID && held.Risk.Lane == close.Lane {
			return held, true
		}
	}
	return multidaypaper.FilledPosition{}, false
}

func portfolioClosedPNL(held multidaypaper.FilledPosition, exit float64) (float64, float64) {
	sign := 1.0
	if held.Risk.Side == multidaypaper.Short {
		sign = -1
	}
	return sign * (exit - held.EntryPricePoints) * 10, held.CostsTWD
}

// portfolioOpenTrade is the entry trade of a confirmed open. The lot's side,
// contract and quantity come from the ledger state the row recorded: the
// fill's own Risk copy is empty in production.
func portfolioOpenTrade(event runtimeEvent, confirmation opsruntime.PortfolioOpenConfirmation, state multidaypaper.Ledger) TradeView {
	held := confirmation.Fill
	for _, lot := range state.Positions {
		if lot.EntryOrderID == held.EntryOrderID {
			held.Risk = lot.Risk
		}
	}
	product, contract := "TMF", held.Risk.ContractID
	side, direction := "Buy", "long"
	if held.Risk.Side == multidaypaper.Short {
		side, direction = "Sell", "short"
	}
	quantity, price := held.Risk.Contracts, held.EntryPricePoints
	return TradeView{ID: held.EntryOrderID, Product: &product, Contract: &contract, Effect: "entry", Side: &side, Direction: &direction, Quantity: &quantity, PriceTWD: &price, Status: "filled", At: event.createdAt, CycleID: held.EntryCycleID, Source: "runtime_evidence", portfolio: true}
}

func portfolioCloseTrade(event runtimeEvent, held multidaypaper.FilledPosition, close multidaypaper.CloseConfirmation, gross, fees float64) TradeView {
	product, contract := "TMF", held.Risk.ContractID
	side, direction := "Sell", "long"
	if held.Risk.Side == multidaypaper.Short {
		side, direction = "Buy", "short"
	}
	quantity, price := close.FilledQuantity, close.ExitPricePoints
	return TradeView{ID: close.CloseOrderID, Product: &product, Contract: &contract, Effect: "exit", Side: &side, Direction: &direction, Quantity: &quantity, PriceTWD: &price, RealizedPNLTWD: &gross, FeeTWD: &fees, Status: "filled", At: close.FilledAt, CycleID: event.cycleID, Source: "runtime_evidence", portfolio: true}
}
