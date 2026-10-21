package dashboard

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// These tests prove the acquisition-wide Evidence index and the decode-once
// Portfolio projection are a pure performance change: every view equals the
// per-date reference algorithm (history_reference_test.go).

var equivalenceQueryDates = []string{"2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18", "2026-09-19", "2026-09-20", "2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25"}

// TestPortfolioProjectionMatchesPerDateLedgerFold replays randomized ledger
// histories, including entries recorded after later-dated ones, undecodable and
// schema-invalid payloads, unverified accounts, pending intents, unmatched
// closes and two-lane books, and requires the projection to equal the per-date
// fold for every date, including weekends and dates without ledger events.
func TestPortfolioProjectionMatchesPerDateLedgerFold(t *testing.T) {
	ctx := context.Background()
	var total fuzzLedgerStats
	for seed := uint64(1); seed <= 200; seed++ {
		events, stats := fuzzLedgerHistory(t, seed)
		total.add(stats)
		for _, date := range equivalenceQueryDates {
			want := referenceExtractAgentData(ctx, events, nil, date)
			got := extractAgentData(ctx, events, nil, date)
			if !reflect.DeepEqual(want, got) {
				t.Fatalf("seed %d date %s: projection differs from the per-date fold\nwant pnl=%+v trades=%d positions=%d\n got pnl=%+v trades=%d positions=%d", seed, date, want.portfolioPNL, len(want.trades), len(want.positions), got.portfolioPNL, len(got.trades), len(got.positions))
			}
		}
		snapshot := fuzzSnapshot(events)
		for _, date := range equivalenceQueryDates {
			// Both paths share choosePosition, which dereferences a nil as-of when
			// every folded ledger event lacks a timestamp; they must agree there too.
			want, wantPanic := captureProjection(func() dashboardData { return referenceForDate(snapshot, date) })
			got, gotPanic := captureProjection(func() dashboardData { return snapshot.forDate(date) })
			if (wantPanic != nil) != (gotPanic != nil) || !reflect.DeepEqual(want, got) {
				t.Fatalf("seed %d date %s: indexed forDate differs from the per-date reference (panics %v / %v)", seed, date, wantPanic, gotPanic)
			}
			if wantPanic != nil {
				total.panics++
			}
		}
	}
	t.Logf("ledger events=%d valid=%d late=%d opens=%d closes=%d shared-panics=%d", total.ledger, total.valid, total.late, total.opens, total.closes, total.panics)
	if total.valid < total.ledger/2 || total.late < 100 || total.opens < 100 || total.closes < 100 {
		t.Fatalf("generator lost coverage: %+v", total)
	}
}

// TestHistoryRoutesMatchPerDateReference compares the HTTP bodies of the
// history routes, byte for byte, with the same routes projected through the
// per-date reference, on a SQLite fixture with several ledger dates, a date
// without ledger events, a multi-day position, a night session closed on a
// Saturday, late (repair) ledger events, undecodable ledger payloads, a broken
// Runtime chain, and a history without any ledger events.
func TestHistoryRoutesMatchPerDateReference(t *testing.T) {
	for _, name := range []string{"full", "no_ledger", "broken_chain", "ledger_cutoff_row", "ledger_cutoff_chain", "full/cached", "no_ledger/cached", "broken_chain/cached", "ledger_cutoff_row/cached", "ledger_cutoff_chain/cached"} {
		t.Run(name, func(t *testing.T) {
			variant, cached := strings.CutSuffix(name, "/cached")
			reader := openEquivalenceReader(t, historyEquivalenceStore(t, variant), cached)
			reference, err := referenceSnapshot(reader, "")
			if err != nil {
				t.Fatal(err)
			}
			for day := time.Date(2026, 1, 1, 0, 0, 0, 0, taipei); day.Year() == 2026; day = day.AddDate(0, 0, 1) {
				date := day.Format(time.DateOnly)
				reference.cache.days[date] = referenceForDate(reference, date)
			}
			handler := Handler(reader)
			compared := 0
			for _, query := range historyEquivalenceQueries() {
				for _, route := range []string{"performance", "trades", "strategies", "operations"} {
					want := referenceHistoryBody(t, reader, reference, route, query)
					got := serveEquivalence(t, handler, "/history/"+route+"?"+query)
					if !bytes.Equal(want, got) {
						t.Fatalf("/history/%s?%s differs from the per-date reference\nwant %s\n got %s", route, query, want, got)
					}
					compared++
				}
			}
			for day := time.Date(2026, 8, 24, 0, 0, 0, 0, taipei); !day.After(time.Date(2026, 9, 26, 0, 0, 0, 0, taipei)); day = day.AddDate(0, 0, 1) {
				query := "trading_date=" + day.Format(time.DateOnly)
				want := referenceHistoryBody(t, reader, reference, "day", query)
				if got := serveEquivalence(t, handler, "/history/day?"+query); !bytes.Equal(want, got) {
					t.Fatalf("/history/day?%s differs from the per-date reference\nwant %s\n got %s", query, want, got)
				}
				compared++
			}
			want := referenceHistoryBody(t, reader, reference, "day", "")
			if got := serveEquivalence(t, handler, "/history/day"); !bytes.Equal(want, got) {
				t.Fatalf("/history/day (today) differs from the per-date reference")
			}
			t.Logf("compared %d responses", compared)
			assertHistoryEvidenceInvariants(t, handler, variant)
		})
	}
}

// TestDailyProjectionMatchesPerDateReference covers the daily routes (/today,
// /position, /trades, /pnl, /timeline, /system-status), which are pure
// functions of one date's projection, for date-filtered and full acquisitions.
func TestDailyProjectionMatchesPerDateReference(t *testing.T) {
	for _, variant := range []string{"full", "no_ledger", "broken_chain", "ledger_cutoff_row", "ledger_cutoff_chain"} {
		t.Run(variant, func(t *testing.T) {
			reader := historyEquivalenceReader(t, variant)
			full, err := referenceSnapshot(reader, "")
			if err != nil {
				t.Fatal(err)
			}
			for day := time.Date(2026, 8, 24, 0, 0, 0, 0, taipei); !day.After(time.Date(2026, 9, 26, 0, 0, 0, 0, taipei)); day = day.AddDate(0, 0, 1) {
				date := day.Format(time.DateOnly)
				daily, err := referenceSnapshot(reader, date)
				if err != nil {
					t.Fatal(err)
				}
				for name, snapshot := range map[string]evidenceSnapshot{"daily": daily, "full": full} {
					want := referenceForDate(snapshot, date)
					if got := snapshot.forDate(date); !reflect.DeepEqual(want, got) {
						t.Fatalf("%s acquisition %s: projection differs from the per-date reference", name, date)
					}
				}
			}
		})
	}
}

// TestEvidenceRouteSlotsBoundProjections: at most evidenceRouteSlots Evidence
// routes project at once; another waits, gives up with 504 at its deadline,
// and proceeds once a slot is released. The single Evidence slot, which
// /paper/session holds for its whole observation, does not stop a warm history
// request. No path leaks either slot.
func TestEvidenceRouteSlotsBoundProjections(t *testing.T) {
	reader := openEquivalenceReader(t, historyEquivalenceStore(t, "full"), true)
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	session, err := reader.acquireEvidence(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	warm, cancelWarm := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancelWarm()
	if _, err = reader.HistoricalPerformance(warm, HistoryRequest{Range: HistoryRangeAll}); err != nil {
		t.Fatalf("a warm history request waited for the Evidence slot: %v", err)
	}
	session()
	held := make([]func(), 0, evidenceRouteSlots)
	for range evidenceRouteSlots {
		release, err := reader.acquireRoute(context.Background())
		if err != nil {
			t.Fatal(err)
		}
		held = append(held, release)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	if _, err = reader.HistoricalPerformance(ctx, HistoryRequest{Range: HistoryRangeAll}); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("a waiting request must end at its deadline: %v", err)
	}
	timedOut, cancelRequest := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancelRequest()
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/history/day", nil).WithContext(timedOut))
	if response.Code != http.StatusGatewayTimeout {
		t.Fatalf("waiting past the deadline must be a 504: %d %s", response.Code, response.Body.String())
	}
	done := make(chan error, 1)
	go func() {
		_, err := reader.HistoricalDay(context.Background(), "2026-09-18")
		done <- err
	}()
	select {
	case err := <-done:
		t.Fatalf("a projection ran while every route slot was held: %v", err)
	case <-time.After(100 * time.Millisecond):
	}
	held[0]()
	select {
	case err := <-done:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("the waiting request did not proceed after release")
	}
	for _, release := range held[1:] {
		release()
	}
	for _, target := range []string{"/history/bounds", "/history/performance?range=all", "/history/trades?range=7d", "/history/strategies?range=all", "/history/operations?range=all", "/history/day?trading_date=2026-09-17", "/today", "/position", "/trades", "/pnl", "/timeline", "/system-status", "/paper/session?trading_date=2026-09-22&session=day", "/history/day?trading_date=bad", "/history/performance?range=bad", "/today?trading_date=bad"} {
		handler.ServeHTTP(httptest.NewRecorder(), httptest.NewRequest(http.MethodGet, target, nil))
		if len(reader.evidenceSlots) != 0 || len(reader.routeSlots) != 0 {
			t.Fatalf("%s leaked a slot", target)
		}
	}
}

// TestEvidenceSlotKeepsUncontendedEndedRequestStatus: the slots only add a
// wait. A request whose deadline already passed, or that was canceled, and
// that finds the slots free still ends in the SQLite acquisition with the
// pre-slot 503 dashboard_unavailable; only a request that queued past its
// deadline is a 504 (TestEvidenceRouteSlotsBoundProjections).
func TestEvidenceSlotKeepsUncontendedEndedRequestStatus(t *testing.T) {
	reader := openEquivalenceReader(t, historyEquivalenceStore(t, "full"), true)
	handler := Handler(reader)
	targets := []string{"/history/bounds", "/history/performance?range=all", "/history/trades?range=all", "/history/strategies?range=all", "/history/operations?range=all", "/history/day?trading_date=2026-09-18", "/today", "/position", "/trades", "/pnl", "/timeline", "/system-status", "/paper/session?session=day", "/paper/session?trading_date=2026-09-22&session=night"}
	for _, warm := range []bool{false, true} {
		if warm {
			serveEquivalence(t, handler, "/history/bounds")
		}
		for _, kind := range []string{"deadline", "canceled"} {
			for _, target := range targets {
				var ctx context.Context
				var cancel context.CancelFunc
				if kind == "deadline" {
					ctx, cancel = context.WithDeadline(context.Background(), time.Now().Add(-time.Second))
				} else {
					ctx, cancel = context.WithCancel(context.Background())
					cancel()
				}
				response := httptest.NewRecorder()
				handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, target, nil).WithContext(ctx))
				cancel()
				if body := strings.TrimSpace(response.Body.String()); response.Code != http.StatusServiceUnavailable || body != `{"error":"dashboard_unavailable"}` {
					t.Fatalf("warm=%v %s %s: %d %s", warm, kind, target, response.Code, body)
				}
				if len(reader.evidenceSlots) != 0 || len(reader.routeSlots) != 0 {
					t.Fatalf("%s %s leaked a slot", kind, target)
				}
			}
		}
	}
}

// TestEvidenceSlotReleasedWhenProjectionPanics: net/http recovers a panicking
// request, so the route slot must be released on that path too, or every
// later request waits for its deadline. The hook panics once the request holds
// its route slot.
func TestEvidenceSlotReleasedWhenProjectionPanics(t *testing.T) {
	reader := openEquivalenceReader(t, historyEquivalenceStore(t, "full"), true)
	reader.cache.hooks.project = func() { panic("injected projection failure") }
	ctx := context.Background()
	calls := map[string]func(){
		"today":         func() { _, _ = reader.Today(ctx, "") },
		"position":      func() { _, _ = reader.Position(ctx, "") },
		"trades":        func() { _, _ = reader.Trades(ctx, "", 20) },
		"pnl":           func() { _, _ = reader.PNL(ctx, "") },
		"timeline":      func() { _, _ = reader.Timeline(ctx, "") },
		"system-status": func() { _, _ = reader.SystemStatus(ctx, "") },
		"bounds":        func() { _, _ = reader.HistoryBounds(ctx) },
		"performance":   func() { _, _ = reader.HistoricalPerformance(ctx, HistoryRequest{Range: HistoryRangeAll}) },
		"history-day":   func() { _, _ = reader.HistoricalDay(ctx, "2026-09-18") },
	}
	for name, call := range calls {
		recovered := func() (value any) {
			defer func() { value = recover() }()
			call()
			return nil
		}()
		if recovered == nil {
			t.Fatalf("%s: the injected projection failure no longer panics", name)
		}
		if len(reader.routeSlots) != 0 || len(reader.evidenceSlots) != 0 {
			t.Fatalf("%s: a panicking projection kept a slot", name)
		}
	}
	first, err := reader.acquireRoute(ctx)
	if err != nil {
		t.Fatal(err)
	}
	first()
	second, err := reader.acquireRoute(ctx)
	if err != nil {
		t.Fatal(err)
	}
	first()
	if len(reader.routeSlots) != 1 {
		t.Fatal("a repeated release must not free a slot another request holds")
	}
	second()
}

func referenceHistoryBody(t *testing.T, reader *Reader, snapshot evidenceSnapshot, route, query string) []byte {
	t.Helper()
	values, err := url.ParseQuery(query)
	if err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	var value any
	if route == "day" {
		date, err := reader.resolveTradingDate(values.Get("trading_date"))
		if err != nil {
			t.Fatal(err)
		}
		value, err = reader.historicalDay(ctx, snapshot, date)
		if err != nil {
			t.Fatal(err)
		}
	} else {
		request, err := parseHistoryRequestStrict(values)
		if err != nil {
			t.Fatal(err)
		}
		switch route {
		case "performance":
			value, err = reader.historicalPerformance(ctx, snapshot, request)
		case "trades":
			value, err = reader.historicalTrades(ctx, snapshot, request)
		case "strategies":
			value, err = reader.historicalStrategies(ctx, snapshot, request)
		case "operations":
			value, err = reader.historicalOperations(ctx, snapshot, request)
		}
		if err != nil {
			t.Fatalf("%s?%s: %v", route, query, err)
		}
	}
	var buffer bytes.Buffer
	if err := json.NewEncoder(&buffer).Encode(value); err != nil {
		t.Fatal(err)
	}
	return buffer.Bytes()
}

func serveEquivalence(t *testing.T, handler http.Handler, target string) []byte {
	t.Helper()
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, target, nil))
	if response.Code != http.StatusOK {
		t.Fatalf("%s: status=%d body=%s", target, response.Code, response.Body.String())
	}
	return response.Body.Bytes()
}

func historyEquivalenceQueries() []string {
	return []string{
		"range=all", "", "range=today", "range=7d", "range=1w", "range=1m", "range=1month", "range=3m", "range=3month", "range=ytd",
		"range=custom&from=2026-09-12&to=2026-09-21", "range=custom&from=2026-09-19&to=2026-09-20", "range=custom&from=2026-08-01&to=2026-09-30", "range=custom&from=2026-09-23&to=2026-10-02", "range=custom&from=2026-09-24&to=2026-09-30",
		"range=all&strategy_id=tmf-agent-trend", "range=all&product=TMF", "range=all&side=buy", "range=all&side=sell&limit=1&offset=1", "range=all&limit=2",
	}
}

// assertHistoryEvidenceInvariants restates, on the new path, the honesty rules
// the equivalence above already pins to the old behaviour.
func assertHistoryEvidenceInvariants(t *testing.T, handler http.Handler, variant string) {
	t.Helper()
	var bounds HistoryBoundsResponse
	if err := json.Unmarshal(serveEquivalence(t, handler, "/history/bounds"), &bounds); err != nil {
		t.Fatal(err)
	}
	broken := contains(bounds.UnknownFields, "history.runtime_evidence_integrity")
	chainBroken := variant == "broken_chain" || variant == "ledger_cutoff_chain"
	if broken != chainBroken || chainBroken && bounds.DataStatus != APIDataPartial {
		t.Fatalf("%s: integrity unknown=%v status=%s", variant, broken, bounds.DataStatus)
	}
	cutoff := strings.HasPrefix(variant, "ledger_cutoff")
	if bounds.Integrity.Ledger == "untrusted" != (cutoff || variant == "broken_chain") {
		t.Fatalf("%s: ledger integrity %+v", variant, bounds.Integrity)
	}
	if cutoff {
		var performance HistoricalPerformanceResponse
		if err := json.Unmarshal(serveEquivalence(t, handler, "/history/performance?range=all"), &performance); err != nil {
			t.Fatal(err)
		}
		for _, point := range performance.Daily {
			wantUnknown := point.TradingDate >= "2026-09-16"
			if (point.DayEvidence == string(dayUnknown) && valueOrEmpty(point.UnknownReason) == reasonLedgerUntrusted) != wantUnknown {
				t.Fatalf("%s: %s is %s/%s", variant, point.TradingDate, point.DayEvidence, valueOrEmpty(point.UnknownReason))
			}
			if wantUnknown && point.CumulativeNetRealizedPNLTWD != nil {
				t.Fatalf("%s: an untrusted day has a cumulative value: %+v", variant, point)
			}
		}
		if performance.DataStatus != APIDataPartial || valueOrEmpty(performance.Metrics.KnownThroughTradingDate) != "2026-09-15" {
			t.Fatalf("%s: performance status %s known through %v", variant, performance.DataStatus, performance.Metrics.KnownThroughTradingDate)
		}
		var cutDay HistoricalDayResponse
		if err := json.Unmarshal(serveEquivalence(t, handler, "/history/day?trading_date=2026-09-22"), &cutDay); err != nil {
			t.Fatal(err)
		}
		if cutDay.PNL.TodayNetPNLTWD != nil || cutDay.PNL.CumulativePNLTWD != nil || cutDay.PNL.CumulativeRealizedPNLTWD != nil || !contains(cutDay.PNL.UnknownFields, "portfolio.ledger_integrity") {
			t.Fatalf("%s: an untrusted day showed Portfolio values: %+v", variant, cutDay.PNL)
		}
		return
	}
	var noLedgerDay HistoricalDayResponse
	if err := json.Unmarshal(serveEquivalence(t, handler, "/history/day?trading_date=2026-09-17"), &noLedgerDay); err != nil {
		t.Fatal(err)
	}
	if variant != "no_ledger" && (noLedgerDay.PNL.Source != "portfolio_ledger" || noLedgerDay.PNL.EvidenceStatus != "unavailable" || noLedgerDay.PNL.TodayNetPNLTWD != nil) {
		t.Fatalf("%s: a date without ledger events must report Portfolio evidence unavailable: %+v", variant, noLedgerDay.PNL)
	}
	var ledgerDay HistoricalDayResponse
	if err := json.Unmarshal(serveEquivalence(t, handler, "/history/day?trading_date=2026-09-15"), &ledgerDay); err != nil {
		t.Fatal(err)
	}
	if variant == "no_ledger" && ledgerDay.PNL.Source == "portfolio_ledger" {
		t.Fatalf("no ledger events must not produce Portfolio P&L: %+v", ledgerDay.PNL)
	}
	if variant == "broken_chain" && !contains(ledgerDay.System.Reasons, "runtime_event_chain_invalid") {
		t.Fatalf("broken chain must stay visible on the day view: %+v", ledgerDay.System)
	}
}

func historyEquivalenceReader(t *testing.T, variant string) *Reader {
	t.Helper()
	return openEquivalenceReader(t, historyEquivalenceStore(t, variant), false)
}

// equivalenceStore is a Runtime and Operation Log fixture on disk, with the
// writer that produced it so tests can keep appending to it.
type equivalenceStore struct {
	root, runtimePath, operationPath string
	writer                           *equivalenceWriter
	now                              func() time.Time
	// badTimestamps makes appendRound add a Runtime row whose created_at
	// is not RFC 3339.
	badTimestamps bool
}

func historyEquivalenceStore(t *testing.T, variant string) equivalenceStore {
	t.Helper()
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	path := newCanonicalRuntimeDB(t)
	operationPath := filepath.Join(t.TempDir(), "operation-log.sqlite3")
	insertRuntimeAuditRecords(t, path, validAuditRecords(t))
	releases, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	insertCanaryRelease(t, releases, ledgerWriterRelease)
	_ = releases.Close()
	w := newEquivalenceWriter(t, root)
	w.agentDay()
	if variant != "no_ledger" {
		w.ledgerHistory()
	}
	switch variant {
	case "ledger_cutoff_row":
		// A forged realized value on the first 09-21 row: the chain verifies,
		// replay cuts the ledger there and every later row is untrusted.
		w.forgeLedgerRow(equivalenceAt(21, 8, 47), eventForge{payload: forgeRealized})
	case "ledger_cutoff_chain":
		// The same row with a wrong event_hash: the chain breaks there.
		w.forgeLedgerRow(equivalenceAt(21, 8, 47), eventForge{brokenHash: true})
	}
	w.selectionDay("2026-09-15")
	w.selectionDay("2026-09-22")
	w.operationLog()
	w.write(path, operationPath)
	if variant == "broken_chain" {
		db, err := openTestWriter(path)
		if err != nil {
			t.Fatal(err)
		}
		if _, err = db.Exec("INSERT INTO runtime_events(event_id,event_type,payload_json,event_hash,created_at) VALUES(?,?,?,?,?)", "equivalence-invalid-chain", "test.invalid", "{}", "invalid", "2026-09-22T09:30:00+08:00"); err != nil {
			t.Fatal(err)
		}
		db.Close()
	}
	w.flushed()
	return equivalenceStore{root: root, runtimePath: path, operationPath: operationPath, writer: w, now: func() time.Time { return time.Date(2026, 9, 22, 14, 30, 0, 0, taipei) }}
}

// openEquivalenceReader opens a Reader on the store: the production
// acquisition when cached, the reference acquisition (every row per request)
// otherwise.
func openEquivalenceReader(t *testing.T, store equivalenceStore, cached bool) *Reader {
	t.Helper()
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { reader.Close() })
	if !cached {
		useReference(reader)
	}
	return reader
}

type equivalenceWriter struct {
	t           *testing.T
	selectorSHA string
	// written counts the events already flushed, so appended event ids stay
	// unique.
	written    int
	events     []runtimeEvent
	operations []operationlog.Event
	// operationIDs numbers the Operation Log rows' event ids.
	operationIDs int
	// ledger is the production Portfolio ledger writer the fixture copies
	// its ledger rows from.
	ledger *ledgerWriter
	state  multidaypaper.Ledger
	// forges change rows, by event id, as write stores them.
	forges map[string]eventForge
}

// eventForge changes a row as it is written: its payload before the digest,
// or its event_hash after it.
type eventForge struct {
	payload    func(string) string
	brokenHash bool
}

// forgeLedgerRow forges the queued ledger row created at at.
func (w *equivalenceWriter) forgeLedgerRow(at time.Time, forge eventForge) {
	for _, event := range w.events {
		if event.eventType == portfolioLedgerEventType && event.createdAt.Equal(at) {
			if w.forges == nil {
				w.forges = map[string]eventForge{}
			}
			w.forges[event.eventID] = forge
			return
		}
	}
	w.t.Fatalf("no ledger row at %s", at)
}

// forgeRealized adds one TWD to a ledger row's recorded realized P&L.
func forgeRealized(raw string) string {
	var payload map[string]any
	if err := json.Unmarshal([]byte(raw), &payload); err != nil {
		panic(err)
	}
	state := payload["ledger"].(map[string]any)["state"].(map[string]any)
	state["realized_pnl_twd"] = state["realized_pnl_twd"].(float64) + 1
	return string(encodeJSONWithoutHTML(payload))
}

func newEquivalenceWriter(t *testing.T, root string) *equivalenceWriter {
	selector, err := os.ReadFile(filepath.Join(root, "workspace/automation/selector/paper-selector-2.0.0.json"))
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(selector)
	return &equivalenceWriter{t: t, selectorSHA: hex.EncodeToString(digest[:]), ledger: newLedgerWriter(t)}
}

// flushed forgets the events and operations write has persisted.
func (w *equivalenceWriter) flushed() {
	w.written += len(w.events)
	w.events, w.operations = nil, nil
}

func equivalenceAt(day, hour, minute int) time.Time {
	return time.Date(2026, 9, day, hour, minute, 0, 0, taipei)
}

func (w *equivalenceWriter) raw(eventType, cycleID, payload string, at time.Time) {
	w.events = append(w.events, runtimeEvent{eventID: fmt.Sprintf("equivalence-%03d", w.written+len(w.events)+1), eventType: eventType, cycleID: cycleID, payload: payload, createdAt: at})
}

func (w *equivalenceWriter) event(eventType, cycleID string, payload any, at time.Time) {
	w.raw(eventType, cycleID, string(encodeJSONWithoutHTML(payload)), at)
}

func (w *equivalenceWriter) agentState(cycleID, state string, details map[string]any, at time.Time) {
	w.event("paper.agent_session.state", cycleID, map[string]any{"agent_paper_state_schema_version": 1, "state": state, "details": details}, at)
}

// agentDay is a pre-Portfolio Agent Paper day with fills, a day result and a
// complete broker profit-loss report.
func (w *equivalenceWriter) agentDay() {
	cycle := "agent-paper-20260914"
	w.event("paper.agent_decision", cycle, map[string]any{"agent_decision_schema_version": 1, "decision": map[string]any{"decision": "enter", "strategy_id": "tmf-agent-trend", "strategy_version": "1.0.0", "phase": "premarket", "side": "Buy"}}, equivalenceAt(14, 8, 27))
	w.agentState(cycle, "premarket_decision_accepted", map[string]any{"action": "enter", "side": "Buy", "strategy_id": "tmf-agent-trend", "strategy_version": "1.0.0"}, equivalenceAt(14, 8, 28))
	w.agentState(cycle, "agent_entry_submitted", map[string]any{"client_order_id": cycle + "-entry", "side": "Buy", "quantity": 1}, equivalenceAt(14, 8, 47))
	w.agentState(cycle, "agent_entry_reconciled", map[string]any{"client_order_id": cycle + "-entry", "state": "filled", "fill_price_twd": 22951.0, "contract": "TMF202609"}, equivalenceAt(14, 8, 48))
	w.agentState(cycle, "agent_entry_fill_observed", map[string]any{"client_order_id": cycle + "-entry", "state": "filled", "position": 1, "entry_price_twd": 22951.0, "mark_price_twd": 22955.0, "unrealized_pnl_twd": 40.0}, equivalenceAt(14, 8, 49))
	w.agentState(cycle, "agent_exit_submitted", map[string]any{"client_order_id": cycle + "-exit", "side": "Sell", "quantity": 1}, equivalenceAt(14, 13, 43))
	w.agentState(cycle, "agent_exit_reconciled", map[string]any{"client_order_id": cycle + "-exit", "state": "filled", "fill_price_twd": 22990.0, "position": 0}, equivalenceAt(14, 13, 44))
	w.agentState(cycle, "agent_end_of_day_safety_completed", map[string]any{"reconciled": true}, equivalenceAt(14, 13, 46))
	w.event("paper.agent_session.day_result", cycle, map[string]any{"agent_paper_day_result_schema_version": 1, "result": map[string]any{"trading_date": "2026-09-14", "intraday_rechecked": true, "end_of_day_flat": true, "reconciled": true, "fill_count": 2}}, equivalenceAt(14, 13, 52))
	w.agentState(cycle, brokerProfitLossObservedState, map[string]any{"trading_date": "2026-09-14", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred",
		"fills":      []map[string]any{{"client_order_id": cycle + "-entry", "price": 22951.0, "quantity": 1}, {"client_order_id": cycle + "-exit", "price": 22990.0, "quantity": 1}},
		"records":    []map[string]any{{"code": "TMF", "pnl": 390.0, "fee": 160.0, "tax": 20.0}},
		"round_trip": map[string]any{"gross_pnl_twd": 390.0, "fees_twd": 160.0, "tax_twd": 20.0, "net_pnl_twd": 210.0}}, equivalenceAt(14, 14, 5))
	w.agentState(cycle, "agent_waiting_entry", map[string]any{"reason": "observation"}, equivalenceAt(17, 9, 0))
}

// rows appends the production writer's rows as fixture events.
func (w *equivalenceWriter) rows(rows ...ledgerRow) {
	for _, row := range rows {
		w.events = append(w.events, row.event(fmt.Sprintf("equivalence-%03d", w.written+len(w.events)+1)))
	}
	w.state = w.ledger.ledger.State
}

func (w *equivalenceWriter) initial(cycleDate string, at time.Time) {
	w.rows(w.ledger.initial(fixtureCycle(cycleDate), at))
}

func (w *equivalenceWriter) snapshot(cycleDate string, at time.Time, offset int64) {
	w.rows(w.ledger.snapshot(fixtureCycle(cycleDate), at, offset))
}

func (w *equivalenceWriter) open(cycleDate string, lane multidaypaper.Lane, side multidaypaper.Side, entry float64, at time.Time) string {
	rows, position := w.ledger.open(fixtureCycle(cycleDate), lotSpec{lane: lane, side: side, entry: entry}, at)
	w.rows(rows...)
	return position
}

func (w *equivalenceWriter) close(cycleDate, positionID string, exit float64, at time.Time) {
	w.rows(w.ledger.close(fixtureCycle(cycleDate), positionID, exit, at, "session_end")...)
}

func (w *equivalenceWriter) completed(cycleDate string, at time.Time) {
	w.rows(w.ledger.completed(fixtureCycle(cycleDate), cycleDate, at))
}

// ledgerHistory, written through the production ledger writer, covers: a day
// round trip (09-15), a multi-day short opened on 09-16 and closed on 09-18,
// no ledger rows on 09-17, a night session for 09-21 opened on Friday and
// closed on Saturday, a late end-of-day marker for 09-16, a late snapshot for
// 09-18, a snapshot written while an order intent was pending, a day round trip
// on 09-21 and a multi-day long opened on 09-21 and held into today (09-22).
func (w *equivalenceWriter) ledgerHistory() {
	w.initial("2026-09-15", equivalenceAt(15, 8, 40))
	w.snapshot("2026-09-15", equivalenceAt(15, 8, 46), 0)
	day := w.open("2026-09-15", multidaypaper.DayLane, multidaypaper.Long, 23000, equivalenceAt(15, 8, 47))
	w.snapshot("2026-09-15", equivalenceAt(15, 10, 0), 300)
	w.snapshot("2026-09-15", equivalenceAt(15, 11, 0), 100)
	w.close("2026-09-15", day, 23050, equivalenceAt(15, 13, 40))
	w.snapshot("2026-09-15", equivalenceAt(15, 13, 44), 0)
	w.completed("2026-09-15", equivalenceAt(15, 13, 46))

	w.snapshot("2026-09-16", equivalenceAt(16, 8, 47), 0)
	multi := w.open("2026-09-16", multidaypaper.MultiDayLane, multidaypaper.Short, 23100, equivalenceAt(16, 10, 0))
	w.snapshot("2026-09-16", equivalenceAt(16, 11, 0), -200)
	w.completed("2026-09-16", equivalenceAt(16, 13, 46))

	w.snapshot("2026-09-18", equivalenceAt(18, 8, 47), 400)
	w.close("2026-09-18", multi, 23000, equivalenceAt(18, 9, 30))
	w.snapshot("2026-09-18", equivalenceAt(18, 10, 0), 0)
	w.completed("2026-09-18", equivalenceAt(18, 13, 46))

	w.snapshot("2026-09-21", equivalenceAt(18, 15, 1), 0)
	night := w.open("2026-09-21", multidaypaper.DayLane, multidaypaper.Long, 23020, equivalenceAt(18, 15, 5))
	w.snapshot("2026-09-21", equivalenceAt(18, 20, 0), -150)
	w.close("2026-09-21", night, 22980, equivalenceAt(19, 4, 50))
	w.snapshot("2026-09-21", equivalenceAt(19, 4, 55), 0)
	w.completed("2026-09-16", equivalenceAt(19, 5, 10))

	w.snapshot("2026-09-21", equivalenceAt(21, 8, 47), 0)
	w.snapshot("2026-09-18", equivalenceAt(21, 8, 48), 0)
	w.rows(w.ledger.intentOpen(fixtureCycle("2026-09-21"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23040}, equivalenceAt(21, 8, 50))...)
	w.snapshot("2026-09-21", equivalenceAt(21, 9, 0), 0)
	dayLot := w.ledger.ledger.Pending.Opening.PositionID
	w.rows(w.ledger.confirmOpen(fixtureCycle("2026-09-21"), 23040, equivalenceAt(21, 9, 5), -160))
	w.snapshot("2026-09-21", equivalenceAt(21, 10, 0), 250)
	w.open("2026-09-21", multidaypaper.MultiDayLane, multidaypaper.Long, 23060, equivalenceAt(21, 10, 30))
	w.snapshot("2026-09-21", equivalenceAt(21, 13, 0), -90)
	w.close("2026-09-21", dayLot, 23010, equivalenceAt(21, 13, 43))
	w.completed("2026-09-21", equivalenceAt(21, 13, 46))

	w.snapshot("2026-09-22", equivalenceAt(22, 8, 47), 120)
	w.snapshot("2026-09-22", equivalenceAt(22, 10, 0), 60)
}

// selectionDay records a daily selection with its premarket and intraday
// accepted decisions and the regime audit bound to the premarket proposal.
func (w *equivalenceWriter) selectionDay(date string) {
	day, err := time.ParseInLocation(time.DateOnly, date, taipei)
	if err != nil {
		w.t.Fatal(err)
	}
	cycle := "agent-paper-" + day.Format("20060102")
	at := func(hour, minute int) time.Time {
		return day.Add(time.Duration(hour)*time.Hour + time.Duration(minute)*time.Minute)
	}
	w.event("paper.daily_selection.requested", "", map[string]any{"source": agentpaper.DailySelectionSource{Mode: "selector"}, "trading_date": date}, at(8, 16))
	for _, phase := range []agentpaper.Phase{agentpaper.PhasePremarket, agentpaper.PhaseIntraday} {
		strategy := agentpaper.StrategyBinding{ID: "tmf-day-price-shock-day", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: strings.Repeat("1", 64), StateSHA256: strings.Repeat("2", 64)}
		candidates := []agentpaper.DailyCandidate{{DailyStrategy: agentpaper.DailyStrategy{Strategy: strategy, MaximumPlannedLossTWD: 4000, RoundTripCostsTWD: 160}, Eligible: true}, {DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: "tmf-opening-gap-fade", Version: "1.0.0", Stage: "experimental_paper"}}, Reason: "observation_window_incomplete"}}
		accepted := at(8, 21)
		if phase == agentpaper.PhaseIntraday {
			accepted = at(11, 20)
		}
		input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: date, Phase: phase, IssuedAt: accepted.Add(-5 * time.Minute), ExpiresAt: accepted.Add(15 * time.Minute), OperationalReleaseID: "tmf-portfolio-paper-2026-09-15", Strategy: strategy, Candidates: candidates, Selection: agentpaper.DailySelectionSource{Mode: "selector", StrategyID: strategy.ID, StrategyVersion: strategy.Version}, SelectorSHA256: w.selectorSHA, Simulation: true, LiveEffect: "none"}
		proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: date, Phase: phase, Action: "enter", StrategyID: strategy.ID, StrategyVersion: strategy.Version, Rationale: "fixed rule"}
		inputBytes, _ := json.Marshal(input)
		proposalBytes, _ := json.Marshal(proposal)
		decisionBytes, _ := json.Marshal(map[string]any{"cycle_id": cycle, "trading_date": date})
		w.event(dailyDecisionAcceptedEvent, cycle, map[string]any{"decision_bytes": decisionBytes, "input_bytes": inputBytes, "proposal_bytes": proposalBytes, "review_plan": agentpaper.DailyReviewPlan{SchemaVersion: 1, Source: "selector"}}, accepted)
		if phase == agentpaper.PhasePremarket {
			digest := sha256.Sum256(proposalBytes)
			w.event(dailyRegimeAuditEvent, cycle, map[string]any{"proposal_sha256": hex.EncodeToString(digest[:]), "observation": opsruntime.DailyRegimeShadowObservation{SchemaVersion: 1, Status: "matched", TradingDate: date}}, accepted.Add(30*time.Second))
		}
	}
}

func (w *equivalenceWriter) operation(day, cycleID, stage, status string, at time.Time, details map[string]any) {
	w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: day, CycleID: cycleID, Component: "runtime", Stage: stage, Status: status, OccurredAt: at, Details: details})
}

// operationEvent queues an Operation Log row with a deterministic event id.
func (w *equivalenceWriter) operationEvent(event operationlog.Event) {
	w.operationIDs++
	event.EventID = fmt.Sprintf("equivalence-op-%03d", w.operationIDs)
	w.operations = append(w.operations, event)
}

func (w *equivalenceWriter) operationLog() {
	agent := "agent-paper-20260914"
	w.operation("2026-09-14", agent, "agent.decision", "succeeded", equivalenceAt(14, 8, 26), map[string]any{"action": "enter", "side": "Buy", "strategy_id": "tmf-agent-trend", "strategy_version": "1.0.0", "phase": "premarket"})
	w.operation("2026-09-14", agent, "order.intent", "succeeded", equivalenceAt(14, 8, 46), map[string]any{"client_order_id": agent + "-entry", "side": "Buy", "quantity": 1})
	w.operation("2026-09-14", agent, "entry.result", "succeeded", equivalenceAt(14, 8, 48), map[string]any{"state": "filled", "position": 1})
	w.operation("2026-09-14", agent, "broker.exit_reconcile", "succeeded", equivalenceAt(14, 13, 44), map[string]any{"state": "filled"})
	w.operation("2026-09-14", agent, "paper-day.session", "succeeded", equivalenceAt(14, 13, 47), map[string]any{})
	for _, date := range []string{"2026-09-15", "2026-09-16", "2026-09-18", "2026-09-21", "2026-09-22"} {
		day, _ := time.ParseInLocation(time.DateOnly, date, taipei)
		cycle := "agent-paper-" + day.Format("20060102")
		w.operation(date, cycle, "paper-portfolio.open-daily", "succeeded", day.Add(8*time.Hour+45*time.Minute), map[string]any{})
		w.operation(date, cycle, "paper-portfolio.poll-risk", "succeeded", day.Add(9*time.Hour), map[string]any{"exit_code": 0})
		w.operation(date, cycle, "broker.snapshot_read", "succeeded", day.Add(9*time.Hour+time.Second), map[string]any{"read_attempt": 1})
	}
	w.operation("2026-09-17", "agent-paper-20260917", "paper-portfolio.poll-risk", "failed", equivalenceAt(17, 9, 0), map[string]any{"error": "broker_timeout"})
	w.operation("2026-09-17", "agent-paper-20260917", "paper-day.capture-input", "succeeded", equivalenceAt(17, 8, 10), map[string]any{})
	w.operation("2026-09-18", "agent-paper-20260918", "paper-portfolio.close-day", "succeeded", equivalenceAt(18, 13, 45), map[string]any{})
	w.operationEvent(operationlog.Event{Mode: "live", TradingDate: "2026-09-18", CycleID: "live-cycle", Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "succeeded", OccurredAt: equivalenceAt(18, 9, 0)})
	w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-21", CycleID: "agent-paper-20260921", Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "succeeded", OccurredAt: equivalenceAt(21, 9, 30), Replay: true})
}

// write appends the events to the existing hash chain in one transaction and
// records the Operation Log.
func (w *equivalenceWriter) write(path, operationPath string) {
	t := w.t
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var sequence int64
	var previous sql.NullString
	if err = db.QueryRow(`SELECT event_sequence,event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1`).Scan(&sequence, &previous); err != nil && !errors.Is(err, sql.ErrNoRows) {
		t.Fatal(err)
	}
	tx, err := db.Begin()
	if err != nil {
		t.Fatal(err)
	}
	defer tx.Rollback()
	hash := previous.String
	for _, event := range w.events {
		sequence++
		event.sequence = sequence
		event.previousEventHash = hash
		if event.createdRaw == "" {
			event.createdRaw = event.createdAt.Format(time.RFC3339Nano)
		}
		forge := w.forges[event.eventID]
		if forge.payload != nil {
			event.payload = forge.payload(event.payload)
		}
		event.eventHash = eventDigest(event, hash)
		if forge.brokenHash {
			event.eventHash = strings.Repeat("0", 64)
		}
		if _, err = tx.Exec(`INSERT INTO runtime_events(event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)`, event.sequence, event.eventID, event.eventType, nullableString(event.releaseID), nullableString(event.cycleID), nullableString(event.scheduleID), event.payload, nullableString(hash), event.eventHash, event.createdRaw); err != nil {
			t.Fatal(err)
		}
		hash = event.eventHash
	}
	if err = tx.Commit(); err != nil {
		t.Fatal(err)
	}
	appendOperationEvents(t, operationPath, w.operations...)
}

type fuzzLedgerStats struct{ ledger, valid, late, opens, closes, panics int }

func captureProjection(project func() dashboardData) (data dashboardData, recovered any) {
	defer func() { recovered = recover() }()
	return project(), nil
}

func (s *fuzzLedgerStats) add(other fuzzLedgerStats) {
	s.ledger += other.ledger
	s.valid += other.valid
	s.late += other.late
	s.opens += other.opens
	s.closes += other.closes
}

func fuzzSnapshot(events []runtimeEvent) evidenceSnapshot {
	return fullSnapshot(events, nil)
}

// fuzzLedgerHistory generates one ledger history through the production
// ledger writer. Cycle dates mostly move forward, but some rows carry an
// earlier cycle (repairs, late finalizes), some intents are cancelled or
// abandoned, some confirmations arrive under a later cycle, and some rows are
// not ledger rows.
func fuzzLedgerHistory(t *testing.T, seed uint64) ([]runtimeEvent, fuzzLedgerStats) {
	t.Helper()
	fuzzLedgerMemo.Lock()
	defer fuzzLedgerMemo.Unlock()
	if memo, found := fuzzLedgerMemo.histories[seed]; found {
		return slices.Clone(memo.events), memo.stats
	}
	events, stats := generateFuzzLedgerHistory(t, seed)
	if fuzzLedgerMemo.histories == nil {
		fuzzLedgerMemo.histories = map[uint64]fuzzLedgerMemoEntry{}
	}
	fuzzLedgerMemo.histories[seed] = fuzzLedgerMemoEntry{events: slices.Clone(events), stats: stats}
	return events, stats
}

// fuzzLedgerMemo keeps each seed's history: the production writer takes about
// a millisecond a row, and several tests replay the same seeds.
var fuzzLedgerMemo struct {
	sync.Mutex
	histories map[uint64]fuzzLedgerMemoEntry
}

type fuzzLedgerMemoEntry struct {
	events []runtimeEvent
	stats  fuzzLedgerStats
}

func generateFuzzLedgerHistory(t *testing.T, seed uint64) ([]runtimeEvent, fuzzLedgerStats) {
	t.Helper()
	rng := rand.New(rand.NewPCG(seed, seed*7919+1))
	cycleDates := []string{"2026-09-16", "2026-09-18", "2026-09-21", "2026-09-22", "2026-09-24"}
	at := time.Date(2026, 9, 16, 8, 40, 0, 0, taipei)
	w := newLedgerWriter(t)
	var stats fuzzLedgerStats
	current, highest := 0, 0
	events := []runtimeEvent{}
	add := func(dateIndex int, rows ...ledgerRow) {
		for _, row := range rows {
			event := row.event(fmt.Sprintf("fuzz-%d-%d", seed, len(events)))
			event.sequence = int64(len(events) + 1)
			events = append(events, event)
			stats.ledger++
			stats.valid++
			if dateIndex < highest {
				stats.late++
			}
			if dateIndex > highest {
				highest = dateIndex
			}
			var payload struct {
				Reason string `json:"reason"`
			}
			_ = json.Unmarshal([]byte(row.payload), &payload)
			switch payload.Reason {
			case "confirmed_open":
				stats.opens++
			case "confirmed_close":
				stats.closes++
			}
		}
	}
	count := 4 + rng.IntN(40)
	for step := 0; step < count; step++ {
		at = at.Add(time.Duration(1+rng.IntN(600)) * time.Minute)
		if rng.Float64() < 0.3 && current < len(cycleDates)-1 {
			current++
		}
		dateIndex := current
		if rng.Float64() < 0.18 {
			dateIndex = rng.IntN(current + 1)
		}
		cycleID := fixtureCycle(cycleDates[dateIndex])
		if rng.Float64() < 0.06 {
			events = append(events, runtimeEvent{sequence: int64(len(events) + 1), eventID: fmt.Sprintf("fuzz-%d-%d", seed, len(events)), eventType: "paper.agent_session.state", cycleID: cycleID, payload: `{"agent_paper_state_schema_version":1,"state":"agent_waiting_entry","details":{}}`, createdAt: at})
			continue
		}
		if !w.found {
			add(dateIndex, w.initial(cycleID, at))
			continue
		}
		fuzzLedgerStep(rng, w, cycleID, cycleDates[dateIndex], at, func(rows ...ledgerRow) { add(dateIndex, rows...) })
	}
	return events, stats
}

// fuzzLedgerStep records one random production transition sequence.
func fuzzLedgerStep(rng *rand.Rand, w *ledgerWriter, cycleID, date string, at time.Time, add func(...ledgerRow)) {
	book := w.ledger.State.Book()
	laterCycle := func() string {
		if rng.Float64() < 0.15 {
			day, _ := time.ParseInLocation(time.DateOnly, date, taipei)
			return fixtureCycle(day.AddDate(0, 0, 1+rng.IntN(3)).Format(time.DateOnly))
		}
		return cycleID
	}
	switch r := rng.Float64(); {
	case r < 0.30:
		add(w.snapshot(cycleID, at, int64(rng.IntN(2001)-1000)))
	case r < 0.50:
		lane := multidaypaper.DayLane
		if rng.Float64() < 0.4 {
			lane = multidaypaper.MultiDayLane
		}
		if lane == multidaypaper.DayLane && book.Day != nil {
			lane = multidaypaper.MultiDayLane
		} else if lane == multidaypaper.MultiDayLane && book.MultiDay != nil {
			lane = multidaypaper.DayLane
		}
		if lane == multidaypaper.DayLane && book.Day != nil || lane == multidaypaper.MultiDayLane && book.MultiDay != nil {
			add(w.snapshot(cycleID, at, 0))
			return
		}
		spec := lotSpec{lane: lane, side: multidaypaper.Long, contract: "TMF202610", entry: 22_000 + float64(rng.IntN(2000))}
		if rng.Float64() < 0.35 {
			spec.side = multidaypaper.Short
		}
		if rng.Float64() < 0.3 {
			spec.contract = "TMF202611"
		}
		// The other lane on the same contract keeps its side: an opposite
		// pair is a hedge the gate admits only with a joint backtest.
		for _, other := range book.Positions() {
			if other.ContractID == spec.contract {
				spec.side = other.Side
			}
		}
		strategy := "tmf-portfolio-" + string(lane)
		if stopped := w.ledger.State.StoppedAtByStrategy[strategy+"@1.0.0"]; !stopped.IsZero() {
			add(w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycleID, Reason: "completed_trend_reset", At: at.Add(-time.Minute), ResetStrategyID: strategy, ResetStrategyVersion: "1.0.0", ResetObservedAt: at.Add(-time.Minute)}))
		}
		add(w.intentOpen(cycleID, spec, at.Add(-30*time.Second))...)
		switch c := rng.Float64(); {
		case c < 0.08:
			add(w.cancel(cycleID, at, c < 0.04))
		default:
			if rng.Float64() < 0.3 {
				add(w.snapshot(cycleID, at.Add(-10*time.Second), 0))
			}
			add(w.confirmOpen(laterCycle(), spec.entry, at, int64(rng.IntN(401)-200)))
		}
	case r < 0.72:
		lots := w.ledger.State.Positions
		if len(lots) == 0 {
			add(w.snapshot(cycleID, at, 0))
			return
		}
		lot := lots[rng.IntN(len(lots))]
		reason := "session_end"
		if lot.Risk.Lane == multidaypaper.MultiDayLane && rng.Float64() < 0.2 {
			reason = "protective_stop"
		}
		add(w.intentClose(cycleID, lot.Risk.PositionID, reason, at.Add(-30*time.Second))...)
		add(w.confirmClose(laterCycle(), lot.EntryPricePoints+float64(rng.IntN(201)-100), at.Add(-3*time.Second), at))
	case r < 0.85:
		day, _ := time.ParseInLocation(time.DateOnly, date, taipei)
		if closed := day.Add(13*time.Hour + 45*time.Minute); at.Before(closed) {
			add(w.snapshot(cycleID, at, 0))
			return
		}
		add(w.completed(cycleID, date, at))
	default:
		lots := w.ledger.State.Positions
		if len(lots) == 0 {
			add(w.snapshot(cycleID, at, 0))
			return
		}
		add(w.intentClose(cycleID, lots[0].Risk.PositionID, "session_end", at.Add(-30*time.Second))...)
		add(w.cancel(cycleID, at, false))
	}
}
