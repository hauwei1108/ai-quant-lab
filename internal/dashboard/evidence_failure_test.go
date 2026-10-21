package dashboard

import (
	"bytes"
	"context"
	"database/sql"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

// These tests cover the review of Phase 2a-1: rows changed underneath the
// append-only triggers, panics in cache work, private generations without the
// triggers, transient cache states, a store restored at its path, the
// Operation Log build's end-of-range check, the Evidence slot during a cold
// build, the warm-up and the ledger timeline decode.

// reviewTargets are the routes that show every change these tests make (the
// chain integrity, the day's ledger and timeline, the Operation Log rows); a
// full sweep of every route per case would take minutes under -race.
var reviewTargets = []string{"/history/bounds", "/history/performance?range=all", "/history/operations?range=all", "/history/day?trading_date=2026-09-22", "/timeline?trading_date=2026-09-22", "/today?trading_date=2026-09-22"}

// assertReviewTargetsMatchUncached is assertCacheMatchesUncached over
// reviewTargets.
func assertReviewTargetsMatchUncached(t *testing.T, label string, store equivalenceStore, cached http.Handler) {
	t.Helper()
	reference := Handler(openEquivalenceReader(t, store, false))
	for _, target := range reviewTargets {
		wantCode, want := serveRecorded(reference, target)
		gotCode, got := serveRecorded(cached, target)
		if wantCode != gotCode || !bytes.Equal(want, got) {
			t.Fatalf("%s %s: cached %d differs from uncached %d\nwant %s\n got %s", label, target, gotCode, wantCode, want, got)
		}
	}
}

func schemaVersionOf(t *testing.T, path string) int64 {
	t.Helper()
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var version int64
	if err = db.QueryRow(`PRAGMA schema_version`).Scan(&version); err != nil {
		t.Fatal(err)
	}
	return version
}

// moveRuntimeRowToTail re-inserts the row at sequence after the tail with
// INSERT OR REPLACE, chained to the tail: its event_id conflict deletes the
// original without firing the delete trigger.
func moveRuntimeRowToTail(t *testing.T, store equivalenceStore, sequence int64, tail evidenceTail) {
	t.Helper()
	db, err := openTestWriter(store.runtimePath)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var event runtimeEvent
	if err = db.QueryRow(`SELECT event_id,event_type,COALESCE(release_id,''),COALESCE(cycle_id,''),COALESCE(schedule_id,''),payload_json,created_at FROM runtime_events WHERE event_sequence=?`, sequence).Scan(&event.eventID, &event.eventType, &event.releaseID, &event.cycleID, &event.scheduleID, &event.payload, &event.createdRaw); err != nil {
		t.Fatal(err)
	}
	hash := eventDigest(event, tail.key)
	if _, err = db.Exec(`INSERT OR REPLACE INTO runtime_events(event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)`,
		tail.seq+1, event.eventID, event.eventType, nullableString(event.releaseID), nullableString(event.cycleID), nullableString(event.scheduleID), event.payload, tail.key, hash, event.createdRaw); err != nil {
		t.Fatal(err)
	}
}

// TestReplaceUnderTheTriggersIsFound: INSERT OR REPLACE changes rows without
// firing the append-only delete trigger (recursive_triggers is off) and
// without changing the schema cookie. A replaced tail row is found by the
// probe's fingerprint of the cached tail row at the next request; a row moved
// to the tail (its old sequence deleted by the event_id conflict) by the next
// revalidation tick's row count, instead of after a full revalidation pass.
func TestReplaceUnderTheTriggersIsFound(t *testing.T) {
	for _, kind := range []string{"tail row", "row moved to the tail"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			clock := newTestClock(store.now())
			store.now = clock.Now
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			handler := Handler(reader)
			serveEquivalence(t, handler, "/history/bounds")
			gen := reader.cache.runtime.current.Load()
			want := "runtime cached tail row changed"
			switch kind {
			case "tail row":
				store.writable(t, fmt.Sprintf(`INSERT OR REPLACE INTO runtime_events(event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) SELECT event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json||' ',previous_event_hash,event_hash,created_at FROM runtime_events WHERE event_sequence=%d`, gen.key.tail.seq))
			case "row moved to the tail":
				moveRuntimeRowToTail(t, store, gen.index[3].seq, gen.key.tail)
				want = fmt.Sprintf("runtime has %d rows up to its tail, generation %d", gen.key.rows, gen.key.rows+1)
			}
			if version := schemaVersionOf(t, store.runtimePath); version != gen.key.schemaVersion {
				t.Fatalf("the change touched the schema (%d, generation %d); the test does not exercise REPLACE under the triggers", version, gen.key.schemaVersion)
			}
			if kind == "row moved to the tail" {
				// The probe takes the moved row as an append; the tick finds
				// the row missing below it.
				serveEquivalence(t, handler, "/history/bounds")
				revalidationTick(t, reader.cache, clock, handler)
			}
			assertReviewTargetsMatchUncached(t, kind, store, handler)
			if !strings.Contains(log.String(), want) {
				t.Fatalf("rebuild reason not logged: %q", log.String())
			}
			if _, body := serveRecorded(handler, "/history/bounds"); !bytes.Contains(body, []byte("history.runtime_evidence_integrity")) {
				t.Fatal("the replaced row must break the chain")
			}
		})
	}
}

// TestOperationLogChangesUnderTheTriggersAreFound: the same for the
// Operation Log, plus a row inserted into a sequence gap below the tail.
func TestOperationLogChangesUnderTheTriggersAreFound(t *testing.T) {
	for _, kind := range []string{"tail row", "row moved to the tail", "row inserted into a gap"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			clock := newTestClock(store.now())
			store.now = clock.Now
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			handler := Handler(reader)
			serveEquivalence(t, handler, "/history/bounds")
			tail := reader.cache.operations.current.Load().key.tail
			execOperationLog(t, store.operationPath, fmt.Sprintf(`INSERT INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(%d,'paper-tail','paper','2026-09-22','agent-paper-20260922','runtime','entry.result','succeeded',NULL,'2026-09-22T09:31:00+08:00',0,0,'{"position":1}')`, tail.seq+5))
			serveEquivalence(t, handler, "/history/bounds")
			gen := reader.cache.operations.current.Load()
			if gen.key.tail.seq != tail.seq+5 {
				t.Fatalf("the append was not taken: %+v", gen.key.tail)
			}
			want := "operation log cached tail row changed"
			switch kind {
			case "tail row":
				execOperationLog(t, store.operationPath, fmt.Sprintf(`INSERT OR REPLACE INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) SELECT event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,'{"position":0}' FROM operation_log_events WHERE event_sequence=%d`, gen.key.tail.seq))
			case "row moved to the tail":
				execOperationLog(t, store.operationPath, fmt.Sprintf(`INSERT OR REPLACE INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) SELECT %d,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json FROM operation_log_events WHERE mode='paper' AND event_sequence<%d ORDER BY event_sequence LIMIT 1 OFFSET 3`, gen.key.tail.seq+1, tail.seq))
				want = fmt.Sprintf("operation log has %d rows of every mode up to its tail, generation %d", gen.key.rows, gen.key.rows+1)
			case "row inserted into a gap":
				execOperationLog(t, store.operationPath, fmt.Sprintf(`INSERT INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(%d,'in-gap','paper','2026-09-22','agent-paper-20260922','runtime','entry.result','failed','E1','2026-09-22T09:32:00+08:00',0,0,'{}')`, tail.seq+2))
				want = fmt.Sprintf("operation log has %d rows of every mode up to its tail, generation %d", gen.key.rows+1, gen.key.rows)
			}
			if version := schemaVersionOf(t, store.operationPath); version != gen.key.schemaVersion {
				t.Fatalf("the change touched the schema; the test does not exercise the probe")
			}
			if kind != "tail row" {
				serveEquivalence(t, handler, "/history/bounds")
				reader.cache.revalidationOperationRows = 1
				revalidationTick(t, reader.cache, clock, handler)
			}
			assertReviewTargetsMatchUncached(t, kind, store, handler)
			if !strings.Contains(log.String(), want) {
				t.Fatalf("rebuild reason not logged: %q", log.String())
			}
		})
	}
}

// TestEvidenceWorkPanicFailsClosed: a panic in a build (published or
// private) or in revalidation does not end the process or keep the Evidence
// slot or the private token; the routes answer dashboard_unavailable, the
// journal records the panic, no build of that kind starts again for the same
// file and schema, and after a schema change the store is served again.
func TestEvidenceWorkPanicFailsClosed(t *testing.T) {
	for _, kind := range []string{"runtime", "operations", "private runtime", "revalidation"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			clock := newTestClock(store.now())
			store.now = clock.Now
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			handler := Handler(reader)
			path := store.runtimePath
			hookKind := kind
			switch kind {
			case "operations":
				path = store.operationPath
			case "private runtime":
				store.writable(t, `DROP TRIGGER runtime_events_no_delete`)
				hookKind = "runtime"
			case "revalidation":
				serveEquivalence(t, handler, "/history/bounds")
				serveEquivalence(t, handler, "/history/bounds")
			}
			var panics atomic.Int64
			reader.cache.hooks.ingest = func(kind string, _ int64) {
				if kind == hookKind {
					panics.Add(1)
					panic("injected " + kind + " panic")
				}
			}
			if kind == "revalidation" {
				clock.Advance(time.Minute)
				serveEquivalence(t, handler, "/history/bounds")
				waitRevalidation(t, reader.cache)
			}
			for _, target := range []string{"/history/bounds", "/history/performance?range=all"} {
				if code, body := serveRecorded(handler, target); code != http.StatusServiceUnavailable || strings.TrimSpace(string(body)) != `{"error":"dashboard_unavailable"}` {
					t.Fatalf("%s after a panic: %d %s", target, code, body)
				}
			}
			if panics.Load() == 0 {
				t.Fatal("the hook did not run; the test does not exercise a panic")
			}
			if len(reader.evidenceSlots) != 0 || len(reader.cache.privateRuntimeSlot) != 0 || len(reader.cache.privateOperationSlot) != 0 {
				t.Fatal("a panic kept the Evidence slot or a private token")
			}
			if !strings.Contains(log.String(), "dashboard evidence cache work panicked: injected") {
				t.Fatalf("the panic was not logged: %q", log.String())
			}
			reader.cache.hooks.ingest = nil
			if code, _ := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable {
				t.Fatalf("a build started again for the same file and schema after a panic: %d", code)
			}
			if kind == "operations" {
				execOperationLog(t, path, `CREATE TABLE panic_schema_change(x)`)
			} else {
				store.writable(t, `CREATE TABLE panic_schema_change(x)`)
			}
			assertReviewTargetsMatchUncached(t, "after a schema change", store, handler)
		})
	}
}

// TestPrivateGenerationsAreOneAtATime: without the append-only triggers a
// request holds its private generation until it is done, so another request
// waits for it (here past its deadline) instead of building a second one
// beside it, and then builds once the first is done.
func TestPrivateGenerationsAreOneAtATime(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	store.writable(t, `DROP TRIGGER runtime_events_no_delete`)
	var ingested atomic.Int64
	reader.cache.hooks.ingest = func(kind string, _ int64) {
		if kind == "runtime" {
			ingested.Add(1)
		}
	}
	entered, proceed := make(chan struct{}), make(chan struct{})
	var first atomic.Bool
	reader.cache.hooks.project = func() {
		if first.CompareAndSwap(false, true) {
			close(entered)
			<-proceed
		}
	}
	firstDone := make(chan int, 1)
	go func() {
		code, _ := serveRecorded(handler, "/history/bounds")
		firstDone <- code
	}()
	<-entered
	built := ingested.Load()
	if len(reader.cache.privateRuntimeSlot) != 1 {
		t.Fatal("the projecting request does not hold its private generation")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 100*time.Millisecond)
	defer cancel()
	response := httptest.NewRecorder()
	handler.ServeHTTP(response, httptest.NewRequest(http.MethodGet, "/history/performance?range=all", nil).WithContext(ctx))
	if response.Code != http.StatusGatewayTimeout {
		t.Fatalf("a second private request while the first holds its generation: %d %s", response.Code, response.Body.String())
	}
	if ingested.Load() != built {
		t.Fatal("a second private generation was built beside the first")
	}
	close(proceed)
	if code := <-firstDone; code != http.StatusOK {
		t.Fatalf("the first private request: %d", code)
	}
	reader.cache.hooks.ingest, reader.cache.hooks.project = nil, nil
	assertReviewTargetsMatchUncached(t, "private generations", store, handler)
	if len(reader.cache.privateRuntimeSlot) != 0 || len(reader.routeSlots) != 0 {
		t.Fatal("a private token or route slot leaked")
	}
}

// TestOperationLogTransientStatesAreNotUnavailable: a generation discarded
// during the Operation Log build is built again for the request (the full
// read would simply have read the log), and a Reader closed under the build
// fails the request; neither becomes a 200 with operation_log_unavailable.
func TestOperationLogTransientStatesAreNotUnavailable(t *testing.T) {
	t.Run("discarded", func(t *testing.T) {
		store := historyEquivalenceStore(t, "full")
		reader := openEquivalenceReader(t, store, true)
		handler := Handler(reader)
		serveEquivalence(t, handler, "/history/bounds")
		store.rawOperation(t, "transient", "paper", "2026-09-22", "paper-portfolio.poll-risk", "2026-09-22T09:40:00+08:00", 0, "{}")
		var discarded atomic.Bool
		reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
			if kind == "operations" && discarded.CompareAndSwap(false, true) {
				reader.cache.operations.discard()
			}
			return nil
		}
		code, body := serveRecorded(handler, "/history/bounds")
		wantCode, want := serveRecorded(Handler(openEquivalenceReader(t, store, false)), "/history/bounds")
		if !discarded.Load() || code != wantCode || !bytes.Equal(body, want) {
			t.Fatalf("after a discard during the build: %d %s, uncached %d %s", code, body, wantCode, want)
		}
		reader.cache.hooks.chunk = nil
	})
	t.Run("closed", func(t *testing.T) {
		store := historyEquivalenceStore(t, "full")
		reader := openEquivalenceReader(t, store, true)
		serveEquivalence(t, Handler(reader), "/history/bounds")
		store.rawOperation(t, "transient", "paper", "2026-09-22", "paper-portfolio.poll-risk", "2026-09-22T09:40:00+08:00", 0, "{}")
		entered := make(chan struct{})
		reader.cache.hooks.chunk = func(ctx context.Context, kind string) error {
			if kind == "operations" {
				close(entered)
				<-ctx.Done()
				return ctx.Err()
			}
			return nil
		}
		result := make(chan error, 1)
		go func() {
			_, err := reader.HistoryBounds(context.Background())
			result <- err
		}()
		<-entered
		if err := reader.Close(); err != nil {
			t.Fatal(err)
		}
		if err := <-result; !errors.Is(err, ErrDatabaseUnavailable) {
			t.Fatalf("a request whose Operation Log build was stopped by Close: %v", err)
		}
	})
}

// TestEvidenceCacheForgetsAStoreRemovedFromItsPath: a store seen missing from
// its path is forgotten, so a file restored there later is built from its
// first row even when it has the old file's inode (here the same file, moved
// away and back, with a row replaced at its own sequence while it was away:
// no probe can see that change).
func TestEvidenceCacheForgetsAStoreRemovedFromItsPath(t *testing.T) {
	for _, kind := range []string{"runtime", "operation log"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			clock := newTestClock(store.now())
			store.now = clock.Now
			rollbackJournal(t, store.runtimePath)
			execOperationLog(t, store.operationPath, `PRAGMA journal_mode=DELETE`)
			// A row below the Operation Log tail whose change the routes show.
			store.rawOperation(t, "restore-target", "paper", "2026-09-22", "paper-portfolio.poll-risk", "2026-09-22T09:41:00+08:00", 0, "{}")
			store.rawOperation(t, "restore-after", "paper", "2026-09-22", "paper-portfolio.poll-risk", "2026-09-22T09:42:00+08:00", 0, "{}")
			lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Second, nil)
			if err != nil {
				t.Fatal(err)
			}
			defer lazy.Close()
			handler := Handler(lazy)
			serveEquivalence(t, handler, "/history/bounds")
			waitWarm(t, lazy)
			cache := lazy.config.evidenceCache
			gen := cache.runtime.current.Load()
			path := store.runtimePath
			if kind == "operation log" {
				path = store.operationPath
			}
			away := path + ".away"
			if err = os.Rename(path, away); err != nil {
				t.Fatal(err)
			}
			serveRecorded(handler, "/history/bounds")
			if kind == "runtime" && cache.runtime.current.Load() != nil || cache.operations.current.Load() != nil {
				t.Fatal("a store seen missing from its path was not forgotten")
			}
			if kind == "runtime" {
				replaceRowInPlace(t, away, `runtime_events`, `payload_json=payload_json||' '`, gen.index[3].seq)
			} else {
				replaceRowInPlace(t, away, `operation_log_events`, `status='failed',error_code='E-RESTORED'`, operationSequenceOf(t, away, "restore-target"))
			}
			if err = os.Rename(away, path); err != nil {
				t.Fatal(err)
			}
			clock.Advance(2 * time.Second)
			assertReviewTargetsMatchUncached(t, "after the restore", store, handler)
		})
	}
}

func operationSequenceOf(t *testing.T, path, eventID string) int64 {
	t.Helper()
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var sequence int64
	if err = db.QueryRow(`SELECT event_sequence FROM operation_log_events WHERE event_id=?`, eventID).Scan(&sequence); err != nil {
		t.Fatal(err)
	}
	return sequence
}

// replaceRowInPlace rewrites the row at sequence with INSERT OR REPLACE,
// keeping every other column.
func replaceRowInPlace(t *testing.T, path, table, set string, sequence int64) {
	t.Helper()
	db, err := sql.Open("sqlite", "file:"+path+"?_pragma=busy_timeout(10000)&_pragma=journal_mode(DELETE)")
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	columns := map[string]string{
		"runtime_events":       "event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at",
		"operation_log_events": "event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json",
	}[table]
	// The replaced copy is built in a temporary table so the SET expression
	// applies to the selected row.
	for _, statement := range []string{
		fmt.Sprintf(`CREATE TEMP TABLE replaced AS SELECT %s FROM %s WHERE event_sequence=%d`, columns, table, sequence),
		fmt.Sprintf(`UPDATE replaced SET %s`, set),
		fmt.Sprintf(`INSERT OR REPLACE INTO %s(%s) SELECT %s FROM replaced`, table, columns, columns),
	} {
		if _, err = db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

// TestOperationBuildChecksTheProbedTailAndCount: an Operation Log build that
// does not end at the probed tail row, or reads another number of rows up to
// it, is not published; the request fails instead of being served a log that
// differs from what the probe saw.
func TestOperationBuildChecksTheProbedTailAndCount(t *testing.T) {
	for _, kind := range []string{"tail row", "row count"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			reader := openEquivalenceReader(t, store, true)
			handler := Handler(reader)
			reader.cache.hooks.operationProbe = func(probe *sourceProbe) {
				switch kind {
				case "tail row":
					probe.tail.key = "not-the-tail-row"
				case "row count":
					probe.rows++
				}
			}
			if code, body := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
				t.Fatalf("a build that differs from its probe: %d %s", code, body)
			}
			if reader.cache.operations.current.Load() != nil {
				t.Fatal("a build that differs from its probe was published")
			}
			reader.cache.hooks.operationProbe = nil
			assertReviewTargetsMatchUncached(t, "after the check", store, handler)
		})
	}
}

// TestColdBuildHoldsTheEvidenceSlotThroughout: a cold build keeps the
// Evidence slot from its first chunk to its last, so a /paper/session
// observation cannot take it between chunks and stretch the build.
func TestColdBuildHoldsTheEvidenceSlotThroughout(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	reader.cache.chunkRows = 5
	chunks, taken := 0, 0
	reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind != "runtime" {
			return nil
		}
		chunks++
		if chunks > 1 {
			ctx, cancel := context.WithTimeout(context.Background(), time.Millisecond)
			defer cancel()
			if release, err := reader.acquireEvidence(ctx); err == nil {
				taken++
				release()
			}
		}
		return nil
	}
	serveEquivalence(t, Handler(reader), "/history/bounds")
	if chunks < 3 {
		t.Fatalf("the build read %d chunks; the test needs several", chunks)
	}
	if taken != 0 {
		t.Fatalf("the Evidence slot was free between chunks of a cold build %d times", taken)
	}
}

// TestLazyReaderWarmsTheGenerationsOnOpen: the health check that opens the
// store starts the cold builds, so the first history request finds them
// built.
func TestLazyReaderWarmsTheGenerationsOnOpen(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer lazy.Close()
	if !lazy.DataSourceAvailable(context.Background()) {
		t.Fatal("store did not open")
	}
	waitWarm(t, lazy)
	cache := lazy.config.evidenceCache
	if cache.runtime.current.Load() == nil || cache.operations.current.Load() == nil {
		t.Fatal("opening the store did not build the generations")
	}
	assertReviewTargetsMatchUncached(t, "after the warm-up", store, Handler(lazy))
	if runtime, operations := cache.runtime.coldBuilds.Load(), cache.operations.coldBuilds.Load(); runtime != 1 || operations != 1 {
		t.Fatalf("history requests after the warm-up built again: %d %d", runtime, operations)
	}
}

// TestLedgerTimelineFallsBackToItsOwnDecode: the build decodes a ledger
// payload once for the fold and the timeline; a payload the fold's decode
// rejects (here a ledger of the wrong type) still gets its timeline item from
// the timeline's own decode, as in the full read.
func TestLedgerTimelineFallsBackToItsOwnDecode(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	appendRawRuntime(t, store, runtimeEvent{eventID: "ledger-wrong-type", eventType: portfolioLedgerEventType, cycleID: "agent-paper-20260922", payload: `{"portfolio_ledger_schema_version":1,"reason":"confirmed_open","ledger":"not-an-object"}`, createdRaw: "2026-09-22T10:30:00+08:00"})
	assertReviewTargetsMatchUncached(t, "after an undecodable ledger row", store, handler)
	if _, body := serveRecorded(handler, "/timeline?trading_date=2026-09-22"); !bytes.Contains(body, []byte("confirmed_open")) {
		t.Fatal("the fixture does not exercise the timeline fallback")
	}
}
