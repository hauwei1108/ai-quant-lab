package dashboard

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"fmt"
	"math/rand/v2"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// These tests hold the Evidence cache to the uncached acquisition: for the
// same files and clock every route returns the same status and bytes, after
// every append, tamper and failure.

// equivalenceDates are the dates the daily routes and /history/day are
// compared for: fixture dates, appended dates, a weekend and dates without
// any Evidence.
var equivalenceDates = []string{"2026-01-05", "2026-09-14", "2026-09-15", "2026-09-17", "2026-09-18", "2026-09-19", "2026-09-21", "2026-09-22", "2026-09-23", "2026-09-24", "2026-09-25", "2026-09-26"}

func cacheEquivalenceTargets(full bool) []string {
	queries := []string{"range=all", "range=7d", "range=custom&from=2026-09-12&to=2026-09-30", "range=all&side=sell&limit=1&offset=1"}
	if full {
		queries = historyEquivalenceQueries()
	}
	targets := []string{"/history/bounds", "/history/day", "/today", "/timeline", "/portfolio/positions", "/portfolio/equity", "/portfolio/equity?range=7d&max_points=50"}
	for _, query := range queries {
		for _, route := range []string{"performance", "trades", "strategies", "operations"} {
			targets = append(targets, "/history/"+route+"?"+query)
		}
	}
	for _, date := range equivalenceDates {
		targets = append(targets, "/history/day?trading_date="+date)
		for _, route := range []string{"today", "position", "trades", "pnl", "timeline", "system-status"} {
			targets = append(targets, "/"+route+"?trading_date="+date)
		}
	}
	return targets
}

func serveRecorded(handler http.Handler, target string) (int, []byte) {
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, target, nil))
	return response.Code, response.Body.Bytes()
}

// assertCacheMatchesUncached compares every target on the cached handler with
// a freshly opened uncached Reader on the same files.
func assertCacheMatchesUncached(t *testing.T, label string, store equivalenceStore, cached http.Handler, full bool) {
	t.Helper()
	uncached := openEquivalenceReader(t, store, false)
	reference := Handler(uncached)
	for _, target := range cacheEquivalenceTargets(full) {
		wantCode, want := serveRecorded(reference, target)
		gotCode, got := serveRecorded(cached, target)
		if wantCode != gotCode || !bytes.Equal(want, got) {
			t.Fatalf("%s %s: cached %d differs from uncached %d\nwant %s\n got %s", label, target, gotCode, wantCode, want, got)
		}
	}
	_ = uncached.Close()
}

// openTestWriter opens a writer connection that waits for the Dashboard's
// read connections instead of failing at once with SQLITE_BUSY, as the
// Runtime's own writers do.
func openTestWriter(path string) (*sql.DB, error) {
	return sql.Open("sqlite", "file:"+path+"?_pragma=busy_timeout(10000)")
}

// flush appends the writer's pending events to the store.
func (s equivalenceStore) flush() {
	s.writer.write(s.runtimePath, s.operationPath)
	s.writer.flushed()
}

// rawOperation inserts an Operation Log row the recorder would not write.
func (s equivalenceStore) rawOperation(t *testing.T, id, mode, tradingDate, stage, occurred string, replay int, details string) {
	t.Helper()
	db, err := openTestWriter(s.operationPath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec(`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)`, id, mode, tradingDate, "agent-paper-20260923", "runtime", stage, "succeeded", nil, occurred, 0, replay, details); err != nil {
		t.Fatal(err)
	}
}

// writable runs statements on the Runtime file with a writer connection.
func (s equivalenceStore) writable(t *testing.T, statements ...string) {
	t.Helper()
	db, err := openTestWriter(s.runtimePath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err = db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

// appendRound appends one seeded round of Runtime and Operation Log Evidence:
// account snapshots, opens and closes, ledger entries for an earlier cycle
// date, agent states, a selection day, completed dates, and Operation Log rows
// with invalid timestamps and details, replays, other modes and empty or
// malformed trading dates.
func appendRound(t *testing.T, store equivalenceStore, rng *rand.Rand, round int, open *string) {
	t.Helper()
	if store.badTimestamps && round == 1 {
		appendRawRuntime(t, store, runtimeEvent{eventID: "bad-timestamp", eventType: "paper.agent_session.state", cycleID: "agent-paper-20260923", payload: `{"agent_paper_state_schema_version":1,"state":"agent_waiting_entry","details":{}}`, createdRaw: "2026-09-23 09:00"})
	}
	w := store.writer
	day := 22 + round%5
	date := fmt.Sprintf("2026-09-%02d", day)
	cycle := "agent-paper-202609" + fmt.Sprintf("%02d", day)
	minute := 10 * round
	at := func(hour, offset int) time.Time { return equivalenceAt(day, hour, (minute+offset)%60) }
	if w.ledger.found {
		_ = rng.IntN(4)
		w.snapshot(date, at(9, 1), int64(rng.IntN(500)-250))
		switch {
		case *open == "" && round < 5 && rng.IntN(2) == 0:
			*open = w.open(date, multidaypaper.DayLane, multidaypaper.Long, 23000+float64(rng.IntN(80)), at(9, 3))
		case *open != "" && w.ledger.held(*open).Risk.OpenedAt.Before(at(10, 4).Add(-time.Minute)):
			// Rounds wrap around the week; a fill never predates its open.
			w.close(date, *open, 23000+float64(rng.IntN(80)), at(10, 4))
			*open = ""
		}
		if rng.IntN(2) == 0 {
			w.snapshot("2026-09-21", at(11, 5), 0)
		}
		// The end-of-day marker counts a weekday's 13:45 close and is written
		// after it.
		if rng.IntN(3) == 0 && day != 26 {
			w.completed(date, equivalenceAt(day, 13, 46+round%10))
		}
	}
	w.agentState(cycle, "agent_waiting_entry", map[string]any{"reason": fmt.Sprintf("round-%d", round)}, at(9, 7))
	if round == 1 {
		w.selectionDay("2026-09-24")
	}
	w.operation(date, cycle, "paper-portfolio.poll-risk", []string{"succeeded", "failed"}[rng.IntN(2)], at(9, 8), map[string]any{"exit_code": rng.IntN(2)})
	w.operation(date, cycle, "broker.snapshot_read", "succeeded", at(9, 9), map[string]any{"read_attempt": 1})
	store.flush()
	id := fmt.Sprintf("raw-%d", round)
	switch round % 4 {
	case 0:
		store.rawOperation(t, id+"-time", "paper", date, "paper-portfolio.poll-risk", "not-a-time", 0, "{}")
		store.rawOperation(t, id+"-empty", "paper", "", "paper-portfolio.open-daily", at(8, 0).Format(time.RFC3339Nano), 0, "{}")
	case 1:
		store.rawOperation(t, id+"-details", "paper", date, "paper-portfolio.poll-risk", at(9, 10).Format(time.RFC3339Nano), 0, "{")
		store.rawOperation(t, id+"-live", "live", date, "paper-portfolio.poll-risk", at(9, 11).Format(time.RFC3339Nano), 0, "{}")
	case 2:
		store.rawOperation(t, id+"-replay", "paper", date, "paper-portfolio.poll-risk", at(9, 12).Format(time.RFC3339Nano), 1, "{}")
		store.rawOperation(t, id+"-date", "paper", "2026-9-23", "paper-portfolio.close-day", at(13, 13).Format(time.RFC3339Nano), 0, `{"position":0}`)
	case 3:
		store.rawOperation(t, id+"-null", "paper", date, "entry.result", at(9, 14).Format(time.RFC3339Nano), 0, "null")
	}
}

// appendRawRuntime appends event, chained to the current tail, with its
// created_at text exactly as given.
func appendRawRuntime(t *testing.T, store equivalenceStore, event runtimeEvent) {
	t.Helper()
	db, err := openTestWriter(store.runtimePath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var previous string
	if err = db.QueryRow(`SELECT event_sequence,event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1`).Scan(&event.sequence, &previous); err != nil {
		t.Fatal(err)
	}
	event.sequence++
	event.previousEventHash = previous
	hash := eventDigest(event, previous)
	if _, err = db.Exec(`INSERT INTO runtime_events(event_sequence,event_id,event_type,cycle_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?)`, event.sequence, event.eventID, event.eventType, nullableString(event.cycleID), event.payload, previous, hash, event.createdRaw); err != nil {
		t.Fatal(err)
	}
}

// TestEvidenceCacheMatchesUncachedAcrossAppends: the cache verifies only the
// appended rows, and after every round every route equals the uncached
// acquisition; the incrementally built generations equal a cold build.
func TestEvidenceCacheMatchesUncachedAcrossAppends(t *testing.T) {
	for _, variant := range []string{"full", "no_ledger", "broken_chain"} {
		t.Run(variant, func(t *testing.T) {
			store := historyEquivalenceStore(t, variant)
			store.badTimestamps = variant == "broken_chain"
			reader := openEquivalenceReader(t, store, true)
			handler := Handler(reader)
			assertCacheMatchesUncached(t, "initial", store, handler, variant == "full")
			rng := rand.New(rand.NewPCG(uint64(len(variant)), 11))
			open := heldDayLanePosition(store.writer)
			rounds := 3
			if variant == "full" {
				rounds = 6
			}
			for round := 0; round < rounds; round++ {
				appendRound(t, store, rng, round, &open)
				assertCacheMatchesUncached(t, fmt.Sprintf("round %d", round), store, handler, variant == "full" && round == rounds-1)
			}
			if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
				t.Fatalf("appends rebuilt the Runtime generation: %d cold builds", cold)
			}
			if appended := reader.cache.runtime.appendBuild.Load(); appended < int64(rounds) {
				t.Fatalf("appends were not verified incrementally: %d", appended)
			}
			if cold := reader.cache.operations.coldBuilds.Load(); cold != 1 {
				t.Fatalf("appends rebuilt the Operation Log generation: %d cold builds", cold)
			}
			fresh := openEquivalenceReader(t, store, true)
			assertCacheMatchesUncached(t, "fresh", store, Handler(fresh), false)
			assertSameGenerations(t, reader.cache, fresh.cache)
			broken := variant == "broken_chain"
			if gen := reader.cache.runtime.current.Load(); gen.chain.valid == broken || gen.chain.timestampInvalid != broken {
				t.Fatalf("%s: chain %+v", variant, gen.chain)
			}
			if ops := reader.cache.operations.current.Load(); ops.warned != (operationWarnings{timestamp: true, details: true, mode: true, tradingDate: true}) {
				t.Fatalf("the rounds did not cover every Operation Log warning: %+v", ops.warned)
			}
		})
	}
}

// TestEvidenceCacheTakesTheFirstRowsOfAnEmptyStore: a store opened empty is
// warmed into empty generations; the first row appended afterwards is read
// in (the empty generation's probe counted the whole table, which only a cold
// build is checked against) and every route equals the uncached acquisition
// instead of failing as "kept changing" until a restart.
func TestEvidenceCacheTakesTheFirstRowsOfAnEmptyStore(t *testing.T) {
	for _, kind := range []string{"runtime", "operations"} {
		t.Run(kind, func(t *testing.T) {
			root, err := filepath.Abs("../..")
			if err != nil {
				t.Fatal(err)
			}
			store := equivalenceStore{root: root, runtimePath: newCanonicalRuntimeDB(t), operationPath: filepath.Join(t.TempDir(), "operation-log.sqlite3"), writer: newEquivalenceWriter(t, root), now: func() time.Time { return time.Date(2026, 9, 22, 14, 30, 0, 0, taipei) }}
			appendOperationEvents(t, store.operationPath)
			lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, nil)
			if err != nil {
				t.Fatal(err)
			}
			defer lazy.Close()
			handler := Handler(lazy)
			if code, body := serveRecorded(handler, "/history/bounds"); code != http.StatusOK {
				t.Fatalf("empty store: %d %s", code, body)
			}
			waitWarm(t, lazy)
			cache := lazy.config.evidenceCache
			if gen := cache.runtime.current.Load(); gen == nil || gen.key.tail.exists {
				t.Fatal("the warm-up did not keep an empty Runtime generation")
			}
			if gen := cache.operations.current.Load(); gen == nil || gen.key.tail.exists {
				t.Fatal("the warm-up did not keep an empty Operation Log generation")
			}
			if kind == "runtime" {
				store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "first row"}, equivalenceAt(22, 9, 0))
			} else {
				store.writer.operation("2026-09-22", "agent-paper-20260922", "paper-portfolio.poll-risk", "succeeded", equivalenceAt(22, 9, 0), map[string]any{"exit_code": 0})
			}
			store.flush()
			for _, target := range []string{"/history/bounds", "/history/operations?range=all"} {
				if code, body := serveRecorded(handler, target); code != http.StatusOK {
					t.Fatalf("%s after the first row: %d %s", target, code, body)
				}
			}
			assertCacheMatchesUncached(t, "first row", store, handler, false)
			runtimeGen, operationGen := cache.runtime.current.Load(), cache.operations.current.Load()
			if runtimeGen == nil || operationGen == nil || runtimeGen.key.tail.exists != (kind == "runtime") || operationGen.key.tail.exists != (kind == "operations") {
				t.Fatal("the cache did not keep the first row")
			}
		})
	}
}

func assertSameGenerations(t *testing.T, incremental, cold *evidenceCache) {
	t.Helper()
	left, right := incremental.runtime.current.Load(), cold.runtime.current.Load()
	if left == nil || right == nil {
		t.Fatal("a generation is missing")
	}
	if left.key.tail != right.key.tail || left.chain != right.chain {
		t.Fatalf("the incremental Runtime generation differs from a cold build: tail %+v / %+v chain %+v / %+v", left.key.tail, right.key.tail, left.chain, right.chain)
	}
	if diff := runtimeGenerationDiff(left, right); diff != "" {
		t.Fatalf("the incremental Runtime generation differs from a cold build: %s", diff)
	}
	ops, coldOps := incremental.operations.current.Load(), cold.operations.current.Load()
	if ops == nil || coldOps == nil {
		t.Fatal("an Operation Log generation is missing")
	}
	if ops.key.tail != coldOps.key.tail {
		t.Fatal("the incremental Operation Log generation ends elsewhere than a cold build")
	}
	if diff := operationGenerationDiff(ops, coldOps); diff != "" {
		t.Fatalf("the incremental Operation Log generation differs from a cold build: %s", diff)
	}
}

// runtimeGenerationDiff names the first derived structure in which two
// generations of the same rows differ, ignoring which builder owns an entry.
func runtimeGenerationDiff(a, b *runtimeGeneration) string {
	switch {
	case !reflect.DeepEqual(a.index, b.index):
		return "index"
	case !reflect.DeepEqual(a.records, b.records):
		return "records"
	case !reflect.DeepEqual(ownerless(a.days), ownerless(b.days)):
		return "days"
	case !reflect.DeepEqual(a.observed, b.observed):
		return "observed dates"
	case !reflect.DeepEqual(a.reports, b.reports):
		return "broker reports"
	case !reflect.DeepEqual(a.strategies, b.strategies):
		return "strategy contributions"
	case !reflect.DeepEqual(ownerlessPortfolio(a.portfolio), ownerlessPortfolio(b.portfolio)):
		return "portfolio projection"
	case !reflect.DeepEqual(equityDump(&a.ledger.equity), equityDump(&b.ledger.equity)) || a.ledger.equity.exposedSince != b.ledger.equity.exposedSince || a.ledger.bookSeq != b.ledger.bookSeq:
		return "equity series"
	case !reflect.DeepEqual(a.facts, b.facts):
		return "status facts"
	case a.accounted != b.accounted:
		return fmt.Sprintf("accounted bytes %d / %d", a.accounted, b.accounted)
	}
	return ""
}

func operationGenerationDiff(a, b *operationGeneration) string {
	switch {
	case a.rows != b.rows:
		return "rows"
	case a.warned != b.warned:
		return "warnings"
	case !reflect.DeepEqual(ownerless(a.groups), ownerless(b.groups)):
		return "groups"
	case !reflect.DeepEqual(ownerless(a.days), ownerless(b.days)):
		return "days"
	case !reflect.DeepEqual(a.empty, b.empty):
		return "rows without a trading date"
	case !reflect.DeepEqual(a.strategies, b.strategies):
		return "strategy identities"
	case !reflect.DeepEqual(a.cycleDates, b.cycleDates):
		return "cycle dates"
	case !reflect.DeepEqual(a.observed, b.observed):
		return "observed dates"
	case !reflect.DeepEqual(a.commands, b.commands):
		return "command stages"
	case a.accounted != b.accounted:
		return fmt.Sprintf("accounted bytes %d / %d", a.accounted, b.accounted)
	}
	return ""
}

// ownedEntry is a per-date entry with a builder stamp.
type ownedEntry interface {
	*runtimeDay | *operationGroup | *operationDay
}

// ownerless copies a map of entries with their builder stamps cleared and
// their slices clipped.
func ownerless[V ownedEntry](entries map[string]V) map[string]any {
	result := map[string]any{}
	for key, entry := range entries {
		switch value := any(entry).(type) {
		case *runtimeDay:
			copied := *value
			copied.owner = 0
			result[key] = copied
		case *operationGroup:
			copied := *value
			copied.owner = 0
			result[key] = copied
		case *operationDay:
			copied := *value
			copied.owner = 0
			result[key] = copied
		}
	}
	return result
}

func ownerlessPortfolio(projection *portfolioProjection) portfolioProjection {
	copied := *projection
	copied.days = map[string]*portfolioDaySeed{}
	for date, seed := range projection.days {
		value := *seed
		value.owner = 0
		copied.days[date] = &value
	}
	return copied
}

// heldDayLanePosition is the day-lane position the fixture ledger still holds.
func heldDayLanePosition(w *equivalenceWriter) string {
	for _, held := range w.state.Positions {
		if held.Risk.Lane == multidaypaper.DayLane {
			return held.Risk.PositionID
		}
	}
	return ""
}

func historyBoundsUnknown(t *testing.T, handler http.Handler) (string, []byte) {
	t.Helper()
	code, body := serveRecorded(handler, "/history/bounds")
	if code != http.StatusOK {
		t.Fatalf("bounds %d %s", code, body)
	}
	return string(body), body
}

// TestEvidenceCacheShowsAnAppendedBrokenLinkAtOnce: a row appended with a
// wrong previous hash, or a wrong hash, is verified on arrival.
func TestEvidenceCacheShowsAnAppendedBrokenLinkAtOnce(t *testing.T) {
	for _, defect := range []string{"previous", "hash"} {
		t.Run(defect, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			reader := openEquivalenceReader(t, store, true)
			handler := Handler(reader)
			if bounds, _ := historyBoundsUnknown(t, handler); strings.Contains(bounds, "history.runtime_evidence_integrity") {
				t.Fatal("the fixture chain is already broken")
			}
			tail := reader.cache.runtime.current.Load().key.tail
			previous, hash := tail.key, strings.Repeat("a", 64)
			if defect == "previous" {
				previous = strings.Repeat("b", 64)
				event := runtimeEvent{sequence: tail.seq + 1, eventID: "appended-broken", eventType: "test.appended", payload: "{}", previousEventHash: previous, createdRaw: "2026-09-22T10:00:00+08:00"}
				hash = eventDigest(event, previous)
			}
			store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'appended-broken','test.appended','{}','%s','%s','2026-09-22T10:00:00+08:00')`, tail.seq+1, previous, hash))
			bounds, _ := historyBoundsUnknown(t, handler)
			if !strings.Contains(bounds, "history.runtime_evidence_integrity") || !strings.Contains(bounds, `"data_status":"partial"`) {
				t.Fatalf("an appended broken row is not visible at once: %s", bounds)
			}
			_, system := serveRecorded(handler, "/system-status?trading_date=2026-09-22")
			if !strings.Contains(string(system), "runtime_event_chain_invalid") {
				t.Fatalf("system status hides the broken chain: %s", system)
			}
			assertCacheMatchesUncached(t, defect, store, handler, false)
			if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
				t.Fatalf("an append must not rebuild: %d", cold)
			}
		})
	}
}

// TestEvidenceCacheRebuildsAfterASchemaChange: dropping a trigger, editing a
// row and recreating the trigger changes the schema cookie, which every probe
// reads.
func TestEvidenceCacheRebuildsAfterASchemaChange(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	handler := Handler(reader)
	assertCacheMatchesUncached(t, "before", store, handler, false)
	editRuntimeRow(t, store, 3)
	assertCacheMatchesUncached(t, "after edit", store, handler, false)
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 2 {
		t.Fatalf("a schema change must rebuild: %d cold builds", cold)
	}
	if !strings.Contains(log.String(), "dashboard evidence cache rebuilt: runtime schema version changed") {
		t.Fatalf("rebuild reason not logged: %q", log.String())
	}
}

// editRuntimeRow rewrites one row's payload underneath the triggers, breaking
// the chain at that row.
func editRuntimeRow(t *testing.T, store equivalenceStore, sequence int64) {
	t.Helper()
	store.writable(t,
		`DROP TRIGGER runtime_events_no_update`,
		fmt.Sprintf(`UPDATE runtime_events SET payload_json=payload_json||' ' WHERE event_sequence=%d`, sequence),
		`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
	)
}

// waitWarm waits for the warm-up the LazyReader started when it opened its
// current Reader, so a test can change the cache's settings without racing it.
func waitWarm(t *testing.T, lazy *LazyReader) {
	t.Helper()
	lazy.mu.Lock()
	reader := lazy.reader
	lazy.mu.Unlock()
	if reader == nil || reader.warmed == nil {
		return
	}
	select {
	case <-reader.warmed:
	case <-time.After(30 * time.Second):
		t.Fatal("the warm-up did not finish")
	}
}

// waitRevalidation waits for a started revalidation chunk to finish.
func waitRevalidation(t *testing.T, cache *evidenceCache) {
	t.Helper()
	deadline := time.Now().Add(10 * time.Second)
	for {
		cache.reval.mu.Lock()
		running := cache.reval.running
		cache.reval.mu.Unlock()
		if !running {
			return
		}
		if time.Now().After(deadline) {
			t.Fatal("revalidation did not finish")
		}
		time.Sleep(time.Millisecond)
	}
}

type testClock struct{ now atomic.Int64 }

func newTestClock(at time.Time) *testClock {
	clock := &testClock{}
	clock.now.Store(at.UnixNano())
	return clock
}

func (c *testClock) Now() time.Time          { return time.Unix(0, c.now.Load()).In(taipei) }
func (c *testClock) Advance(d time.Duration) { c.now.Add(int64(d)) }

// TestRevalidationFindsAnEditTheProbeCannotSee: with the schema change hidden
// from the probe, the edit is found by revalidation alone within
// rows/chunk + 1 chunks, one per minute of the injected clock.
func TestRevalidationFindsAnEditTheProbeCannotSee(t *testing.T) {
	// broken_chain edits a row after the chain's first invalid row: the chain
	// rules cannot see that edit, only the row digest in the index can.
	for _, variant := range []string{"full", "broken_chain"} {
		t.Run(variant, func(t *testing.T) {
			store := historyEquivalenceStore(t, variant)
			if variant == "broken_chain" {
				for minute := 0; minute < 6; minute++ {
					store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": fmt.Sprintf("after-break-%d", minute)}, equivalenceAt(22, 11, minute))
				}
				store.flush()
			}
			clock := newTestClock(store.now())
			store.now = clock.Now
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			reader.cache.revalidationRows = 7
			handler := Handler(reader)
			assertCacheMatchesUncached(t, "before", store, handler, false)
			gen := reader.cache.runtime.current.Load()
			hideSchemaChanges(reader.cache, gen)
			rows := len(gen.index)
			target := gen.index[rows*2/3].seq
			if variant == "broken_chain" {
				if gen.chain.valid || gen.chain.firstInvalidSeq >= gen.index[rows-3].seq {
					t.Fatalf("fixture: %+v", gen.chain)
				}
				target = gen.index[rows-3].seq
			}
			editRuntimeRow(t, store, target)
			if code, _ := serveRecorded(handler, "/history/bounds"); code != http.StatusOK {
				t.Fatal(code)
			}
			if reader.cache.runtime.current.Load() != gen {
				t.Fatal("the probe saw the hidden edit; the test does not isolate revalidation")
			}
			chunks := revalidateUntilDiscarded(t, reader.cache, clock, handler, gen, rows/reader.cache.revalidationRows+2)
			if !strings.Contains(log.String(), fmt.Sprintf("runtime row changed at sequence %d", target)) {
				t.Fatalf("revalidation reason not logged: %q", log.String())
			}
			reader.cache.hooks.runtimeProbe = nil
			assertCacheMatchesUncached(t, "after revalidation", store, handler, false)
			t.Logf("found after %d chunks of %d rows (%d rows)", chunks, reader.cache.revalidationRows, rows)
		})
	}
}

// hideSchemaChanges makes the probe report the generation's schema cookie and
// triggers, so only revalidation can see a change made underneath them.
func hideSchemaChanges(cache *evidenceCache, gen *runtimeGeneration) {
	hidden := gen.key
	cache.hooks.runtimeProbe = func(probe *sourceProbe) {
		probe.schemaVersion, probe.triggers = hidden.schemaVersion, hidden.triggers
	}
}

// revalidateUntilDiscarded advances the clock a minute per request until
// revalidation discards gen, and returns the number of chunks it took.
func revalidateUntilDiscarded(t *testing.T, cache *evidenceCache, clock *testClock, handler http.Handler, gen *runtimeGeneration, limit int) int {
	t.Helper()
	chunks := 0
	for cache.runtime.current.Load() == gen {
		if chunks > limit {
			t.Fatalf("revalidation did not find the change within %d chunks", limit)
		}
		clock.Advance(time.Minute)
		serveRecorded(handler, "/history/bounds")
		waitRevalidation(t, cache)
		chunks++
	}
	return chunks
}

// TestRevalidationCatchesARenumberedRow: moving a row to a free sequence
// keeps its content (the digest does not cover the sequence) and the tail, so
// only the index's sequence comparison can see it.
func TestRevalidationCatchesARenumberedRow(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	reader.cache.revalidationRows = 1000
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	tail := reader.cache.runtime.current.Load().key.tail
	gap := appendChained(t, store, tail.seq+5, tail.key, "after-gap")
	appendChained(t, store, tail.seq+6, gap, "after-gap-2")
	serveRecorded(handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	hideSchemaChanges(reader.cache, gen)
	store.writable(t,
		`DROP TRIGGER runtime_events_no_update`,
		fmt.Sprintf(`UPDATE runtime_events SET event_sequence=%d WHERE event_sequence=%d`, tail.seq+3, tail.seq+5),
		`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
	)
	serveRecorded(handler, "/history/bounds")
	if reader.cache.runtime.current.Load() != gen {
		t.Fatal("the probe saw the renumbered row; the test does not isolate revalidation")
	}
	revalidateUntilDiscarded(t, reader.cache, clock, handler, gen, 3)
	if !strings.Contains(log.String(), "runtime row inserted or removed") {
		t.Fatalf("revalidation reason not logged: %q", log.String())
	}
	reader.cache.hooks.runtimeProbe = nil
	assertCacheMatchesUncached(t, "after renumbering", store, handler, false)
}

// appendChained inserts a valid chained row with an explicit sequence and
// returns its hash.
func appendChained(t *testing.T, store equivalenceStore, sequence int64, previous, id string) string {
	t.Helper()
	event := runtimeEvent{sequence: sequence, eventID: id, eventType: "paper.agent_session.state", payload: "{}", previousEventHash: previous, createdRaw: "2026-09-22T10:00:00+08:00"}
	hash := eventDigest(event, previous)
	store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'%s','paper.agent_session.state','{}','%s','%s','2026-09-22T10:00:00+08:00')`, sequence, id, previous, hash))
	return hash
}

// TestDiscardDuringABuildIsNotUndone: a build that began before its base was
// discarded (here by revalidation) is not published over the discard; its
// request probes again and is served from a new build, as the full read
// would have read the store.
func TestDiscardDuringABuildIsNotUndone(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	hideSchemaChanges(reader.cache, gen)
	editRuntimeRow(t, store, gen.index[3].seq)
	store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "during discard"}, equivalenceAt(22, 12, 0))
	store.flush()
	entered, proceed := make(chan struct{}), make(chan struct{})
	var once atomic.Bool
	reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind == "runtime" && once.CompareAndSwap(false, true) {
			close(entered)
			<-proceed
		}
		return nil
	}
	type response struct {
		code int
		body []byte
	}
	result := make(chan response, 1)
	go func() {
		code, body := serveRecorded(handler, "/history/bounds")
		result <- response{code, body}
	}()
	<-entered
	reader.cache.revalidationRows = 1000
	reader.cache.revalidateRuntime(context.Background(), reader)
	if reader.cache.runtime.current.Load() != nil {
		t.Fatal("revalidation did not discard the edited generation")
	}
	close(proceed)
	got := <-result
	wantCode, want := serveRecorded(Handler(openEquivalenceReader(t, store, false)), "/history/bounds")
	if got.code != wantCode || !bytes.Equal(got.body, want) {
		t.Fatalf("the request whose build was discarded: %d %s, uncached %d %s", got.code, got.body, wantCode, want)
	}
	if current := reader.cache.runtime.current.Load(); current == nil || current.lineage == gen.lineage || current.chain.valid {
		t.Fatal("a build that began before the discard was published")
	}
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 2 {
		t.Fatalf("the request was not served from a build after the discard: %d cold builds", cold)
	}
	reader.cache.hooks.chunk, reader.cache.hooks.runtimeProbe = nil, nil
	assertCacheMatchesUncached(t, "after the discard", store, handler, false)
}

// TestEvidenceCacheDoesNotServeAGenerationDiscardedDuringItsProbe: a
// generation discarded while a request probed (by revalidation or a detailed
// day load, which found what no probe can see) is not served to that request
// although its probe matches it; the request probes again.
func TestEvidenceCacheDoesNotServeAGenerationDiscardedDuringItsProbe(t *testing.T) {
	for _, kind := range []string{"runtime", "operations"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			reader := openEquivalenceReader(t, store, true)
			handler := Handler(reader)
			serveRecorded(handler, "/history/bounds")
			cache := reader.cache
			runtimeGen, operationGen := cache.runtime.current.Load(), cache.operations.current.Load()
			if runtimeGen == nil || operationGen == nil {
				t.Fatal("no generations to discard")
			}
			var once sync.Once
			if kind == "runtime" {
				cache.hooks.runtimeProbe = func(*sourceProbe) {
					once.Do(func() { cache.discardRuntime(runtimeGen, "test: revalidation found a change") })
				}
			} else {
				cache.hooks.operationProbe = func(*sourceProbe) {
					once.Do(func() { cache.discardOperations(operationGen, "test: a day load found a change") })
				}
			}
			snapshot, release, err := reader.evidence(context.Background(), "")
			if err != nil {
				t.Fatal(err)
			}
			source := snapshot.source.(generationSource)
			release()
			if (kind == "runtime" && source.runtime == runtimeGen) || (kind == "operations" && source.operations == operationGen) {
				t.Fatalf("the request was served the %s generation discarded while it probed", kind)
			}
			cache.hooks.runtimeProbe, cache.hooks.operationProbe = nil, nil
			assertCacheMatchesUncached(t, "after the discard", store, handler, false)
		})
	}
}

// TestEvidenceCacheRebuildsWhenTheCachedTailRowChanges: the probe reads the
// hash at the cached tail sequence, so a rewritten tail row rebuilds even
// when the schema change is hidden.
func TestEvidenceCacheRebuildsWhenTheCachedTailRowChanges(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	hideSchemaChanges(reader.cache, gen)
	store.writable(t,
		`DROP TRIGGER runtime_events_no_update`,
		fmt.Sprintf(`UPDATE runtime_events SET event_hash='%s' WHERE event_sequence=%d`, strings.Repeat("c", 64), gen.key.tail.seq),
		`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
	)
	assertCacheMatchesUncached(t, "after the tail rewrite", store, handler, false)
	if !strings.Contains(log.String(), "dashboard evidence cache rebuilt: runtime cached tail row changed") {
		t.Fatalf("rebuild reason not logged: %q", log.String())
	}
}

// TestEvidenceBuildRejectsATailChangedDuringTheBuild: a build that does not
// end at exactly the probed tail row is not published; its request probes
// again and is served from the store as it now is.
func TestEvidenceBuildRejectsATailChangedDuringTheBuild(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	before := reader.cache.runtime.current.Load()
	store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "rewritten"}, equivalenceAt(22, 12, 0))
	store.flush()
	var rewrite atomic.Bool
	rewrite.Store(true)
	var rewriteErr atomic.Value
	reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind == "runtime" && rewrite.Swap(false) {
			if err := execRuntime(store.runtimePath,
				`DROP TRIGGER runtime_events_no_update`,
				`UPDATE runtime_events SET event_hash='`+strings.Repeat("d", 64)+`' WHERE event_sequence=(SELECT MAX(event_sequence) FROM runtime_events)`,
				`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
			); err != nil {
				rewriteErr.Store(err.Error())
			}
		}
		return nil
	}
	code, body := serveRecorded(handler, "/history/bounds")
	if value := rewriteErr.Load(); value != nil {
		t.Fatal(value)
	}
	wantCode, want := serveRecorded(Handler(openEquivalenceReader(t, store, false)), "/history/bounds")
	if code != wantCode || !bytes.Equal(body, want) {
		t.Fatalf("after a tail rewritten during the build: %d %s, uncached %d %s", code, body, wantCode, want)
	}
	if current := reader.cache.runtime.current.Load(); current == before || current == nil || current.key.tail.key != strings.Repeat("d", 64) {
		t.Fatal("a build that ended at another tail row was published")
	}
	if appends := reader.cache.runtime.appendBuild.Load(); appends != 1 {
		t.Fatalf("the rejected append was not the first attempt: %d appends", appends)
	}
	reader.cache.hooks.chunk = nil
	assertCacheMatchesUncached(t, "after the rewrite", store, handler, false)
}

// execRuntime runs writer statements without the testing.T, for hooks that
// run on the builder goroutine.
func execRuntime(path string, statements ...string) error {
	db, err := openTestWriter(path)
	if err != nil {
		return err
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err = db.Exec(statement); err != nil {
			return err
		}
	}
	return nil
}

// TestEvidenceBuildDiscardedWhenTheFileIsReplacedDuringIt: the build stats
// the file again before publishing; a file renamed over the path meanwhile
// discards the build and forgets the replaced file's generation, and the next
// request opens and builds the new file.
func TestEvidenceBuildDiscardedWhenTheFileIsReplacedDuringIt(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	rollbackJournal(t, store.runtimePath)
	lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer lazy.Close()
	handler := Handler(lazy)
	serveRecorded(handler, "/history/bounds")
	waitWarm(t, lazy)
	cache := lazy.config.evidenceCache
	before := cache.runtime.current.Load()
	store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "replaced"}, equivalenceAt(22, 12, 0))
	store.flush()
	replacement := filepath.Join(filepath.Dir(store.runtimePath), "replacement.sqlite3")
	var replace atomic.Bool
	replace.Store(true)
	var replaceErr atomic.Value
	cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind == "runtime" && replace.Swap(false) {
			raw, err := os.ReadFile(store.runtimePath)
			if err == nil {
				err = os.WriteFile(replacement, raw, 0o600)
			}
			if err == nil {
				err = os.Rename(replacement, store.runtimePath)
			}
			if err != nil {
				replaceErr.Store(err.Error())
			}
		}
		return nil
	}
	if code, body := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
		t.Fatalf("a build whose file was replaced must be unavailable: %d %s", code, body)
	}
	if value := replaceErr.Load(); value != nil {
		t.Fatal(value)
	}
	if current := cache.runtime.current.Load(); current != nil {
		t.Fatalf("a build whose file was replaced was published, or the replaced file's generation kept (before: %v)", current == before)
	}
	cache.hooks.chunk = nil
	assertCacheMatchesUncached(t, "after the replacement", store, handler, false)
	if cold := cache.runtime.coldBuilds.Load(); cold != 2 {
		t.Fatalf("the replaced file must be built from its first row: %d", cold)
	}
}

// hideRowCounts makes the revalidation tick's row counts delta lower, as if
// an inserted row were not there, so a test can isolate the chunk re-reads or
// an on-demand load from the tick's row count.
func hideRowCounts(cache *evidenceCache, runtimeDelta, operationDelta int64) {
	cache.hooks.tickRows = func(kind string, rows *int64) {
		if kind == "runtime" {
			*rows -= runtimeDelta
		} else {
			*rows -= operationDelta
		}
	}
}

// revalidationTick advances the clock a minute and serves a request, which
// starts one revalidation tick, and waits for the tick.
func revalidationTick(t *testing.T, cache *evidenceCache, clock *testClock, handler http.Handler) {
	t.Helper()
	clock.Advance(time.Minute)
	serveRecorded(handler, "/history/bounds")
	waitRevalidation(t, cache)
}

// TestRowCountTickCatchesARowInsertedIntoAGap: a plain INSERT with an
// explicit sequence below the tail (which no append-only trigger refuses)
// leaves the tail and its row unchanged; the next revalidation tick's row
// count finds it (instead of a full pass), and the rebuild shows the broken
// chain.
func TestRowCountTickCatchesARowInsertedIntoAGap(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	tail := reader.cache.runtime.current.Load().key.tail
	appended := runtimeEvent{sequence: tail.seq + 5, eventID: "after-gap", eventType: "paper.agent_session.state", payload: "{}", previousEventHash: tail.key, createdRaw: "2026-09-22T10:00:00+08:00"}
	appended.eventHash = eventDigest(appended, tail.key)
	store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'after-gap','paper.agent_session.state','{}','%s','%s','2026-09-22T10:00:00+08:00')`, appended.sequence, tail.key, appended.eventHash))
	serveRecorded(handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'gap-row','paper.agent_session.state','{}','x','y','2026-09-22T09:00:00+08:00')`, tail.seq+2))
	reader.cache.revalidationRows = 1
	revalidationTick(t, reader.cache, clock, handler)
	if reader.cache.runtime.current.Load() == gen {
		t.Fatal("the tick did not see the gap insert")
	}
	if !strings.Contains(log.String(), fmt.Sprintf("dashboard evidence cache rebuilt: runtime has %d rows up to its tail, generation %d", gen.key.rows+1, gen.key.rows)) {
		t.Fatalf("rebuild reason not logged: %q", log.String())
	}
	assertReviewTargetsMatchUncached(t, "after the gap insert", store, handler)
	if _, body := serveRecorded(handler, "/history/bounds"); !bytes.Contains(body, []byte("history.runtime_evidence_integrity")) {
		t.Fatal("the inserted row must break the chain")
	}
}

// TestRevalidationCatchesARowInsertedIntoAGap: with the tick's row count
// hidden, the chunk re-read still finds a row inserted below the tail.
func TestRevalidationCatchesARowInsertedIntoAGap(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	reader := openEquivalenceReader(t, store, true)
	reader.cache.revalidationRows = 1000
	handler := Handler(reader)
	if _, body := serveRecorded(handler, "/history/bounds"); bytes.Contains(body, []byte("history.runtime_evidence_integrity")) {
		t.Fatal("fixture already broken")
	}
	tail := reader.cache.runtime.current.Load().key.tail
	// Append a valid row that leaves a gap below it, then fill the gap.
	appended := runtimeEvent{sequence: tail.seq + 5, eventID: "after-gap", eventType: "paper.agent_session.state", payload: "{}", previousEventHash: tail.key, createdRaw: "2026-09-22T10:00:00+08:00"}
	appended.eventHash = eventDigest(appended, tail.key)
	store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'after-gap','paper.agent_session.state','{}','%s','%s','2026-09-22T10:00:00+08:00')`, appended.sequence, tail.key, appended.eventHash))
	serveRecorded(handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	if gen.key.tail.seq != appended.sequence || !gen.chain.valid {
		t.Fatalf("the valid append was not taken: %+v", gen.key.tail)
	}
	hideRowCounts(reader.cache, 1, 0)
	store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'gap-row','paper.agent_session.state','{}','x','y','2026-09-22T09:00:00+08:00')`, tail.seq+2))
	serveRecorded(handler, "/history/bounds")
	if reader.cache.runtime.current.Load() != gen {
		t.Fatal("the probe saw the gap insert; the test does not isolate revalidation")
	}
	for attempt := 0; reader.cache.runtime.current.Load() == gen; attempt++ {
		if attempt > 3 {
			t.Fatal("revalidation did not find the inserted row")
		}
		clock.Advance(time.Minute)
		serveRecorded(handler, "/history/bounds")
		waitRevalidation(t, reader.cache)
	}
	reader.cache.hooks.runtimeProbe, reader.cache.hooks.operationProbe, reader.cache.hooks.tickRows = nil, nil, nil
	assertCacheMatchesUncached(t, "after gap insert", store, handler, false)
	if _, body := serveRecorded(handler, "/history/bounds"); !bytes.Contains(body, []byte("history.runtime_evidence_integrity")) {
		t.Fatal("the inserted row must break the chain")
	}
}

// TestRevalidationCompletesAPassOverAnUnchangedStore: a full pass ends at the
// tail with the generation's cursor and integrity, and starts over.
func TestRevalidationCompletesAPassOverAnUnchangedStore(t *testing.T) {
	for _, variant := range []string{"full", "broken_chain"} {
		store := historyEquivalenceStore(t, variant)
		clock := newTestClock(store.now())
		store.now = clock.Now
		reader := openEquivalenceReader(t, store, true)
		reader.cache.revalidationRows = 9
		handler := Handler(reader)
		serveRecorded(handler, "/history/bounds")
		reader.cache.revalidationOperationRows = 9
		gen, ops := reader.cache.runtime.current.Load(), reader.cache.operations.current.Load()
		chunks := len(gen.index)/9 + 1
		if more := len(ops.groups) + 1; more > chunks {
			chunks = more
		}
		for chunk := 0; chunk < 2*chunks+1; chunk++ {
			clock.Advance(time.Minute)
			serveRecorded(handler, "/history/bounds")
			waitRevalidation(t, reader.cache)
		}
		if reader.cache.runtime.current.Load() != gen || reader.cache.operations.current.Load() != ops {
			t.Fatalf("%s: revalidation discarded an unchanged generation", variant)
		}
		if reader.cache.reval.passes < 2 || reader.cache.reval.operationPasses < 2 {
			t.Fatalf("%s: %d Runtime and %d Operation Log completed passes", variant, reader.cache.reval.passes, reader.cache.reval.operationPasses)
		}
	}
}

// TestEvidenceCacheFollowsAFileRenamedOverThePath: a smaller or larger store
// renamed over the path is served exactly as a fresh uncached Reader serves
// it.
func TestEvidenceCacheFollowsAFileRenamedOverThePath(t *testing.T) {
	for _, size := range []string{"smaller", "larger"} {
		t.Run(size, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			rollbackJournal(t, store.runtimePath)
			lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, nil)
			if err != nil {
				t.Fatal(err)
			}
			defer lazy.Close()
			handler := Handler(lazy)
			assertCacheMatchesUncached(t, "before", store, handler, false)
			// A Reader used directly has no LazyReader to reopen it: once its
			// file is replaced it must refuse, not serve the old file.
			bare := openEquivalenceReader(t, store, true)
			serveRecorded(Handler(bare), "/history/bounds")
			replacement := filepath.Join(filepath.Dir(store.runtimePath), "replacement.sqlite3")
			if size == "larger" {
				raw, err := os.ReadFile(store.runtimePath)
				if err != nil {
					t.Fatal(err)
				}
				if err = os.WriteFile(replacement, raw, 0o600); err != nil {
					t.Fatal(err)
				}
				other := store
				other.runtimePath = replacement
				store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "replacement"}, equivalenceAt(22, 11, 0))
				other.writer.write(replacement, filepath.Join(t.TempDir(), "unused-operation-log.sqlite3"))
				store.writer.flushed()
			} else {
				small := historyEquivalenceStore(t, "no_ledger")
				rollbackJournal(t, small.runtimePath)
				raw, err := os.ReadFile(small.runtimePath)
				if err != nil {
					t.Fatal(err)
				}
				if err = os.WriteFile(replacement, raw, 0o600); err != nil {
					t.Fatal(err)
				}
			}
			rollbackJournal(t, replacement)
			if err = os.Rename(replacement, store.runtimePath); err != nil {
				t.Fatal(err)
			}
			assertCacheMatchesUncached(t, "after rename", store, handler, false)
			for _, target := range []string{"/history/bounds", "/today?trading_date=2026-09-22"} {
				if code, body := serveRecorded(Handler(bare), target); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
					t.Fatalf("%s: a Reader whose file was replaced served %d %s", target, code, body)
				}
			}
			if lazy.config.evidenceCache.runtime.coldBuilds.Load() != 2 {
				t.Fatalf("a replaced file must be built from its first row: %d", lazy.config.evidenceCache.runtime.coldBuilds.Load())
			}
		})
	}
}

// rollbackJournal switches a fixture out of WAL so the file alone is the
// whole database and can be renamed.
func rollbackJournal(t *testing.T, path string) {
	t.Helper()
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	if _, err = db.Exec(`PRAGMA journal_mode=DELETE`); err != nil {
		t.Fatal(err)
	}
}

// TestEvidenceCacheIsBypassedWithoutAppendOnlyTriggers: without the triggers
// the cache cannot rely on appends, so every request reads every row.
func TestEvidenceCacheIsBypassedWithoutAppendOnlyTriggers(t *testing.T) {
	for _, trigger := range []string{"drop", "weaken"} {
		t.Run(trigger, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			reader := openEquivalenceReader(t, store, true)
			handler := Handler(reader)
			serveRecorded(handler, "/history/bounds")
			if reader.cache.runtime.current.Load() == nil {
				t.Fatal("no generation before the trigger change")
			}
			statements := []string{`DROP TRIGGER runtime_events_no_delete`}
			if trigger == "weaken" {
				statements = append(statements, `CREATE TRIGGER runtime_events_no_delete BEFORE DELETE ON runtime_events WHEN 0 BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`)
			}
			store.writable(t, statements...)
			assertCacheMatchesUncached(t, trigger, store, handler, false)
			if reader.cache.runtime.current.Load() != nil {
				t.Fatal("a generation was kept without append-only triggers")
			}
			if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
				t.Fatalf("the cache built a generation without append-only triggers: %d", cold)
			}
		})
	}
}

// TestPrivateRuntimeSlotIsReleasedWhenTheAcquisitionPanics: a request that
// holds a private Runtime generation (a store without the append-only
// triggers) and panics before it projects (here in the Operation Log
// acquisition; net/http recovers a handler's panic) releases the private
// slot, so the next request is served instead of queuing for it until its
// deadline, for as long as the process runs.
func TestPrivateRuntimeSlotIsReleasedWhenTheAcquisitionPanics(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	store.writable(t, `DROP TRIGGER runtime_events_no_delete`)
	var once sync.Once
	reader.cache.hooks.operationProbe = func(*sourceProbe) {
		once.Do(func() { panic("test: operation log acquisition") })
	}
	recovered := func() (value any) {
		defer func() { value = recover() }()
		if _, release, err := reader.evidence(context.Background(), ""); err == nil {
			release()
		}
		return nil
	}()
	if recovered == nil {
		t.Fatal("the acquisition did not panic")
	}
	if held := len(reader.cache.privateRuntimeSlot); held != 0 {
		t.Fatalf("the request that panicked kept the private Runtime slot: %d held", held)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	_, release, err := reader.evidence(ctx, "")
	if err != nil {
		t.Fatalf("the next private request was not served: %v", err)
	}
	release()
	assertCacheMatchesUncached(t, "after the panic", store, Handler(reader), false)
}

// TestEvidenceBuildIsNeverPublishedWhenCanceledOrFailed: a build stopped by
// Close, or failing at a chunk, publishes nothing, and its waiting request
// fails instead of being served partial Evidence.
func TestEvidenceBuildIsNeverPublishedWhenCanceledOrFailed(t *testing.T) {
	t.Run("close", func(t *testing.T) {
		store := historyEquivalenceStore(t, "full")
		reader := openEquivalenceReader(t, store, true)
		reader.cache.chunkRows = 5
		entered := make(chan struct{}, 1)
		chunks := 0
		reader.cache.hooks.chunk = func(ctx context.Context, kind string) error {
			chunks++
			if chunks == 3 {
				entered <- struct{}{}
				<-ctx.Done()
				return ctx.Err()
			}
			return nil
		}
		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
		defer cancel()
		result := make(chan error, 1)
		go func() {
			_, err := reader.HistoryBounds(ctx)
			result <- err
		}()
		<-entered
		if err := reader.Close(); err != nil {
			t.Fatal(err)
		}
		if err := <-result; !errors.Is(err, ErrDatabaseUnavailable) {
			t.Fatalf("a request waiting for a canceled build must be unavailable: %v", err)
		}
		if reader.cache.runtime.current.Load() != nil {
			t.Fatal("a canceled build was published")
		}
	})
	t.Run("chunk error", func(t *testing.T) {
		store := historyEquivalenceStore(t, "full")
		reader := openEquivalenceReader(t, store, true)
		reader.cache.chunkRows = 5
		chunks := 0
		reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
			chunks++
			if kind == "runtime" && chunks == 4 {
				return errors.New("injected")
			}
			return nil
		}
		handler := Handler(reader)
		if code, body := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
			t.Fatalf("a failed build must be dashboard_unavailable: %d %s", code, body)
		}
		if reader.cache.runtime.current.Load() != nil {
			t.Fatal("a failed build was published")
		}
		reader.cache.hooks.chunk = nil
		assertCacheMatchesUncached(t, "after failure", store, handler, false)
	})
	t.Run("append error", func(t *testing.T) {
		store := historyEquivalenceStore(t, "full")
		reader := openEquivalenceReader(t, store, true)
		handler := Handler(reader)
		serveRecorded(handler, "/history/bounds")
		before := reader.cache.runtime.current.Load()
		store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "delta"}, equivalenceAt(22, 12, 0))
		store.flush()
		reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
			if kind == "runtime" {
				return errors.New("injected")
			}
			return nil
		}
		for _, target := range []string{"/history/bounds", "/today?trading_date=2026-09-22"} {
			if code, body := serveRecorded(handler, target); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
				t.Fatalf("%s: a failed append must be dashboard_unavailable: %d %s", target, code, body)
			}
		}
		if reader.cache.runtime.current.Load() != before {
			t.Fatal("a failed append replaced the generation")
		}
		reader.cache.hooks.chunk = nil
		assertCacheMatchesUncached(t, "after the append error", store, handler, false)
		if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
			t.Fatalf("a failed append must not force a rebuild: %d", cold)
		}
	})
}

// TestEvidenceCacheSurvivesALazyReaderReopen: a reopened Reader checks the
// kept generation against the store instead of building from the first row.
func TestEvidenceCacheSurvivesALazyReaderReopen(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer lazy.Close()
	handler := Handler(lazy)
	serveRecorded(handler, "/history/bounds")
	first := lazy.reader
	lazy.mu.Lock()
	lazy.reader = nil
	lazy.mu.Unlock()
	_ = first.Close()
	assertCacheMatchesUncached(t, "after reopen", store, handler, false)
	if lazy.reader == first || lazy.reader == nil {
		t.Fatal("the Reader was not reopened")
	}
	if cold := lazy.config.evidenceCache.runtime.coldBuilds.Load(); cold != 1 {
		t.Fatalf("a reopen rebuilt the generation: %d", cold)
	}
}

// TestEvidenceCacheBuildsOnceForConcurrentRequests: concurrent requests at a
// cold start share one build.
func TestEvidenceCacheBuildsOnceForConcurrentRequests(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	var wait sync.WaitGroup
	codes := make([]int, 8)
	start := make(chan struct{})
	for index := range codes {
		wait.Add(1)
		go func() {
			defer wait.Done()
			<-start
			target := []string{"/history/bounds", "/history/performance?range=all", "/today?trading_date=2026-09-22", "/history/day?trading_date=2026-09-18"}[index%4]
			codes[index], _ = serveRecorded(handler, target)
		}()
	}
	close(start)
	wait.Wait()
	for index, code := range codes {
		if code != http.StatusOK {
			t.Fatalf("request %d: %d", index, code)
		}
	}
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
		t.Fatalf("concurrent requests built %d generations", cold)
	}
}

// TestEvidenceBuildWaitsForTheSlotWithoutDeadlock: a request holding the
// Evidence slot (as /paper/session does) delays a cold build, which waits for
// the slot instead of the request waiting for the build; once the slot is
// free the waiting history request completes.
func TestEvidenceBuildWaitsForTheSlotWithoutDeadlock(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	release, err := reader.acquireEvidence(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	done := make(chan int, 1)
	go func() {
		code, _ := serveRecorded(Handler(reader), "/history/performance?range=all")
		done <- code
	}()
	select {
	case code := <-done:
		t.Fatalf("the build ran while the slot was held: %d", code)
	case <-time.After(100 * time.Millisecond):
	}
	release()
	select {
	case code := <-done:
		if code != http.StatusOK {
			t.Fatalf("history after the slot freed: %d", code)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("the history request did not complete after the slot was released")
	}
	if len(reader.evidenceSlots) != 0 {
		t.Fatal("the slot leaked")
	}
	// A request that waits for a build past its deadline ends with 504.
	reader2 := openEquivalenceReader(t, store, true)
	hold, err := reader2.acquireEvidence(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	response := httptest.NewRecorder()
	Handler(reader2).ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/history/bounds", nil).WithContext(ctx))
	if response.Code != http.StatusGatewayTimeout {
		t.Fatalf("waiting for the builder past the deadline must be 504: %d %s", response.Code, response.Body.String())
	}
	hold()
}

// TestCanceledHealthCheckKeepsTheReader: a health request that ended is not a
// store failure.
func TestCanceledHealthCheckKeepsTheReader(t *testing.T) {
	{
		store := historyEquivalenceStore(t, "full")
		lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, Now: store.now}, time.Minute, nil)
		if err != nil {
			t.Fatal(err)
		}
		if !lazy.DataSourceAvailable(context.Background()) {
			t.Fatal("store did not open")
		}
		opened := lazy.reader
		ctx, cancel := context.WithCancel(context.Background())
		cancel()
		if lazy.DataSourceAvailable(ctx) {
			t.Fatal("a canceled check reported available")
		}
		if lazy.reader != opened {
			t.Fatal("a canceled health check closed the Reader")
		}
		if !lazy.DataSourceAvailable(context.Background()) {
			t.Fatal("store unavailable after a canceled check")
		}
		_ = lazy.Close()
	}
}

// TestEvidenceHandlesRefuseWrites: every handle is read-only twice over.
func TestEvidenceHandlesRefuseWrites(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	serveRecorded(Handler(reader), "/history/bounds")
	operationDB, _, err := reader.opLog.handle(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for name, db := range map[string]*sql.DB{"probe": reader.db, "build": reader.buildDB, "operation log": operationDB} {
		var queryOnly int
		if err := db.QueryRow(`PRAGMA query_only`).Scan(&queryOnly); err != nil || queryOnly != 1 {
			t.Fatalf("%s: query_only=%d %v", name, queryOnly, err)
		}
		for _, statement := range []string{`INSERT INTO runtime_events(event_id,event_type,payload_json,event_hash,created_at) VALUES('x','x','{}','x','x')`, `INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,replay,details_json) VALUES('x','paper','x','x','x','x','succeeded','x',0,'{}')`, `CREATE TABLE written(x)`} {
			if _, err := db.Exec(statement); err == nil {
				t.Fatalf("%s accepted %s", name, statement)
			}
		}
	}
}

// TestEvidenceRangeQueriesUseTheRowidRange: the per-request probe and the
// append reads are bounded by the rowid (the probe's whole-table row count
// scans the smallest index), and the on-demand day loads and the
// revalidation reads use their indexes; none sorts.
func TestEvidenceRangeQueriesUseTheRowidRange(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	operationDB, _, err := reader.opLog.handle(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	plan := func(db *sql.DB, query string, args ...any) string {
		rows, err := db.Query(`EXPLAIN QUERY PLAN `+query, args...)
		if err != nil {
			t.Fatal(err)
		}
		defer rows.Close()
		var lines []string
		for rows.Next() {
			var id, parent, unused int
			var detail string
			if err := rows.Scan(&id, &parent, &unused, &detail); err != nil {
				t.Fatal(err)
			}
			lines = append(lines, detail)
		}
		return strings.Join(lines, "; ")
	}
	for name, check := range map[string]struct {
		db    *sql.DB
		query string
		args  []any
		want  string
	}{
		"runtime range":        {reader.buildDB, `SELECT ` + runtimeEventColumns + ` FROM runtime_events WHERE event_sequence>? AND event_sequence<=? ORDER BY event_sequence LIMIT ?`, []any{1, 2, 3}, "USING INTEGER PRIMARY KEY (rowid>? AND rowid<?)"},
		"runtime tail":         {reader.db, `SELECT event_sequence,event_hash FROM runtime_events ORDER BY event_sequence DESC LIMIT 1`, nil, "SCAN runtime_events"},
		"runtime cached":       {reader.db, `SELECT ` + runtimeEventColumns + ` FROM runtime_events WHERE event_sequence=?`, []any{1}, "USING INTEGER PRIMARY KEY (rowid=?)"},
		"runtime rows":         {reader.db, `SELECT COUNT(*) FROM runtime_events`, nil, "USING COVERING INDEX"},
		"runtime rows above":   {reader.db, `SELECT COUNT(*) FROM runtime_events WHERE event_sequence>?`, []any{1}, "USING INTEGER PRIMARY KEY (rowid>?)"},
		"operation cached":     {operationDB, `SELECT event_id,mode FROM operation_log_events WHERE event_sequence=?`, []any{1}, "USING INTEGER PRIMARY KEY (rowid=?)"},
		"operation rows":       {operationDB, `SELECT COUNT(*) FROM operation_log_events`, nil, "USING COVERING INDEX"},
		"operation rows above": {operationDB, `SELECT COUNT(*) FROM operation_log_events WHERE event_sequence>?`, []any{1}, "USING INTEGER PRIMARY KEY (rowid>?)"},
		"operation build rows": {operationDB, `SELECT COUNT(*) FROM operation_log_events WHERE event_sequence>? AND event_sequence<=?`, []any{1, 2}, "USING INTEGER PRIMARY KEY (rowid>? AND rowid<?)"},
		"operation range":      {operationDB, `SELECT ` + operationEventColumns + ` FROM operation_log_events NOT INDEXED WHERE event_sequence>? AND event_sequence<=? AND mode=? ORDER BY event_sequence LIMIT ?`, []any{1, 2, "paper", 3}, "USING INTEGER PRIMARY KEY (rowid>? AND rowid<?)"},
		"operation tail":       {operationDB, `SELECT event_sequence,event_id FROM operation_log_events ORDER BY event_sequence DESC LIMIT 1`, nil, "SCAN operation_log_events"},
		"operation day":        {operationDB, `SELECT ` + operationEventColumns + ` FROM operation_log_events WHERE mode=? AND trading_date=? ORDER BY event_sequence`, []any{"paper", "2026-09-22"}, "USING INDEX idx_operation_log_day (mode=? AND trading_date=?)"},
		"runtime day detail":   {reader.buildDB, `SELECT ` + runtimeEventColumns + ` FROM runtime_events WHERE cycle_id=? AND event_sequence<=? AND event_type='` + portfolioLedgerEventType + `' ORDER BY event_sequence`, []any{"agent-paper-20260922", 99}, "USING INDEX idx_events_cycle (cycle_id=? AND event_sequence<?)"},
		"operation day detail": {operationDB, `SELECT ` + operationEventColumns + ` FROM operation_log_events WHERE mode=? AND trading_date=? AND event_sequence<=? ORDER BY event_sequence`, []any{"paper", "2026-09-22", 99}, "USING INDEX idx_operation_log_day (mode=? AND trading_date=? AND event_sequence<?)"},
		"operation count":      {operationDB, `SELECT COUNT(1) FROM operation_log_events WHERE mode=? AND event_sequence<=?`, []any{"paper", 99}, "idx_operation_log_day"},
	} {
		got := plan(check.db, check.query, check.args...)
		if !strings.Contains(got, check.want) || strings.Contains(got, "TEMP B-TREE") {
			t.Fatalf("%s: plan %q, want %q without a sort", name, got, check.want)
		}
	}
}

// TestReaderCloseStopsBackgroundWork: Close cancels and waits for builds and
// revalidation running on the Reader's handles.
func TestReaderCloseStopsBackgroundWork(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	serveRecorded(handler, "/history/bounds")
	store.writer.agentState("agent-paper-20260922", "agent_waiting_entry", map[string]any{"reason": "close"}, equivalenceAt(22, 12, 0))
	store.flush()
	var stopped atomic.Bool
	entered := make(chan struct{})
	reader.cache.hooks.chunk = func(ctx context.Context, _ string) error {
		close(entered)
		<-ctx.Done()
		stopped.Store(true)
		return ctx.Err()
	}
	go serveRecorded(handler, "/history/bounds")
	<-entered
	if err := reader.Close(); err != nil {
		t.Fatal(err)
	}
	if !stopped.Load() {
		t.Fatal("Close returned before the build stopped")
	}
	if reader.background.run(func(context.Context) {}) {
		t.Fatal("a closed Reader started background work")
	}
}

// TestCacheConcurrentReadersAndAppender runs request loops, an appender and
// revalidation ticks together (run with -race), and ends equal to uncached.
func TestCacheConcurrentReadersAndAppender(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	reader := openEquivalenceReader(t, store, true)
	reader.cache.revalidationRows = 13
	reader.cache.chunkRows = 17
	handler := Handler(reader)
	stop := make(chan struct{})
	var wait sync.WaitGroup
	failures := make(chan string, 64)
	targets := []string{"/history/bounds", "/history/performance?range=all", "/history/operations?range=all&limit=20", "/today?trading_date=2026-09-22", "/history/day?trading_date=2026-09-23", "/history/trades?range=all"}
	for worker := 0; worker < 4; worker++ {
		wait.Add(1)
		go func() {
			defer wait.Done()
			for index := worker; ; index++ {
				select {
				case <-stop:
					return
				default:
				}
				if code, body := serveRecorded(handler, targets[index%len(targets)]); code != http.StatusOK {
					select {
					case failures <- fmt.Sprintf("%s: %d %s", targets[index%len(targets)], code, body):
					default:
					}
				}
				clock.Advance(20 * time.Second)
			}
		}()
	}
	stopped := false
	stopWorkers := func() {
		if !stopped {
			stopped = true
			close(stop)
			wait.Wait()
		}
	}
	defer stopWorkers()
	rng := rand.New(rand.NewPCG(5, 5))
	open := heldDayLanePosition(store.writer)
	for round := 0; round < 8; round++ {
		appendRound(t, store, rng, round, &open)
		time.Sleep(20 * time.Millisecond)
	}
	stopWorkers()
	close(failures)
	for failure := range failures {
		t.Fatal(failure)
	}
	waitRevalidation(t, reader.cache)
	assertCacheMatchesUncached(t, "after the concurrent run", store, handler, false)
}

// benchmarkChain is a Runtime store of chained heartbeat events with a writer
// that keeps appending to it.
type benchmarkChain struct {
	path     string
	sequence int64
	previous string
}

func newBenchmarkChain(b *testing.B, rows int) *benchmarkChain {
	b.Helper()
	path := filepath.Join(b.TempDir(), "runtime.sqlite3")
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: path})
	if err != nil {
		b.Fatal(err)
	}
	if err = store.Close(); err != nil {
		b.Fatal(err)
	}
	chain := &benchmarkChain{path: path}
	chain.append(b, rows)
	return chain
}

func (c *benchmarkChain) append(b *testing.B, rows int) {
	b.Helper()
	db, err := sql.Open("sqlite", c.path)
	if err != nil {
		b.Fatal(err)
	}
	defer db.Close()
	tx, err := db.Begin()
	if err != nil {
		b.Fatal(err)
	}
	defer tx.Rollback()
	at := time.Date(2026, 10, 20, 8, 45, 0, 0, taipei)
	payload := `{"ledger":{"revision":12,"state":{"positions":[]}},"reason":"verified_account_snapshot","source_sha256":"` + strings.Repeat("d", 64) + `"}`
	for index := 0; index < rows; index++ {
		c.sequence++
		created := at.Add(time.Duration(c.sequence) * time.Second).Format(time.RFC3339Nano)
		event := runtimeEvent{sequence: c.sequence, eventID: fmt.Sprintf("bench-%d", c.sequence), eventType: "schedule.heartbeat", cycleID: "agent-paper-20261020", payload: payload, createdRaw: created}
		hash := eventDigest(event, c.previous)
		if _, err = tx.Exec(`INSERT INTO runtime_events(event_sequence,event_id,event_type,cycle_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?)`, event.sequence, event.eventID, event.eventType, event.cycleID, event.payload, nullableString(c.previous), hash, created); err != nil {
			b.Fatal(err)
		}
		c.previous = hash
	}
	if err = tx.Commit(); err != nil {
		b.Fatal(err)
	}
}

func benchmarkCachedReader(b *testing.B, chain *benchmarkChain) *Reader {
	b.Helper()
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: chain.path, Now: fixedNow})
	if err != nil {
		b.Fatal(err)
	}
	b.Cleanup(func() { reader.Close() })
	if _, _, _, err = reader.cache.acquireRuntime(context.Background(), reader, "", acquireForRequest); err != nil {
		b.Fatal(err)
	}
	return reader
}

// BenchmarkProbeUnchanged is the per-request cost when nothing was appended:
// one stat and one read transaction, independent of the chain length.
func BenchmarkProbeUnchanged(b *testing.B) {
	for _, rows := range []int{1000, 20000} {
		b.Run(fmt.Sprintf("rows=%d", rows), func(b *testing.B) {
			reader := benchmarkCachedReader(b, newBenchmarkChain(b, rows))
			ctx := context.Background()
			for b.Loop() {
				if _, _, _, err := reader.cache.acquireRuntime(ctx, reader, "", acquireForRequest); err != nil {
					b.Fatal(err)
				}
			}
			if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
				b.Fatalf("%d cold builds", cold)
			}
		})
	}
}

// BenchmarkDeltaOneMinute verifies one minute of production appends (about
// three Runtime rows) on top of a long chain.
func BenchmarkDeltaOneMinute(b *testing.B) {
	chain := newBenchmarkChain(b, 20000)
	reader := benchmarkCachedReader(b, chain)
	ctx := context.Background()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		b.StopTimer()
		chain.append(b, 3)
		b.StartTimer()
		if _, _, _, err := reader.cache.acquireRuntime(ctx, reader, "", acquireForRequest); err != nil {
			b.Fatal(err)
		}
	}
	b.StopTimer()
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
		b.Fatalf("%d cold builds", cold)
	}
}
