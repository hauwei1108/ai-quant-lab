package dashboard

import (
	"slices"
	"time"
	"unsafe"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// The ledger fold is the trusted part of the Portfolio ledger, folded once per
// row in sequence order inside the Runtime generation (evidence_ingest.go):
//
//   - Every paper.portfolio_ledger row is replayed on the previous trusted row
//     (ledger_replay.go). The first row that fails, or the first row that
//     breaks the Runtime hash chain, sets the cutoff; no later row is trusted,
//     whatever it says, because the store is append-only and every later row
//     may depend on it.
//   - Per cycle trading day it keeps the day's trusted row count and the
//     book before its first and after its last trusted row; the end-of-day
//     markers by trading date; the open lots' entry rows; the closed round
//     trips; and the order actions (intents, confirmations, cancellations).
//
// The fold is a pure function of the rows in sequence order, so appending rows
// to a generation equals folding every row in one pass. A published fold is
// immutable: the builder copies its maps and per-day entries before changing
// them and appends only beyond every published slice length.

// ledgerCutoff is where trust in the ledger ends: the first untrusted
// sequence, why, and the first cycle trading day whose financial values can no
// longer be proven.
type ledgerCutoff struct {
	seq      int64
	reason   string
	cycleDay string
}

// ledgerRev1 is the trusted revision 1 (the start of the 200k model ledger).
type ledgerRev1 struct {
	seq      int64
	cycleDay string
	realized float64
}

// ledgerLatest is the latest trusted row.
type ledgerLatest struct {
	seq       int64
	revision  uint64
	cycleID   string
	releaseID string
	createdAt time.Time
	ledger    opsruntime.PortfolioLedger
}

// ledgerSnapshotRef is the latest verified and reconciled account recorded by
// a trusted row.
type ledgerSnapshotRef struct {
	seq     int64
	account multidaypaper.AccountSnapshot
}

// ledgerDay is one cycle trading day's trusted rows.
type ledgerDay struct {
	owner              uint64
	rows               int
	firstSeq, lastSeq  int64
	beforeFirstDayLot  bool
	beforeFirstPending bool
	endDayLot          bool
	endPending         bool
	endLots            int
}

// lotKey identifies a lot: day and night lots have different entry orders.
type lotKey struct {
	lane, positionID, entryOrderID string
}

// openMeta is a held lot's confirmed_open row.
type openMeta struct {
	openSeq         int64
	entryRecordedAt time.Time
}

// roundTrip is a closed lot: its fields come from the ledger state before the
// close, never from the fill's Risk copy.
type roundTrip struct {
	openSeq, closeSeq int64
	lot               multidaypaper.FilledPosition
	entryRecordedAt   time.Time
	// intentCycleID is the cycle of the close intent; its trading day is the
	// trip's exit day. confirmCycleDay is the cycle day of the row that
	// confirmed the close (later when the confirmation was late).
	intentCycleID   string
	exitDay         string
	confirmCycleDay string
	close           multidaypaper.CloseConfirmation
	realized, fee   float64
}

// ledgerAction is a trusted order row: an intent, a confirmation or a
// cancellation.
type ledgerAction struct {
	seq     int64
	at      time.Time
	cycleID string
	reason  string
}

type ledgerFold struct {
	cut            *ledgerCutoff
	rev1           *ledgerRev1
	latest         *ledgerLatest
	latestSnapshot *ledgerSnapshotRef
	trustedRows    int64
	maxCycleDay    string
	lastTrustedDay string
	days           map[string]*ledgerDay
	markers        map[string]int64
	opens          map[lotKey]openMeta
	trips          []roundTrip
	actions        []ledgerAction
	ring           snapshotRing
	// bookSeq is the latest trusted row that changed the lots (the first
	// row, an open or a close): an account snapshot recorded before it
	// priced another book.
	bookSeq int64
	// equity is the model account's equity series (equity_series.go).
	equity equitySeries
}

// emptyLedgerFold is the fold of no rows.
func emptyLedgerFold() *ledgerFold {
	return &ledgerFold{days: map[string]*ledgerDay{}, markers: map[string]int64{}, opens: map[lotKey]openMeta{}}
}

// trusted reports whether the fold trusts the ledger through its tail.
func (f *ledgerFold) trusted() bool { return f != nil && f.cut == nil }

// untrustedOn reports whether a cycle trading day is at or after the cutoff
// day, where no financial value can be proven.
func (f *ledgerFold) untrustedOn(date string) bool {
	if f == nil || f.cut == nil {
		return false
	}
	return f.cut.cycleDay == "" || date >= f.cut.cycleDay
}

// markSnapshot is the latest verified account recorded at or after the last
// change of the book, or nil: an older one priced another set of lots. The
// snapshot of the row that changed the book is the open's or close's After,
// which the replayed multidaypaper transitions accept only when it was
// captured at or after the fill and its net equals the new book.
func (f *ledgerFold) markSnapshot() *multidaypaper.AccountSnapshot {
	if f == nil || f.latestSnapshot == nil || f.latestSnapshot.seq < f.bookSeq {
		return nil
	}
	account := f.latestSnapshot.account
	return &account
}

// latestState is the latest trusted ledger (zero without trusted rows).
func (f *ledgerFold) latestState() (opsruntime.PortfolioLedger, bool) {
	if f == nil || f.latest == nil {
		return opsruntime.PortfolioLedger{}, false
	}
	return f.latest.ledger, true
}

type ledgerFoldBuilder struct {
	owner uint64
	fold  ledgerFold
	days  cowMap[string, *ledgerDay]
	marks cowMap[string, int64]
	opens cowMap[lotKey, openMeta]
	// bytes is the accounted size of what the builder retained, apart from
	// the equity series, which has a budget of its own.
	bytes  int64
	equity equityBuilder
}

func newLedgerFoldBuilder(base *ledgerFold, owner uint64) *ledgerFoldBuilder {
	builder := &ledgerFoldBuilder{owner: owner}
	if base == nil {
		builder.days, builder.marks, builder.opens = newCowMap[string, *ledgerDay](), newCowMap[string, int64](), newCowMap[lotKey, openMeta]()
		builder.bytes = ledgerFoldBaseBytes
		builder.equity = newEquityBuilder(nil)
		return builder
	}
	builder.equity = newEquityBuilder(&base.equity)
	builder.fold = *base
	builder.fold.trips = base.trips[:len(base.trips):len(base.trips)]
	builder.fold.actions = base.actions[:len(base.actions):len(base.actions)]
	builder.fold.ring = base.ring.clone()
	builder.days, builder.marks, builder.opens = sharedCowMap(base.days), sharedCowMap(base.markers), sharedCowMap(base.opens)
	return builder
}

// cutChain records a Runtime hash-chain break at firstInvalidSeq; it is a
// no-op once the fold is cut. The cutoff day is the last trusted row's.
func (b *ledgerFoldBuilder) cutChain(firstInvalidSeq int64) {
	if b.fold.cut != nil {
		return
	}
	b.fold.cut = &ledgerCutoff{seq: firstInvalidSeq, reason: ledgerCutChainBreak, cycleDay: b.fold.lastTrustedDay}
}

// add replays one paper.portfolio_ledger row and reports whether it is
// trusted. The first failure cuts the fold; no later row is trusted.
func (b *ledgerFoldBuilder) add(event *runtimeEvent, payload portfolioLedgerPayload, decoded bool) bool {
	if b.fold.cut != nil {
		return false
	}
	var prev *trustedLedger
	if b.fold.latest != nil {
		prev = &trustedLedger{seq: b.fold.latest.seq, ledger: b.fold.latest.ledger}
	}
	recorded, failure := replayLedgerRow(prev, event, payload, decoded, &b.fold.ring)
	if failure != "" {
		// The failing row's cycle is not verified either: it may be a late
		// row of the last trusted day, so the cutoff day is never later than
		// that day (conservative on purpose; the day stays unknown even when
		// it had its marker).
		day := portfolioCycleDate(event.cycleID)
		if day == "" || b.fold.lastTrustedDay != "" && day > b.fold.lastTrustedDay {
			day = b.fold.lastTrustedDay
		}
		b.fold.cut = &ledgerCutoff{seq: event.sequence, reason: failure, cycleDay: day}
		return false
	}
	b.apply(prev, event, payload, recorded)
	return true
}

func (b *ledgerFoldBuilder) day(date string) (*ledgerDay, bool) {
	day, found := b.days.get(date)
	switch {
	case !found:
		day = &ledgerDay{owner: b.owner}
		b.days.set(date, day)
		b.bytes += ledgerDayBytes
		return day, true
	case day.owner != b.owner:
		copied := *day
		copied.owner = b.owner
		b.days.set(date, &copied)
		day = &copied
	}
	return day, false
}

func (b *ledgerFoldBuilder) apply(prev *trustedLedger, event *runtimeEvent, payload portfolioLedgerPayload, recorded opsruntime.PortfolioLedger) {
	date := portfolioCycleDate(event.cycleID)
	input := payload.Transition
	var previous opsruntime.PortfolioLedger
	if prev != nil {
		previous = prev.ledger
	}
	day, created := b.day(date)
	if created {
		day.firstSeq = event.sequence
		day.beforeFirstDayLot = len(previous.State.Book().Day) > 0
		day.beforeFirstPending = previous.Pending != nil
	}
	day.rows++
	day.lastSeq = event.sequence
	day.endDayLot = len(recorded.State.Book().Day) > 0
	day.endPending = recorded.Pending != nil
	day.endLots = len(recorded.State.Positions)
	switch payload.Reason {
	case "completed_trading_date":
		if _, found := b.marks.get(input.TradingDate); !found {
			b.marks.set(input.TradingDate, event.sequence)
			b.bytes += ledgerMarkerBytes
		}
	case "confirmed_open":
		for _, lot := range recorded.State.Positions {
			if lot.EntryOrderID == input.Open.Fill.EntryOrderID {
				b.opens.set(lotKey{lane: string(lot.Risk.Lane), positionID: lot.Risk.PositionID, entryOrderID: lot.EntryOrderID}, openMeta{openSeq: event.sequence, entryRecordedAt: event.createdAt})
				b.bytes += ledgerOpenBytes
			}
		}
	case "confirmed_close":
		closed := *input.Close
		for _, lot := range previous.State.Positions {
			if lot.Risk.Lane != closed.Lane {
				continue
			}
			key := lotKey{lane: string(lot.Risk.Lane), positionID: lot.Risk.PositionID, entryOrderID: lot.EntryOrderID}
			meta, _ := b.opens.get(key)
			b.opens.delete(key)
			trip := roundTrip{openSeq: meta.openSeq, closeSeq: event.sequence, lot: lot, entryRecordedAt: meta.entryRecordedAt, confirmCycleDay: date, close: closed}
			if previous.Pending != nil {
				trip.intentCycleID = previous.Pending.CycleID
				trip.exitDay = portfolioCycleDate(previous.Pending.CycleID)
			}
			trip.realized, trip.fee = portfolioClosedPNL(lot, closed.ExitPricePoints)
			b.fold.trips = append(b.fold.trips, trip)
			b.bytes += roundTripBytes(&trip)
		}
	}
	switch payload.Reason {
	case "authorized_order_intent", "confirmed_open", "confirmed_close", "cancelled_order_intent", "abandoned_unsubmitted_intent":
		b.fold.actions = append(b.fold.actions, ledgerAction{seq: event.sequence, at: event.createdAt, cycleID: event.cycleID, reason: payload.Reason})
		b.bytes += ledgerActionBytes + int64(len(event.cycleID))
	}
	switch payload.Reason {
	case "initial_reconciliation", "confirmed_open", "confirmed_close":
		b.fold.bookSeq = event.sequence
	}
	b.equity.addRow(previous, recorded, input, event.createdAt, date)
	b.fold.latest = &ledgerLatest{seq: event.sequence, revision: recorded.Revision, cycleID: event.cycleID, releaseID: event.releaseID, createdAt: event.createdAt, ledger: recorded}
	if account := portfolioTransitionAccount(payload); account != nil && account.EquityVerified && account.Reconciled {
		b.fold.latestSnapshot = &ledgerSnapshotRef{seq: event.sequence, account: *account}
	}
	if recorded.Revision == 1 {
		b.fold.rev1 = &ledgerRev1{seq: event.sequence, cycleDay: date, realized: recorded.State.RealizedPNLTWD}
	}
	b.fold.trustedRows++
	if date > b.fold.maxCycleDay {
		b.fold.maxCycleDay = date
	}
	b.fold.lastTrustedDay = date
	for _, snapshot := range transitionSnapshots(input) {
		b.fold.ring.remember(snapshot)
	}
}

// publish returns the immutable fold. The builder may continue afterwards:
// its maps are copied on their next change.
func (b *ledgerFoldBuilder) publish() *ledgerFold {
	fold := b.fold
	fold.days, fold.markers, fold.opens = b.days.publish(), b.marks.publish(), b.opens.publish()
	fold.trips = slices.Clip(b.fold.trips)
	fold.actions = slices.Clip(b.fold.actions)
	fold.ring = b.fold.ring.clone()
	fold.equity = b.equity.publish()
	return &fold
}

// Accounted sizes of the fold (cache_budget.go).
const (
	ledgerFoldBaseBytes = int64(unsafe.Sizeof(ledgerFold{})) + snapshotRingSize*(int64(unsafe.Sizeof(snapshotRingEntry{}))+mapEntryBytes+24) + 2048
	ledgerDayBytes      = mapEntryBytes + stringHeaderBytes + 10 + int64(unsafe.Sizeof(ledgerDay{}))
	ledgerMarkerBytes   = mapEntryBytes + stringHeaderBytes + 10 + 8
	ledgerOpenBytes     = mapEntryBytes + int64(unsafe.Sizeof(lotKey{})) + 192 + int64(unsafe.Sizeof(openMeta{}))
	ledgerActionBytes   = int64(unsafe.Sizeof(ledgerAction{}))
)

func roundTripBytes(trip *roundTrip) int64 {
	return int64(unsafe.Sizeof(roundTrip{})) + 1024 + int64(len(trip.intentCycleID)+len(trip.exitDay)+len(trip.confirmCycleDay)+len(trip.close.CloseOrderID)+len(trip.close.PositionID)+len(trip.close.EntryOrderID)+len(trip.close.FillEvidenceSHA)+len(trip.close.Reason))
}
