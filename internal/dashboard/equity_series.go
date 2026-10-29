package dashboard

import (
	"math"
	"time"
	"unsafe"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// The equity series is the 320k model account's equity as the trusted ledger
// rows recorded it, folded with the ledger (ledger_fold.go) and kept in
// columns: the time in Unix milliseconds, the equity in TWD, the index of the
// recording row's cycle trading day and two flags.
//
//   - verified_snapshot points are the verified and reconciled account
//     snapshots a row records: the Account of a snapshot row, the After of an
//     open or a close, and the Before of an open. Intent.Before is the account
//     the sync that wrote the preceding snapshot row read, so it adds nothing.
//     A snapshot already added (the series remembers the SnapshotIDs of its
//     recent points) is not added again. The time is CapturedAt and the value
//     VerifiedEquityTWD.
//   - flat_realized points follow every row that leaves no lot and no pending
//     order: floor(320000 + realized), the writer's own floor, at the row's
//     created_at.
//
// Each point carries whether the book was exposed (a lot held or an order
// pending) after it: a Before point by the previous row's book, the others by
// the row's new book. A row that leaves the book exposed without recording a
// point (an order intent) marks the next point exposed-before, so the stretch
// since the previous point counts as exposed. Consecutive unexposed points of
// equal value keep only the first and the last of the run (whatever their
// basis). Exposed points are all kept: the spacing between them is what shows
// a missed poll.
//
// The series has its own budget (equityBudget). Past it, collection stops and
// the equity route answers unavailable; the rest of the generation is
// unaffected. Points normally arrive in time order; one that does not marks
// the series unsorted, and a request then orders a copy.

// equityBudget bounds the equity columns of one generation, apart from the
// Runtime budget (cache_budget.go).
const equityBudget = 8 << 20

// equityRecentIDs is how many recent snapshot identities the series
// remembers: a repeated snapshot is the one an open's Before re-records.
const equityRecentIDs = 16

// equityPointBytes is the accounted size of one stored point.
const equityPointBytes = 8 + 4 + 2 + 1

const (
	// equityExposed: the book was exposed after the point.
	equityExposed uint8 = 1 << 0
	// equityFlatRealized: the point is a flat_realized one.
	equityFlatRealized uint8 = 1 << 1
	// equityExposedBefore: a row between the previous point and this one
	// left the book exposed without recording a point (an order intent).
	equityExposedBefore uint8 = 1 << 2
)

// equityCapacityExceeded is why a series stopped collecting.
const (
	equityCapacityExceeded = "equity_capacity_exceeded"
	equityValueOutOfRange  = "equity_value_out_of_range"
)

// equityColumns are the stored points, in arrival order.
type equityColumns struct {
	at    []int64
	value []int32
	day   []uint16
	flags []uint8
}

func (c equityColumns) clip() equityColumns {
	return equityColumns{at: c.at[:len(c.at):len(c.at)], value: c.value[:len(c.value):len(c.value)], day: c.day[:len(c.day):len(c.day)], flags: c.flags[:len(c.flags):len(c.flags)]}
}

func (c equityColumns) prefix(n int) equityColumns {
	return equityColumns{at: c.at[:n], value: c.value[:n], day: c.day[:n], flags: c.flags[:n]}
}

func (c *equityColumns) append(point equityPoint) {
	c.at = append(c.at, point.at)
	c.value = append(c.value, point.value)
	c.day = append(c.day, point.day)
	c.flags = append(c.flags, point.flags)
}

// equityPoint is one point of the series.
type equityPoint struct {
	at    int64
	value int32
	day   uint16
	flags uint8
}

func (p equityPoint) exposed() bool { return p.flags&equityExposed != 0 }

// exposedBefore reports exposure between the previous point and this one
// that no point recorded.
func (p equityPoint) exposedBefore() bool { return p.flags&equityExposedBefore != 0 }

// equitySeries is the published series. committed are the stored points;
// pending is the latest point, held back while it may still become the end
// of a run (hasPending). backing holds committed's arrays at full capacity
// for the next builder of the lineage.
type equitySeries struct {
	committed  equityColumns
	pending    equityPoint
	hasPending bool
	days       []string
	dayIndex   map[string]uint16
	unsorted   bool
	lastAt     int64
	// exposedSince: a row after the last point left the book exposed
	// without recording a point; the next point carries equityExposedBefore.
	exposedSince bool
	// recentIDs are the SnapshotIDs of the latest snapshot points (a ring).
	recentIDs  [equityRecentIDs]string
	recentNext int
	exceeded   string
	bytes      int64
	backing    equityColumns
	// daysBacking is days at full capacity.
	daysBacking []string
}

// count is the number of points of the series.
func (s *equitySeries) count() int {
	if s == nil {
		return 0
	}
	n := len(s.committed.at)
	if s.hasPending {
		n++
	}
	return n
}

// point returns the i-th point in arrival order.
func (s *equitySeries) point(i int) equityPoint {
	if i < len(s.committed.at) {
		return equityPoint{at: s.committed.at[i], value: s.committed.value[i], day: s.committed.day[i], flags: s.committed.flags[i]}
	}
	return s.pending
}

// dayName is the cycle trading day of a point.
func (s *equitySeries) dayName(point equityPoint) string {
	if int(point.day) < len(s.days) {
		return s.days[point.day]
	}
	return ""
}

// equityBuilder continues a series copy-on-write: committed columns are
// appended beyond every published length, the day table likewise and its
// index map is copied on its first change.
type equityBuilder struct {
	series   equitySeries
	cols     equityColumns
	days     []string
	dayIndex cowMap[string, uint16]
}

func newEquityBuilder(base *equitySeries) equityBuilder {
	if base == nil {
		return equityBuilder{dayIndex: newCowMap[string, uint16](), series: equitySeries{bytes: 0}}
	}
	builder := equityBuilder{series: *base, dayIndex: sharedCowMap(base.dayIndex)}
	n := len(base.committed.at)
	if base.backing.at != nil && len(base.backing.at) >= n {
		builder.cols = base.backing.prefix(n)
	} else {
		builder.cols = base.committed.clip()
	}
	if len(base.daysBacking) >= len(base.days) {
		builder.days = base.daysBacking[:len(base.days)]
	} else {
		builder.days = base.days[:len(base.days):len(base.days)]
	}
	return builder
}

// publish returns the series as a generation keeps it.
func (b *equityBuilder) publish() equitySeries {
	series := b.series
	series.committed = b.cols.clip()
	series.backing = b.cols
	series.days = b.days[:len(b.days):len(b.days)]
	series.daysBacking = b.days
	series.dayIndex = b.dayIndex.publish()
	return series
}

func (b *equityBuilder) stop(reason string) {
	b.series.exceeded = reason
	b.cols = equityColumns{}
	b.days = nil
	b.dayIndex = newCowMap[string, uint16]()
	b.series.hasPending = false
	b.series.bytes = 0
}

func (b *equityBuilder) dayOf(date string) (uint16, bool) {
	if index, found := b.dayIndex.get(date); found {
		return index, true
	}
	if len(b.days) >= math.MaxUint16 {
		return 0, false
	}
	index := uint16(len(b.days))
	b.days = append(b.days, date)
	b.dayIndex.set(date, index)
	b.series.bytes += mapEntryBytes + stringHeaderBytes + int64(len(date)) + int64(unsafe.Sizeof(uint16(0)))
	return index, true
}

// add adds one point, compressing runs of equal unexposed values.
func (b *equityBuilder) add(at time.Time, value int64, date string, flags uint8) {
	if b.series.exceeded != "" {
		return
	}
	if value < math.MinInt32 || value > math.MaxInt32 {
		b.stop(equityValueOutOfRange)
		return
	}
	day, ok := b.dayOf(date)
	if !ok {
		b.stop(equityCapacityExceeded)
		return
	}
	if b.series.exposedSince {
		flags |= equityExposedBefore
		b.series.exposedSince = false
	}
	point := equityPoint{at: at.UnixMilli(), value: int32(value), day: day, flags: flags}
	// Once a point was added one is always pending, so hasPending says
	// whether the series has any point.
	if b.series.hasPending && point.at < b.series.lastAt {
		b.series.unsorted = true
	}
	if point.at > b.series.lastAt || !b.series.hasPending {
		b.series.lastAt = point.at
	}
	if b.series.hasPending {
		pending := b.series.pending
		n := len(b.cols.at)
		inRun := !pending.exposed() && !point.exposed() && !point.exposedBefore() && pending.value == point.value
		startStored := n > 0 && b.cols.flags[n-1]&equityExposed == 0 && !pending.exposedBefore() && b.cols.value[n-1] == pending.value
		if inRun && startStored {
			// pending is inside the run: the new point is its end.
			b.series.pending = point
			return
		}
		b.cols.append(pending)
		b.series.bytes += equityPointBytes
	}
	b.series.pending, b.series.hasPending = point, true
	if b.series.bytes > equityBudget {
		b.stop(equityCapacityExceeded)
	}
}

// recent reports whether a snapshot identity was added recently, and
// remembers it otherwise.
func (b *equityBuilder) recent(id string) bool {
	for _, known := range b.series.recentIDs {
		if known == id {
			return true
		}
	}
	b.series.recentIDs[b.series.recentNext] = id
	b.series.recentNext = (b.series.recentNext + 1) % equityRecentIDs
	return false
}

// addRow adds the points of one trusted ledger row: previous is the book
// before it and recorded the book it recorded.
func (b *equityBuilder) addRow(previous, recorded opsruntime.PortfolioLedger, input opsruntime.PortfolioLedgerUpdate, createdAt time.Time, date string) {
	if b.series.exceeded != "" {
		return
	}
	exposedBefore := len(previous.State.Positions) > 0 || previous.Pending != nil
	exposedAfter := len(recorded.State.Positions) > 0 || recorded.Pending != nil
	added := false
	snapshot := func(account multidaypaper.AccountSnapshot, exposed bool) {
		if !account.EquityVerified || !account.Reconciled || account.CapturedAt.IsZero() || account.SnapshotID == "" || b.recent(account.SnapshotID) {
			return
		}
		flags := uint8(0)
		if exposed {
			flags |= equityExposed
		}
		b.add(account.CapturedAt, account.VerifiedEquityTWD, date, flags)
		added = true
	}
	if input.Account != nil {
		snapshot(*input.Account, exposedAfter)
	}
	if input.Open != nil {
		snapshot(input.Open.Before, exposedBefore)
		snapshot(input.Open.After, exposedAfter)
	}
	if input.Close != nil {
		snapshot(input.Close.After, exposedAfter)
	}
	if !exposedAfter && !createdAt.IsZero() {
		b.add(createdAt, int64(math.Floor(portfolioPaperCapitalTWD+recorded.State.RealizedPNLTWD)), date, equityFlatRealized)
		added = true
	}
	if exposedAfter && !added && b.series.exceeded == "" {
		b.series.exposedSince = true
	}
}
