package dashboard

import (
	"context"
	"database/sql"
	"fmt"
	"math"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// ledgerWriter drives the production writer, opsruntime.Store.RecordPortfolioLedger,
// on a private store, so Dashboard fixtures carry exactly the Portfolio ledger
// rows Paper writes (payload bytes, created_at text, release and schedule
// columns). A fixture copies each row into its own chain.
type ledgerWriter struct {
	t       testing.TB
	store   *opsruntime.Store
	db      *sql.DB
	release string
	source  string
	ledger  opsruntime.PortfolioLedger
	found   bool
	// snapshots numbers the account snapshots, so every SnapshotID is unique.
	snapshots int
	// orders numbers the client order ids.
	orders int
	// last is the latest verified account the writer recorded.
	last multidaypaper.AccountSnapshot
}

// ledgerRow is one recorded row, as the production writer stored it.
type ledgerRow struct {
	releaseID, cycleID, scheduleID, payload, created string
	at                                               time.Time
}

const ledgerWriterRelease = "tmf-portfolio-paper-2026-09-15"

func newLedgerWriter(t testing.TB) *ledgerWriter {
	t.Helper()
	path := filepath.Join(t.TempDir(), "ledger-writer.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Close(); _ = store.Close() })
	insertCanaryRelease(t, db, ledgerWriterRelease)
	return &ledgerWriter{t: t, store: store, db: db, release: ledgerWriterRelease, source: strings.Repeat("d", 64)}
}

// insertCanaryRelease records an active Paper release, which the ledger writer
// requires.
func insertCanaryRelease(t testing.TB, db *sql.DB, releaseID string) {
	t.Helper()
	stamp := "2026-09-01T08:00:00+08:00"
	if _, err := db.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, releaseID, "1.0.0", "canary", "workspace/releases/"+releaseID+".yaml", strings.Repeat("e", 64), strings.Repeat("f", 64), stamp, stamp); err != nil {
		t.Fatal(err)
	}
}

// record appends one transition through the production writer and returns
// the stored row. It fails when the writer refuses the transition.
func (w *ledgerWriter) record(update opsruntime.PortfolioLedgerUpdate) (ledgerRow, error) {
	update.ReleaseID, update.SourceSHA256 = w.release, w.source
	if w.found {
		update.ExpectedRevision = w.ledger.Revision
	}
	ledger, err := w.store.RecordPortfolioLedger(context.Background(), update)
	if err != nil {
		return ledgerRow{}, err
	}
	w.ledger, w.found = ledger, true
	var row ledgerRow
	var release, cycle, schedule sql.NullString
	if err = w.db.QueryRow(`SELECT release_id,cycle_id,schedule_id,payload_json,created_at FROM runtime_events ORDER BY event_sequence DESC LIMIT 1`).Scan(&release, &cycle, &schedule, &row.payload, &row.created); err != nil {
		w.t.Fatal(err)
	}
	row.releaseID, row.cycleID, row.scheduleID = release.String, cycle.String, schedule.String
	if row.at, err = time.Parse(time.RFC3339Nano, row.created); err != nil {
		w.t.Fatal(err)
	}
	return row, nil
}

func (w *ledgerWriter) must(update opsruntime.PortfolioLedgerUpdate) ledgerRow {
	w.t.Helper()
	row, err := w.record(update)
	if err != nil {
		w.t.Fatalf("ledger writer refused %s at %s: %v", update.Reason, update.At, err)
	}
	return row
}

// fixtureCycle is the Portfolio cycle id of a YYYY-MM-DD trading date.
func fixtureCycle(date string) string {
	return "agent-paper-" + strings.ReplaceAll(date, "-", "")
}

func (w *ledgerWriter) initial(cycleID string, at time.Time) ledgerRow {
	initial := multidaypaper.Ledger{}
	return w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "initial_reconciliation", At: at, InitialState: &initial})
}

// account is a verified, reconciled account captured one second before at,
// whose net is the book's, and whose model equity is the realized total plus
// offset.
func (w *ledgerWriter) account(at time.Time, offset int64, net map[string]int) multidaypaper.AccountSnapshot {
	w.snapshots++
	if net == nil {
		net = w.ledger.State.Book().NetByContract()
	}
	return multidaypaper.AccountSnapshot{SnapshotID: fmt.Sprintf("fixture-snapshot-%04d", w.snapshots), CapturedAt: at.Add(-time.Second), VerifiedEquityTWD: int64(math.Floor(portfolioPaperCapitalTWD+w.ledger.State.RealizedPNLTWD)) + offset, EquityVerified: true, Reconciled: true, NetByContract: net, ActiveStopConditions: []string{}}
}

func (w *ledgerWriter) snapshot(cycleID string, at time.Time, offset int64) ledgerRow {
	account := w.account(at, offset, nil)
	row := w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "verified_account_snapshot", At: at, Account: &account})
	w.last = account
	return row
}

// lotSpec describes a lot to open.
type lotSpec struct {
	lane     multidaypaper.Lane
	side     multidaypaper.Side
	contract string
	strategy string
	entry    float64
	holding  int
}

func (w *ledgerWriter) clientOrder(cycleID, suffix string) string {
	w.orders++
	return fmt.Sprintf("%s-%s-%02d", cycleID, suffix, w.orders)
}

// intentOpen records the sync snapshot and the Risk-authorized open intent
// the production caller writes before it submits, authorized at at.
func (w *ledgerWriter) intentOpen(cycleID string, spec lotSpec, at time.Time) []ledgerRow {
	rows := []ledgerRow{w.snapshot(cycleID, at, 0)}
	if spec.contract == "" {
		spec.contract = "TMF202610"
	}
	if spec.strategy == "" {
		spec.strategy = "tmf-portfolio-" + string(spec.lane)
	}
	if spec.holding == 0 {
		spec.holding = 1
		if spec.lane == multidaypaper.MultiDayLane {
			spec.holding = 5
		}
	}
	order := w.clientOrder(cycleID, string(spec.lane)+"-entry")
	stop := spec.entry - 38
	if spec.side == multidaypaper.Short {
		stop = spec.entry + 38
	}
	opening := multidaypaper.OpenRequest{PositionID: order + "-position", Lane: spec.lane, StrategyID: spec.strategy, StrategyVersion: "1.0.0", ContractID: spec.contract, Side: spec.side, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: at, MaximumHoldingDays: spec.holding, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	intent := opsruntime.PortfolioOrderIntent{ClientOrderID: order, CycleID: cycleID, TaskID: "tmf-portfolio-paper", PositionEffect: "Open", Lane: spec.lane, AuthorizedAt: at, Before: w.last, Opening: opening, RuleSHA256: strings.Repeat("b", 64), AuthorizationSHA256: strings.Repeat("a", 64), StopPricePoints: stop, CostsTWD: 160}
	rows = append(rows, w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "authorized_order_intent", At: at, Intent: &intent}))
	return rows
}

// confirmOpen confirms the pending open intent under cycleID at at, filled at
// entry. Like production, the fill carries no Risk copy.
func (w *ledgerWriter) confirmOpen(cycleID string, entry float64, at time.Time, offset int64) ledgerRow {
	intent := w.ledger.Pending
	if intent == nil || intent.PositionEffect != "Open" {
		w.t.Fatalf("no pending open at %s", at)
	}
	net := w.ledger.State.Book().NetByContract()
	delta := 1
	if intent.Opening.Side == multidaypaper.Short {
		delta = -1
	}
	net[intent.Opening.ContractID] += delta
	if net[intent.Opening.ContractID] == 0 {
		delete(net, intent.Opening.ContractID)
	}
	after := w.account(at, offset, net)
	fill := multidaypaper.FilledPosition{OwnerTaskID: intent.TaskID, EntryCycleID: intent.CycleID, EntryOrderID: intent.ClientOrderID, FillEvidenceSHA: strings.Repeat("c", 64), RuleSHA: intent.RuleSHA256, EntryPricePoints: entry, StopPricePoints: intent.StopPricePoints, CostsTWD: intent.CostsTWD}
	row := w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "confirmed_open", At: at, Open: &opsruntime.PortfolioOpenConfirmation{Before: intent.Before, Request: intent.Opening, After: after, Fill: fill}})
	w.last = after
	return row
}

// open is a whole production open: sync snapshot and intent 30 seconds before
// at, then the confirmation at at. It returns the rows and the position id.
func (w *ledgerWriter) open(cycleID string, spec lotSpec, at time.Time) ([]ledgerRow, string) {
	rows := w.intentOpen(cycleID, spec, at.Add(-30*time.Second))
	position := w.ledger.Pending.Opening.PositionID
	rows = append(rows, w.confirmOpen(cycleID, spec.entry, at, -160))
	return rows, position
}

// held returns the held lot with the position id.
func (w *ledgerWriter) held(positionID string) multidaypaper.FilledPosition {
	for _, lot := range w.ledger.State.Positions {
		if lot.Risk.PositionID == positionID {
			return lot
		}
	}
	w.t.Fatalf("lot %s is not held", positionID)
	return multidaypaper.FilledPosition{}
}

// intentClose records the sync snapshot and the close intent for the lot.
func (w *ledgerWriter) intentClose(cycleID, positionID, reason string, at time.Time) []ledgerRow {
	lot := w.held(positionID)
	rows := []ledgerRow{w.snapshot(cycleID, at, 0)}
	intent := opsruntime.PortfolioOrderIntent{ClientOrderID: w.clientOrder(cycleID, string(lot.Risk.Lane)+"-exit"), CycleID: cycleID, TaskID: "tmf-portfolio-paper", PositionEffect: "Close", Lane: lot.Risk.Lane, PositionID: lot.Risk.PositionID, AuthorizedAt: at, Before: w.last, RuleSHA256: strings.Repeat("b", 64), AuthorizationSHA256: strings.Repeat("a", 64), CostsTWD: lot.CostsTWD, CloseReason: reason}
	rows = append(rows, w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "authorized_order_intent", At: at, Intent: &intent}))
	return rows
}

// confirmClose confirms the pending close under cycleID at at, filled at
// filledAt and exit.
func (w *ledgerWriter) confirmClose(cycleID string, exit float64, filledAt, at time.Time) ledgerRow {
	intent := w.ledger.Pending
	if intent == nil || intent.PositionEffect != "Close" {
		w.t.Fatalf("no pending close at %s", at)
	}
	var lot multidaypaper.FilledPosition
	net := map[string]int{}
	for _, held := range w.ledger.State.Positions {
		if held.Risk.Lane == intent.Lane {
			lot = held
			continue
		}
		delta := 1
		if held.Risk.Side == multidaypaper.Short {
			delta = -1
		}
		net[held.Risk.ContractID] += delta
	}
	for contract, value := range net {
		if value == 0 {
			delete(net, contract)
		}
	}
	sign := 1.0
	if lot.Risk.Side == multidaypaper.Short {
		sign = -1
	}
	realized := w.ledger.State.RealizedPNLTWD + sign*(exit-lot.EntryPricePoints)*10 - lot.CostsTWD
	w.snapshots++
	after := multidaypaper.AccountSnapshot{SnapshotID: fmt.Sprintf("fixture-snapshot-%04d", w.snapshots), CapturedAt: at.Add(-time.Second), VerifiedEquityTWD: int64(math.Floor(portfolioPaperCapitalTWD + realized)), EquityVerified: true, Reconciled: true, NetByContract: net, ActiveStopConditions: []string{}}
	close := multidaypaper.CloseConfirmation{Lane: intent.Lane, PositionID: lot.Risk.PositionID, EntryOrderID: lot.EntryOrderID, CloseOrderID: intent.ClientOrderID, FillEvidenceSHA: strings.Repeat("c", 64), FilledQuantity: 1, FilledAt: filledAt, ExitPricePoints: exit, Reason: intent.CloseReason, After: after}
	row := w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "confirmed_close", At: at, Close: &close})
	w.last = after
	return row
}

// close is a whole production close of the lot under one cycle: snapshot and
// intent 30 seconds before at, fill 3 seconds before at.
func (w *ledgerWriter) close(cycleID, positionID string, exit float64, at time.Time, reason string) []ledgerRow {
	rows := w.intentClose(cycleID, positionID, reason, at.Add(-30*time.Second))
	return append(rows, w.confirmClose(cycleID, exit, at.Add(-3*time.Second), at))
}

// completed records the end-of-day marker of tradingDate (its 13:45 close)
// under cycleID at at.
func (w *ledgerWriter) completed(cycleID, tradingDate string, at time.Time) ledgerRow {
	day, err := time.ParseInLocation(time.DateOnly, tradingDate, taipei)
	if err != nil {
		w.t.Fatal(err)
	}
	return w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "completed_trading_date", At: at, TradingDate: tradingDate, SessionClosedAt: day.Add(13*time.Hour + 45*time.Minute)})
}

// cancel clears the pending intent as cancelled (or abandoned, unsubmitted).
func (w *ledgerWriter) cancel(cycleID string, at time.Time, abandoned bool) ledgerRow {
	if w.ledger.Pending == nil {
		w.t.Fatalf("no pending intent at %s", at)
	}
	reason := "cancelled_order_intent"
	if abandoned {
		reason = "abandoned_unsubmitted_intent"
	}
	return w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: reason, At: at, CancelClientOrderID: w.ledger.Pending.ClientOrderID})
}

// event is the row as a fixture Runtime event (the chain fields are set when
// the fixture writes it).
func (r ledgerRow) event(eventID string) runtimeEvent {
	return runtimeEvent{eventID: eventID, eventType: portfolioLedgerEventType, releaseID: r.releaseID, cycleID: r.cycleID, scheduleID: r.scheduleID, payload: r.payload, createdAt: r.at, createdRaw: r.created}
}
