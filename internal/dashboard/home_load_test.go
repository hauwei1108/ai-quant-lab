package dashboard

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"runtime/metrics"
	"sort"
	"strconv"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// The home-page load measurement is opt-in: it builds Runtime and Operation
// Log SQLite files with months of synthetic Paper history and replays the
// requests the home page and the history pages send. The default suite (and
// the Docker build) skips it.
//
//	AIQL_DASHBOARD_LOAD=1                    enable
//	AIQL_DASHBOARD_LOAD_SCENARIOS=a,b        subset of takeover,go30,go90,go180 (default: all)
//	AIQL_DASHBOARD_LOAD_ROUTES=a,b           subset of day,performance,bounds,trades,strategies,operations,
//	                                         session-day,session-night (default: all)
//	AIQL_DASHBOARD_LOAD_MODES=a,b            subset of cold,serial,append,parallel,uncapped,floor
//	                                         (default: cold,serial,parallel)
//	AIQL_DASHBOARD_LOAD_UNCAPPED_LIMIT=120s  deadline for the uncapped (direct Reader) measurement
//	AIQL_DASHBOARD_LOAD_DIR=/path            keep generated fixtures between runs (default: t.TempDir)
//	AIQL_DASHBOARD_LOAD_PROCS=1              GOMAXPROCS during the measurement (default 1)
//	AIQL_DASHBOARD_LOAD_VERIFY=0             skip the fixture check (opsruntime Recover and two full
//	                                         session observations, unbounded in memory); verify once
//	                                         outside a memory-limited cgroup instead
//
// cold times the first request, which builds the Evidence generations, and
// reports the live heap a warm cache retains, its accounted bytes and the
// bytes per trading date; the accounted bytes must be within 0.8x to 1.5x of
// the retained heap. append copies the fixture, appends one minute of Paper
// writes (a verified account snapshot through RecordPortfolioLedger and the
// poll's Operation Log rows) three times and serves the routes after each.
//
// Timings are wall time on the test machine. The production container runs
// with --cpus 0.5, so roughly double them, or run the compiled test binary in
// a cgroup with cpu quota 50000/100000 and memory limit 256M.
const dashboardLoadGate = "AIQL_DASHBOARD_LOAD"

// Bump when the generator changes so a cached fixture is never reused.
const dashboardLoadFixtureVersion = "v1"

type homeLoadScenario struct {
	name string
	// agentDays: pre-Portfolio single-day agent Paper (to 2026-09-30,
	// agentpaperexecution/agent_runner.go): a cycle, four schedules,
	// heartbeats at most 5 minutes apart, agent states; no Portfolio tick.
	agentDays int
	// bashDays: Bash-host Portfolio era (2026-10-01..10-19): the per-minute
	// tick runs poll-risk, and each poll appends one verified_account_snapshot
	// ledger event; one finalize per session.
	bashDays int
	// goDays: Go Paper host era (since 2026-10-20): as Bash, plus the Go plan
	// emits finalize every minute 13:45-14:59 (snapshot + completed_trading_date)
	// and 04:55-04:59 (snapshot).
	goDays int
}

var homeLoadScenarios = []homeLoadScenario{
	{name: "takeover", agentDays: 31, bashDays: 12, goDays: 1},
	{name: "go30", agentDays: 31, bashDays: 12, goDays: 30},
	{name: "go90", agentDays: 31, bashDays: 12, goDays: 90},
	{name: "go180", agentDays: 31, bashDays: 12, goDays: 180},
}

// All synthetic dates fall in 2026 so the only checked-in TAIFEX calendar
// (rules/calendars/taifex-2026.json) covers every session the Paper session
// route resolves. Counts, not absolute dates, drive the cost.
var homeLoadToday = time.Date(2026, 12, 29, 0, 0, 0, 0, taipei)

// The home page is opened after the day session, while Go finalize ticks run.
var homeLoadNow = time.Date(2026, 12, 29, 14, 30, 0, 0, taipei)

const (
	homeLoadRelease   = "tmf-portfolio-paper-2026-10-20"
	homeLoadLedgerKey = "tmf-paper-portfolio"
)

type homeLoadFixture struct {
	runtimeDB, operationDB string
	tradingDates           []string
	stats                  homeLoadStats
}

type homeLoadStats struct {
	Events        int            `json:"events"`
	PayloadBytes  int64          `json:"payload_bytes"`
	ByType        map[string]int `json:"by_type"`
	BytesByType   map[string]int `json:"bytes_by_type"`
	OperationRows int            `json:"operation_rows"`
	Cycles        int            `json:"cycles"`
	Schedules     int            `json:"schedules"`
	TradingDates  []string       `json:"trading_dates"`
}

type homeLoadRoute struct {
	name, path string
	direct     func(context.Context, *Reader) error
}

type homeLoadResult struct {
	route   string
	status  int
	elapsed time.Duration
	alloc   uint64
	bytes   int
}

func TestDashboardHomeLoad(t *testing.T) {
	if os.Getenv(dashboardLoadGate) != "1" {
		t.Skip("set " + dashboardLoadGate + "=1 to measure the home page against synthetic Runtime history")
	}
	procs := 1
	if value, err := strconv.Atoi(os.Getenv("AIQL_DASHBOARD_LOAD_PROCS")); err == nil && value > 0 {
		procs = value
	}
	previous := runtime.GOMAXPROCS(procs)
	defer runtime.GOMAXPROCS(previous)
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	modes := homeLoadSet("AIQL_DASHBOARD_LOAD_MODES", "cold,serial,parallel")
	for _, scenario := range homeLoadScenarios {
		if !homeLoadSelected("AIQL_DASHBOARD_LOAD_SCENARIOS", scenario.name) {
			continue
		}
		t.Run(scenario.name, func(t *testing.T) {
			fixture := buildHomeLoadFixture(t, root, scenario)
			t.Logf("fixture %s: events=%d payload=%.1f MiB operation_rows=%d cycles=%d schedules=%d trading_dates=%d (%s..%s)",
				scenario.name, fixture.stats.Events, float64(fixture.stats.PayloadBytes)/(1<<20), fixture.stats.OperationRows, fixture.stats.Cycles, fixture.stats.Schedules,
				len(fixture.tradingDates), fixture.tradingDates[0], fixture.tradingDates[len(fixture.tradingDates)-1])
			types := make([]string, 0, len(fixture.stats.ByType))
			for name := range fixture.stats.ByType {
				types = append(types, name)
			}
			sort.Slice(types, func(i, j int) bool { return fixture.stats.ByType[types[i]] > fixture.stats.ByType[types[j]] })
			for _, name := range types {
				count := fixture.stats.ByType[name]
				t.Logf("  %-44s %7d events, avg payload %5d B", name, count, fixture.stats.BytesByType[name]/count)
			}
			emptyHeap := liveHeapAfterGC()
			reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: fixture.runtimeDB, OperationLogDBPath: fixture.operationDB, RepositoryRoot: root, Now: func() time.Time { return homeLoadNow }})
			if err != nil {
				t.Fatal(err)
			}
			defer reader.Close()
			if os.Getenv("AIQL_DASHBOARD_LOAD_VERIFY") != "0" {
				verifyHomeLoadFixture(t, fixture, reader)
			}
			routes := homeLoadRoutes(homeLoadToday.Format(time.DateOnly))
			handler := Handler(reader)
			if modes["cold"] || modes["parallel"] || modes["append"] {
				// The first request builds the generations (the Runtime chain and
				// the Operation Log); the routes below are then served warm.
				peak := sampleHeap()
				result := serveHomeLoadUntilReady(t, handler)
				maxHeap := peak()
				retained := liveHeapAfterGC()
				reportHomeLoadCache(t, "cold", result, reader, fixture, emptyHeap, retained, maxHeap)
			}
			if modes["serial"] {
				for _, route := range routes {
					result := serveHomeLoad(handler, route)
					t.Logf("serial   %-14s status=%d elapsed=%8s (≈%8s at 0.5 CPU) alloc=%7.1f MiB body=%7.1f KiB", route.name, result.status, result.elapsed.Round(time.Millisecond), (2 * result.elapsed).Round(time.Millisecond), float64(result.alloc)/(1<<20), float64(result.bytes)/1024)
				}
			}
			if modes["parallel"] && len(routes) > 1 {
				results := make([]homeLoadResult, len(routes))
				var wait sync.WaitGroup
				peak := sampleHeap()
				start := make(chan struct{})
				for index, route := range routes {
					wait.Add(1)
					go func() {
						defer wait.Done()
						<-start
						results[index] = serveHomeLoad(handler, route)
					}()
				}
				close(start)
				wait.Wait()
				maxHeap := peak()
				for _, result := range results {
					t.Logf("parallel %-14s status=%d elapsed=%8s (≈%8s at 0.5 CPU)", result.route, result.status, result.elapsed.Round(time.Millisecond), (2 * result.elapsed).Round(time.Millisecond))
				}
				t.Logf("parallel peak live heap ≈ %.1f MiB (production container limit 256 MiB, GOMEMLIMIT unset there; here GOMEMLIMIT=%q)", float64(maxHeap)/(1<<20), os.Getenv("GOMEMLIMIT"))
			}
			if modes["append"] {
				measureHomeLoadAppend(t, root, fixture, routes)
			}
			if modes["uncapped"] {
				limit := 120 * time.Second
				if value := os.Getenv("AIQL_DASHBOARD_LOAD_UNCAPPED_LIMIT"); value != "" {
					if parsed, parseErr := time.ParseDuration(value); parseErr == nil {
						limit = parsed
					}
				}
				for _, route := range routes {
					ctx, cancel := context.WithTimeout(context.Background(), limit)
					started := time.Now()
					err := route.direct(ctx, reader)
					elapsed := time.Since(started)
					cancel()
					status := "ok"
					if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
						status = "> " + limit.String()
					} else if err != nil {
						status = err.Error()
					}
					t.Logf("uncapped %-14s elapsed=%8s (≈%8s at 0.5 CPU) %s", route.name, elapsed.Round(time.Millisecond), (2 * elapsed).Round(time.Millisecond), status)
				}
			}
			if modes["floor"] {
				measureHomeLoadFloor(t, fixture, reader)
			}
		})
	}
}

// measureHomeLoadFloor times the single linear passes every history request
// already performs, to separate the per-request floor from the per-date
// repetition: the SQLite scan plus full-chain verification, one decode of
// every Portfolio ledger payload, and the full Operation Log read.
func measureHomeLoadFloor(t *testing.T, fixture homeLoadFixture, reader *Reader) {
	t.Helper()
	ctx := context.Background()
	started := time.Now()
	events, valid, _, err := readRuntimeEvents(ctx, reader.db)
	scanAndVerify := time.Since(started)
	if err != nil || !valid {
		t.Fatalf("floor read failed: valid=%v err=%v", valid, err)
	}
	started = time.Now()
	for index := range events {
		eventDigest(events[index], events[index].previousEventHash)
	}
	verifyOnly := time.Since(started)
	started = time.Now()
	decoded := 0
	for _, event := range events {
		if event.eventType != "paper.portfolio_ledger" {
			continue
		}
		var payload portfolioLedgerPayload
		if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.Ledger.State.Validate() == nil {
			decoded++
		}
	}
	decodeOnce := time.Since(started)
	started = time.Now()
	read := readAllOperationEvents(ctx, fixture.operationDB, ModePaper)
	operations := read.events
	operationElapsed := time.Since(started)
	if !read.available {
		t.Fatal("floor operation log unavailable")
	}
	perDecode := time.Duration(0)
	if decoded > 0 {
		perDecode = decodeOnce / time.Duration(decoded)
	}
	t.Logf("floor    scan+verify=%s (digest only %s, %.1f µs/event) ledger decode once=%s (%d events, %s each) operation log=%s (%d rows)",
		scanAndVerify.Round(time.Millisecond), verifyOnly.Round(time.Millisecond), float64(verifyOnly.Microseconds())/float64(len(events)), decodeOnce.Round(time.Millisecond), decoded, perDecode.Round(100*time.Nanosecond), operationElapsed.Round(time.Millisecond), len(operations))
}

func homeLoadRoutes(day string) []homeLoadRoute {
	all := []homeLoadRoute{
		{name: "day", path: "/history/day?trading_date=" + day, direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoricalDay(ctx, day)
			return err
		}},
		{name: "performance", path: "/history/performance?range=all", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoricalPerformance(ctx, HistoryRequest{Range: HistoryRangeAll})
			return err
		}},
		{name: "bounds", path: "/history/bounds", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoryBounds(ctx)
			return err
		}},
		{name: "trades", path: "/history/trades?range=all&limit=100", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoricalTrades(ctx, HistoryRequest{Range: HistoryRangeAll, Limit: 100})
			return err
		}},
		{name: "strategies", path: "/history/strategies?range=all", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoricalStrategies(ctx, HistoryRequest{Range: HistoryRangeAll})
			return err
		}},
		{name: "operations", path: "/history/operations?range=all&limit=500", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.HistoricalOperations(ctx, HistoryRequest{Range: HistoryRangeAll, Limit: 500})
			return err
		}},
		{name: "session-day", path: "/paper/session?trading_date=" + day + "&session=day", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.PaperSession(ctx, day, "day")
			return err
		}},
		{name: "session-night", path: "/paper/session?trading_date=" + day + "&session=night", direct: func(ctx context.Context, r *Reader) error {
			_, err := r.PaperSession(ctx, day, "night")
			return err
		}},
	}
	result := []homeLoadRoute{}
	for _, route := range all {
		if homeLoadSelected("AIQL_DASHBOARD_LOAD_ROUTES", route.name) {
			result = append(result, route)
		}
	}
	return result
}

func serveHomeLoad(handler http.Handler, route homeLoadRoute) homeLoadResult {
	var before, after runtime.MemStats
	runtime.ReadMemStats(&before)
	request := httptest.NewRequest(http.MethodGet, route.path, nil)
	response := httptest.NewRecorder()
	started := time.Now()
	handler.ServeHTTP(response, request)
	elapsed := time.Since(started)
	runtime.ReadMemStats(&after)
	return homeLoadResult{route: route.name, status: response.Code, elapsed: elapsed, alloc: after.TotalAlloc - before.TotalAlloc, bytes: response.Body.Len()}
}

// reportHomeLoadCache logs a request that built or refreshed the generations,
// the live heap the cache retains and its accounting, and checks the
// accounting against the heap.
func reportHomeLoadCache(t *testing.T, label string, result homeLoadResult, reader *Reader, fixture homeLoadFixture, emptyHeap, retained, peak uint64) {
	t.Helper()
	runtimeGen, operationGen := reader.cache.runtime.current.Load(), reader.cache.operations.current.Load()
	if runtimeGen == nil || operationGen == nil {
		t.Fatalf("%s: no generation after the first request (status %d)", label, result.status)
	}
	accounted := runtimeGen.accounted + operationGen.accounted
	heap := float64(retained) - float64(emptyHeap)
	days := len(fixture.tradingDates)
	ratio := float64(accounted) / heap
	t.Logf("%-8s bounds         status=%d elapsed=%8s alloc=%7.1f MiB peak heap %.1f MiB; live heap after GC %.1f MiB (+%.1f MiB over the empty Reader); accounted %.1f MiB (runtime %.1f, operation log %.1f) = %.0f KiB per trading date over %d dates, %.2fx the retained heap",
		label, result.status, result.elapsed.Round(time.Millisecond), float64(result.alloc)/(1<<20), float64(peak)/(1<<20), float64(retained)/(1<<20), heap/(1<<20), float64(accounted)/(1<<20), float64(runtimeGen.accounted)/(1<<20), float64(operationGen.accounted)/(1<<20), float64(accounted)/1024/float64(days), days, ratio)
	if result.status != http.StatusOK {
		t.Errorf("%s: the first request returned %d", label, result.status)
	}
	if ratio < 0.8 || ratio > 1.5 {
		t.Errorf("%s: accounted bytes are %.2fx the retained heap, outside 0.8x to 1.5x", label, ratio)
	}
}

// measureHomeLoadAppend serves the routes from a copy of the fixture while
// Paper keeps writing: each round appends one minute of writes (a verified
// account snapshot through RecordPortfolioLedger and the poll-risk tick's
// Operation Log rows) and serves every route once.
func measureHomeLoadAppend(t *testing.T, root string, fixture homeLoadFixture, routes []homeLoadRoute) {
	t.Helper()
	dir := t.TempDir()
	copied := homeLoadFixture{runtimeDB: filepath.Join(dir, "runtime.sqlite3"), operationDB: filepath.Join(dir, "operation-log.sqlite3"), tradingDates: fixture.tradingDates, stats: fixture.stats}
	for _, pair := range [][2]string{{fixture.runtimeDB, copied.runtimeDB}, {fixture.operationDB, copied.operationDB}} {
		for _, suffix := range []string{"", "-wal", "-shm"} {
			if err := copyHomeLoadFile(pair[0]+suffix, pair[1]+suffix); err != nil && !errors.Is(err, os.ErrNotExist) {
				t.Fatal(err)
			}
		}
	}
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: copied.runtimeDB, OperationLogDBPath: copied.operationDB, RepositoryRoot: root, Now: func() time.Time { return homeLoadNow }})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	handler := Handler(reader)
	if result := serveHomeLoadUntilReady(t, handler); result.status != http.StatusOK {
		t.Fatalf("append: the copy did not build: %d", result.status)
	}
	day := homeLoadToday.Format(time.DateOnly)
	cycleID := homeLoadCycleID(homeLoadToday)
	for minute := 1; minute <= 3; minute++ {
		at := homeLoadNow.Add(time.Duration(minute) * time.Minute)
		started := time.Now()
		store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: copied.runtimeDB})
		if err != nil {
			t.Fatal(err)
		}
		ledger, found, err := store.PortfolioLedger(context.Background())
		if err != nil || !found {
			t.Fatalf("append: ledger %v %v", found, err)
		}
		net := map[string]int{}
		for _, held := range ledger.State.Positions {
			net[held.Risk.ContractID] += held.Risk.Contracts
		}
		account := multidaypaper.AccountSnapshot{SnapshotID: fmt.Sprintf("append-snapshot-%d", minute), CapturedAt: at.Add(-1500 * time.Millisecond), VerifiedEquityTWD: 200_000 + int64(ledger.State.RealizedPNLTWD), EquityVerified: true, Reconciled: true, NetByContract: net, ActiveStopConditions: []string{}}
		if _, err = store.RecordPortfolioLedger(context.Background(), opsruntime.PortfolioLedgerUpdate{ReleaseID: homeLoadRelease, CycleID: cycleID, ExpectedRevision: ledger.Revision, Reason: "verified_account_snapshot", SourceSHA256: strings.Repeat("a", 64), At: at, Account: &account}); err != nil {
			t.Fatalf("append: RecordPortfolioLedger: %v", err)
		}
		if err = store.Close(); err != nil {
			t.Fatal(err)
		}
		recorder, err := operationlog.OpenSQLite(copied.operationDB)
		if err != nil {
			t.Fatal(err)
		}
		recorder.Record(operationlog.Event{Mode: "paper", TradingDate: day, CycleID: cycleID, Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "started", OccurredAt: at.Add(-2 * time.Second)})
		recorder.Record(operationlog.Event{Mode: "paper", TradingDate: day, CycleID: cycleID, Component: "broker", Stage: "broker.snapshot_read", Status: "succeeded", OccurredAt: at.Add(-time.Second), Details: map[string]any{"read_attempt": 1}})
		recorder.Record(operationlog.Event{Mode: "paper", TradingDate: day, CycleID: cycleID, Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "succeeded", OccurredAt: at.Add(time.Second), Details: map[string]any{"exit_code": 0}})
		if err = recorder.Close(context.Background()); err != nil {
			t.Fatal(err)
		}
		written := time.Since(started)
		for index, route := range routes {
			result := serveHomeLoad(handler, route)
			t.Logf("append   %-14s minute=%d status=%d elapsed=%8s alloc=%7.1f MiB body=%7.1f KiB", route.name, minute, result.status, result.elapsed.Round(time.Millisecond), float64(result.alloc)/(1<<20), float64(result.bytes)/1024)
			if index == 0 {
				t.Logf("append   (writes took %s; the first route verified them)", written.Round(time.Millisecond))
			}
		}
	}
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
		t.Errorf("append: the appends rebuilt the Runtime generation (%d cold builds)", cold)
	}
	if appended := reader.cache.runtime.appendBuild.Load(); appended < 3 {
		t.Errorf("append: %d incremental Runtime builds for 3 appends", appended)
	}
}

// serveHomeLoadUntilReady repeats /history/bounds until it is served: a
// build longer than the request deadline answers 504 and keeps running, as
// after a container start. elapsed is the time to the first 200, alloc the
// allocation of every attempt.
func serveHomeLoadUntilReady(t *testing.T, handler http.Handler) homeLoadResult {
	t.Helper()
	started := time.Now()
	var total homeLoadResult
	for attempt := 1; ; attempt++ {
		result := serveHomeLoad(handler, homeLoadRoute{name: "cold", path: "/history/bounds"})
		total.status, total.bytes, total.alloc = result.status, result.bytes, total.alloc+result.alloc
		if result.status != http.StatusGatewayTimeout || time.Since(started) > 10*time.Minute {
			total.elapsed = time.Since(started)
			t.Logf("cold     first ready after %d request(s)", attempt)
			return total
		}
	}
}

func copyHomeLoadFile(from, to string) error {
	source, err := os.Open(from)
	if err != nil {
		return err
	}
	defer source.Close()
	target, err := os.OpenFile(to, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	if _, err = io.Copy(target, source); err != nil {
		_ = target.Close()
		return err
	}
	return target.Close()
}

// liveHeapAfterGC is the heap still reachable after a full collection.
func liveHeapAfterGC() uint64 {
	runtime.GC()
	samples := []metrics.Sample{{Name: "/gc/heap/live:bytes"}}
	metrics.Read(samples)
	return samples[0].Value.Uint64()
}

// sampleHeap tracks the live heap without stopping the world; the returned
// function stops sampling and reports the peak.
func sampleHeap() func() uint64 {
	samples := []metrics.Sample{{Name: "/memory/classes/heap/objects:bytes"}}
	var peak uint64
	var mutex sync.Mutex
	done := make(chan struct{})
	stopped := make(chan struct{})
	go func() {
		defer close(stopped)
		ticker := time.NewTicker(50 * time.Millisecond)
		defer ticker.Stop()
		for {
			metrics.Read(samples)
			mutex.Lock()
			if value := samples[0].Value.Uint64(); value > peak {
				peak = value
			}
			mutex.Unlock()
			select {
			case <-done:
				return
			case <-ticker.C:
			}
		}
	}()
	return func() uint64 {
		close(done)
		<-stopped
		mutex.Lock()
		defer mutex.Unlock()
		return peak
	}
}

func homeLoadSet(env, fallback string) map[string]bool {
	value := os.Getenv(env)
	if value == "" {
		value = fallback
	}
	result := map[string]bool{}
	for _, item := range strings.Split(value, ",") {
		if item = strings.TrimSpace(item); item != "" {
			result[item] = true
		}
	}
	return result
}

func homeLoadSelected(env, name string) bool {
	if os.Getenv(env) == "" {
		return true
	}
	return homeLoadSet(env, "")[name]
}

// verifyHomeLoadFixture proves the synthetic chain and ledger are accepted by
// both read paths, so a fast 503/unknown never masquerades as a fast route.
func verifyHomeLoadFixture(t *testing.T, fixture homeLoadFixture, reader *Reader) {
	t.Helper()
	ctx := context.Background()
	store, err := opsruntime.OpenReadOnly(ctx, fixture.runtimeDB)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	recovery, err := store.Recover(ctx)
	if err != nil || !recovery.IntegrityVerified || recovery.EventCount != fixture.stats.Events {
		t.Fatalf("synthetic chain rejected by opsruntime: %+v %v", recovery, err)
	}
	ledger, found, err := store.PortfolioLedger(ctx)
	if err != nil || !found || ledger.Revision == 0 {
		t.Fatalf("synthetic ledger rejected: %+v %v", ledger, err)
	}
	day := homeLoadToday.Format(time.DateOnly)
	binding, err := store.PortfolioReviewBindingForDate(ctx, day)
	if err != nil || binding.ReleaseID != homeLoadRelease {
		t.Fatalf("synthetic review binding rejected: %+v %v", binding, err)
	}
	for _, session := range []string{"day", "night"} {
		value, err := reader.PaperSession(ctx, day, session)
		if err != nil || !value.Evidence.IntegrityVerified || !value.Evidence.LedgerObserved {
			t.Fatalf("paper session %s did not reach the full observation: %+v %v", session, value.Evidence, err)
		}
		t.Logf("session %s evidence: unknowns=%v entry_fills=%d exit_fills=%d", session, value.Evidence.Unknowns, value.Evidence.EntryFillCount, value.Evidence.ExitFillCount)
	}
}

func buildHomeLoadFixture(t *testing.T, root string, scenario homeLoadScenario) homeLoadFixture {
	t.Helper()
	dir := os.Getenv("AIQL_DASHBOARD_LOAD_DIR")
	if dir == "" {
		dir = t.TempDir()
	}
	dir = filepath.Join(dir, "home-load-"+dashboardLoadFixtureVersion+"-"+scenario.name)
	fixture := homeLoadFixture{runtimeDB: filepath.Join(dir, "runtime.sqlite3"), operationDB: filepath.Join(dir, "operation-log.sqlite3")}
	statsPath := filepath.Join(dir, "stats.json")
	if raw, err := os.ReadFile(statsPath); err == nil && json.Unmarshal(raw, &fixture.stats) == nil {
		fixture.tradingDates = fixture.stats.TradingDates
		t.Logf("reusing fixture %s", dir)
		return fixture
	}
	if err := os.RemoveAll(dir); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	started := time.Now()
	store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: fixture.runtimeDB})
	if err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	recorder, err := operationlog.OpenSQLite(fixture.operationDB)
	if err != nil {
		t.Fatal(err)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	calendar, err := tradingcalendar.Load(filepath.Join(root, "rules/calendars/taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	total := scenario.agentDays + scenario.bashDays + scenario.goDays
	dates := []time.Time{}
	for day := homeLoadToday; len(dates) < total; day = day.AddDate(0, 0, -1) {
		if day.Year() != 2026 {
			t.Fatalf("scenario %s needs more 2026 trading dates than exist", scenario.name)
		}
		open, err := calendar.IsTradingDate(day)
		if err != nil {
			t.Fatal(err)
		}
		if open {
			dates = append(dates, day)
		}
	}
	sort.Slice(dates, func(i, j int) bool { return dates[i].Before(dates[j]) })
	selector, err := os.ReadFile(filepath.Join(root, "workspace/automation/selector/paper-selector-2.0.0.json"))
	if err != nil {
		t.Fatal(err)
	}
	selectorDigest := sha256.Sum256(selector)
	w := newHomeLoadWriter(t, fixture, hex.EncodeToString(selectorDigest[:]))
	for index, day := range dates {
		era := "go"
		switch {
		case index < scenario.agentDays:
			era = "agent"
		case index < scenario.agentDays+scenario.bashDays:
			era = "bash"
		}
		fixture.tradingDates = append(fixture.tradingDates, day.Format(time.DateOnly))
		if era == "agent" {
			w.agentDay(day)
			continue
		}
		if index > 0 {
			if w.ledger.revision == 0 {
				w.ledger.initialize(homeLoadClock(dates[index-1], 14, 55, 0), w)
			}
			w.nightSession(dates[index-1], day, era, index)
		} else {
			w.ledger.initialize(homeLoadClock(day, 8, 40, 0), w)
		}
		w.portfolioDay(day, era, index)
	}
	fixture.stats = w.finish()
	fixture.stats.TradingDates = fixture.tradingDates
	// Leave WAL/SHM in place for the read-only Operation Log reader.
	if recorder, err = operationlog.OpenSQLite(fixture.operationDB); err != nil {
		t.Fatal(err)
	}
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(fixture.stats)
	if err = os.WriteFile(statsPath, raw, 0o644); err != nil {
		t.Fatal(err)
	}
	t.Logf("generated fixture %s in %s", dir, time.Since(started).Round(time.Millisecond))
	return fixture
}

type homeLoadWriter struct {
	t                              *testing.T
	runtimeDB, operationDB         *sql.DB
	runtimeTx, operationTx         *sql.Tx
	eventStmt, cycleStmt, schedStm *sql.Stmt
	operationStmt                  *sql.Stmt
	sequence                       int64
	previous                       string
	operationSequence              int
	stats                          homeLoadStats
	ledger                         homeLoadLedger
	selectorSHA                    string
	tokens                         uint64
	pending                        []homeLoadPending
}

// homeLoadPending is a non-ledger event written once the ledger timeline
// passes its timestamp, so event_sequence and created_at stay in step.
type homeLoadPending struct {
	eventType, releaseID, cycleID, scheduleID string
	payload                                   any
	at                                        time.Time
}

func newHomeLoadWriter(t *testing.T, fixture homeLoadFixture, selectorSHA string) *homeLoadWriter {
	t.Helper()
	w := &homeLoadWriter{t: t, selectorSHA: selectorSHA, stats: homeLoadStats{ByType: map[string]int{}, BytesByType: map[string]int{}}}
	var err error
	if w.runtimeDB, err = sql.Open("sqlite", fixture.runtimeDB); err != nil {
		t.Fatal(err)
	}
	if w.operationDB, err = sql.Open("sqlite", fixture.operationDB); err != nil {
		t.Fatal(err)
	}
	w.runtimeDB.SetMaxOpenConns(1)
	w.operationDB.SetMaxOpenConns(1)
	stamp := homeLoadStamp(homeLoadToday.AddDate(-1, 0, 0))
	if _, err = w.runtimeDB.Exec(`INSERT INTO releases(release_id,version,state,manifest_path,manifest_sha256,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)`, homeLoadRelease, "1.0.0", "canary", "workspace/automation/runtime-control/releases/"+homeLoadRelease+".yaml", strings.Repeat("1", 64), strings.Repeat("2", 64), stamp, stamp); err != nil {
		t.Fatal(err)
	}
	if w.runtimeTx, err = w.runtimeDB.Begin(); err != nil {
		t.Fatal(err)
	}
	if w.operationTx, err = w.operationDB.Begin(); err != nil {
		t.Fatal(err)
	}
	if w.eventStmt, err = w.runtimeTx.Prepare(`INSERT INTO runtime_events(event_sequence,event_id,event_type,release_id,cycle_id,schedule_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)`); err != nil {
		t.Fatal(err)
	}
	if w.cycleStmt, err = w.runtimeTx.Prepare(`INSERT INTO cycles(cycle_id,release_id,trading_date,state,runtime_mode,required_sessions_json,canary_eligible,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)`); err != nil {
		t.Fatal(err)
	}
	if w.schedStm, err = w.runtimeTx.Prepare(`INSERT INTO schedule_runs(schedule_run_id,release_id,cycle_id,schedule_id,attempt,scheduled_at,state,claimant,claim_token_hash,claimed_at,lease_until,last_heartbeat_at,terminal_at,late,outcome,transaction_state,governance_state,created_at,updated_at) VALUES(?,?,?,?,1,?,'terminal','aws-systemd',?,?,?,?,?,0,?,?,?,?,?)`); err != nil {
		t.Fatal(err)
	}
	if w.operationStmt, err = w.operationTx.Prepare(`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(?,?,?,?,?,?,?,?,?,?,0,?)`); err != nil {
		t.Fatal(err)
	}
	return w
}

func (w *homeLoadWriter) finish() homeLoadStats {
	w.flush(homeLoadNow.AddDate(1, 0, 0))
	for _, stmt := range []*sql.Stmt{w.eventStmt, w.cycleStmt, w.schedStm, w.operationStmt} {
		if err := stmt.Close(); err != nil {
			w.t.Fatal(err)
		}
	}
	if err := w.runtimeTx.Commit(); err != nil {
		w.t.Fatal(err)
	}
	if err := w.operationTx.Commit(); err != nil {
		w.t.Fatal(err)
	}
	if err := w.runtimeDB.Close(); err != nil {
		w.t.Fatal(err)
	}
	if err := w.operationDB.Close(); err != nil {
		w.t.Fatal(err)
	}
	return w.stats
}

func homeLoadStamp(value time.Time) string {
	return value.In(taipei).Truncate(time.Microsecond).Format("2006-01-02T15:04:05.999999Z07:00")
}

func (w *homeLoadWriter) token(prefix string) string {
	w.tokens++
	sum := sha256.Sum256([]byte(prefix + strconv.FormatUint(w.tokens, 10)))
	return hex.EncodeToString(sum[:])
}

// later defers a non-ledger event until the timeline reaches at.
func (w *homeLoadWriter) later(eventType, releaseID, cycleID, scheduleID string, payload any, at time.Time) {
	item := homeLoadPending{eventType: eventType, releaseID: releaseID, cycleID: cycleID, scheduleID: scheduleID, payload: payload, at: at}
	index := sort.Search(len(w.pending), func(i int) bool { return w.pending[i].at.After(at) })
	w.pending = append(w.pending, homeLoadPending{})
	copy(w.pending[index+1:], w.pending[index:])
	w.pending[index] = item
}

func (w *homeLoadWriter) flush(through time.Time) {
	for len(w.pending) > 0 && !w.pending[0].at.After(through) {
		item := w.pending[0]
		w.pending = w.pending[1:]
		w.write(item.eventType, item.releaseID, item.cycleID, item.scheduleID, item.payload, item.at)
	}
}

func (w *homeLoadWriter) event(eventType, releaseID, cycleID, scheduleID string, payload any, at time.Time) {
	w.flush(at)
	w.write(eventType, releaseID, cycleID, scheduleID, payload, at)
}

func (w *homeLoadWriter) write(eventType, releaseID, cycleID, scheduleID string, payload any, at time.Time) {
	w.sequence++
	event := runtimeEvent{sequence: w.sequence, eventID: "ops-event-" + w.token("event")[:32], eventType: eventType, releaseID: releaseID, cycleID: cycleID, scheduleID: scheduleID, payload: string(encodeJSONWithoutHTML(payload)), createdRaw: homeLoadStamp(at)}
	event.eventHash = eventDigest(event, w.previous)
	if _, err := w.eventStmt.Exec(event.sequence, event.eventID, event.eventType, nullableString(releaseID), nullableString(cycleID), nullableString(scheduleID), event.payload, nullableString(w.previous), event.eventHash, event.createdRaw); err != nil {
		w.t.Fatal(err)
	}
	w.previous = event.eventHash
	w.stats.Events++
	w.stats.PayloadBytes += int64(len(event.payload))
	w.stats.ByType[eventType]++
	w.stats.BytesByType[eventType] += len(event.payload)
}

func (w *homeLoadWriter) operation(day, cycleID, component, stage, status string, at time.Time, details map[string]any) {
	w.operationSequence++
	raw, _ := json.Marshal(details)
	if _, err := w.operationStmt.Exec(fmt.Sprintf("op-%d-%s", w.operationSequence, w.token("op")[:12]), "paper", day, cycleID, component, stage, status, nil, at.Format(time.RFC3339), 0, string(raw)); err != nil {
		w.t.Fatal(err)
	}
	w.stats.OperationRows++
}

func homeLoadCycleID(day time.Time) string { return "agent-paper-" + day.Format("20060102") }

func homeLoadClock(day time.Time, hour, minute, second int) time.Time {
	return time.Date(day.Year(), day.Month(), day.Day(), hour, minute, second, 0, taipei)
}

// agentDay models one Python-era single-day agent Paper session: a formal
// cycle with four schedules, ~5-minute session heartbeats, agent state
// transitions, a day result and a broker P&L report.
func (w *homeLoadWriter) agentDay(day time.Time) {
	date, cycleID := day.Format(time.DateOnly), homeLoadCycleID(day)
	opened := homeLoadClock(day, 8, 15, 2)
	w.stats.Cycles++
	if _, err := w.cycleStmt.Exec(cycleID, homeLoadRelease, date, "completed", "canary", `["premarket","intraday","session","eod"]`, 1, homeLoadStamp(opened), homeLoadStamp(homeLoadClock(day, 14, 1, 0))); err != nil {
		w.t.Fatal(err)
	}
	w.later("cycle.opened", homeLoadRelease, cycleID, "", map[string]any{"purpose": "agent_directed_daily_paper", "snapshot": map[string]any{"cycle": map[string]any{"cycle_id": cycleID, "release_id": homeLoadRelease, "trading_date": date, "state": "planned", "runtime_mode": "canary", "required_sessions_json": `["premarket","intraday","session","eod"]`, "canary_eligible": 1, "failure_reason": nil, "created_at": homeLoadStamp(opened), "updated_at": homeLoadStamp(opened)}}}, opened)
	schedules := []struct {
		id                   string
		start, end           time.Time
		heartbeatEveryMinute int
	}{
		{"agent-paper-premarket", homeLoadClock(day, 8, 15, 5), homeLoadClock(day, 8, 29, 0), 5},
		{"agent-paper-session", homeLoadClock(day, 8, 35, 0), homeLoadClock(day, 13, 46, 0), 5},
		{"agent-paper-intraday", homeLoadClock(day, 11, 0, 3), homeLoadClock(day, 11, 14, 0), 5},
		{"agent-paper-eod", homeLoadClock(day, 13, 44, 0), homeLoadClock(day, 13, 58, 0), 5},
	}
	for _, schedule := range schedules {
		w.stats.Schedules++
		snapshot := func(state string, at time.Time) map[string]any {
			return map[string]any{"schedule": map[string]any{"schedule_run_id": cycleID + ":" + schedule.id + ":1", "release_id": homeLoadRelease, "cycle_id": cycleID, "schedule_id": schedule.id, "attempt": 1, "scheduled_at": homeLoadStamp(schedule.start), "state": state, "claimant": "aws-systemd", "claim_token_hash": w.token("claim"), "claimed_at": homeLoadStamp(schedule.start), "lease_until": homeLoadStamp(at.Add(15 * time.Minute)), "last_heartbeat_at": homeLoadStamp(at), "terminal_at": nil, "late": 0, "outcome": nil, "transaction_state": nil, "governance_state": nil, "artifact_path": nil, "artifact_sha256": nil, "created_at": homeLoadStamp(schedule.start), "updated_at": homeLoadStamp(at)}}
		}
		if _, err := w.schedStm.Exec(cycleID+":"+schedule.id+":1", homeLoadRelease, cycleID, schedule.id, homeLoadStamp(schedule.start), w.token("claim"), homeLoadStamp(schedule.start), homeLoadStamp(schedule.end.Add(15*time.Minute)), homeLoadStamp(schedule.end), homeLoadStamp(schedule.end), "succeeded", "transaction_safe", "completed", homeLoadStamp(schedule.start), homeLoadStamp(schedule.end)); err != nil {
			w.t.Fatal(err)
		}
		w.later("schedule.claimed", homeLoadRelease, cycleID, schedule.id, map[string]any{"snapshot": snapshot("claimed", schedule.start)}, schedule.start)
		for at := schedule.start.Add(time.Duration(schedule.heartbeatEveryMinute) * time.Minute); at.Before(schedule.end); at = at.Add(time.Duration(schedule.heartbeatEveryMinute) * time.Minute) {
			w.later("schedule.heartbeat", homeLoadRelease, cycleID, schedule.id, map[string]any{"snapshot": snapshot("running", at)}, at)
		}
		w.later("schedule.terminal", homeLoadRelease, cycleID, schedule.id, map[string]any{"snapshot": snapshot("terminal", schedule.end)}, schedule.end)
	}
	strategy := map[string]any{"strategy_id": "tmf-day-price-shock-reversal", "strategy_version": "1.2.0"}
	w.later("paper.agent_decision", homeLoadRelease, cycleID, "", map[string]any{"agent_decision_schema_version": 1, "decision": map[string]any{"decision": "enter", "strategy_id": strategy["strategy_id"], "strategy_version": strategy["strategy_version"], "phase": "premarket", "side": "Buy", "rationale": strings.Repeat("premarket rationale ", 12)}}, homeLoadClock(day, 8, 27, 0))
	w.later("paper.agent_decision", homeLoadRelease, cycleID, "", map[string]any{"agent_decision_schema_version": 1, "decision": map[string]any{"decision": "hold", "strategy_id": strategy["strategy_id"], "strategy_version": strategy["strategy_version"], "phase": "intraday", "rationale": strings.Repeat("intraday rationale ", 12)}}, homeLoadClock(day, 11, 12, 0))
	entryAt := homeLoadClock(day, 8, 47, 30)
	states := []struct {
		state   string
		at      time.Time
		details map[string]any
	}{
		{"premarket_decision_accepted", homeLoadClock(day, 8, 28, 0), map[string]any{"action": "enter", "side": "Buy", "rationale": "accepted"}},
		{"agent_opening_observation_verified", homeLoadClock(day, 8, 46, 10), map[string]any{"contract": "TMF" + day.Format("200601"), "open_price_twd": 22950.0}},
		{"agent_risk_approved", homeLoadClock(day, 8, 47, 0), map[string]any{"planned_loss_twd": 4000, "quantity": 1}},
		{"agent_entry_submitted", homeLoadClock(day, 8, 47, 5), map[string]any{"client_order_id": cycleID + "-entry", "side": "Buy", "quantity": 1}},
		{"agent_entry_reconciled", entryAt, map[string]any{"client_order_id": cycleID + "-entry", "state": "filled", "fill_price_twd": 22951.0, "contract": "TMF" + day.Format("200601")}},
		{"agent_entry_fill_observed", entryAt.Add(5 * time.Second), map[string]any{"client_order_id": cycleID + "-entry", "state": "filled", "position": 1, "entry_price_twd": 22951.0, "mark_price_twd": 22955.0, "unrealized_pnl_twd": 40.0}},
		{"intraday_advice_observed", homeLoadClock(day, 11, 12, 30), map[string]any{"status": "observed", "action": "hold", "position_effect": "none", "rationale": strings.Repeat("advice ", 20)}},
		{"agent_exit_submitted", homeLoadClock(day, 13, 43, 0), map[string]any{"client_order_id": cycleID + "-exit", "side": "Sell", "quantity": 1}},
		{"agent_exit_reconciled", homeLoadClock(day, 13, 43, 20), map[string]any{"client_order_id": cycleID + "-exit", "state": "filled", "fill_price_twd": 22990.0, "position": 0}},
		{"agent_end_of_day_safety_completed", homeLoadClock(day, 13, 45, 0), map[string]any{"reconciled": true, "position": 0}},
		{"agent_execution_evidence_archived", homeLoadClock(day, 13, 47, 0), map[string]any{"archive_sha256": w.token("archive")}},
		{"agent_assessment", homeLoadClock(day, 13, 50, 0), map[string]any{"assessment": strings.Repeat("assessment ", 30)}},
	}
	for _, state := range states {
		details := map[string]any{"task_context_sha256": w.token("context"), "strategy_id": strategy["strategy_id"], "strategy_version": strategy["strategy_version"], "as_of": homeLoadStamp(state.at)}
		for key, value := range state.details {
			details[key] = value
		}
		w.later("paper.agent_session.state", homeLoadRelease, cycleID, "", map[string]any{"agent_paper_state_schema_version": 1, "state": state.state, "details": details}, state.at)
	}
	w.later("paper.agent_session.day_result", homeLoadRelease, cycleID, "", map[string]any{"agent_paper_day_result_schema_version": 1, "result": map[string]any{"trading_date": date, "intraday_rechecked": true, "end_of_day_flat": true, "reconciled": true, "fill_count": 2}}, homeLoadClock(day, 13, 52, 0))
	gross, fees, tax := 390.0, 80.0, 4.0
	w.later("paper.agent_session.state", homeLoadRelease, cycleID, "", map[string]any{"agent_paper_state_schema_version": 1, "state": brokerProfitLossObservedState, "details": map[string]any{
		"trading_date": date, "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred",
		"fills":      []map[string]any{{"client_order_id": cycleID + "-entry", "price": 22951.0, "quantity": 1}, {"client_order_id": cycleID + "-exit", "price": 22990.0, "quantity": 1}},
		"records":    []map[string]any{{"code": "TMF", "pnl": gross, "fee": fees, "tax": tax}},
		"round_trip": map[string]any{"gross_pnl_twd": gross, "fees_twd": fees, "tax_twd": tax, "net_pnl_twd": gross - fees - tax},
	}}, homeLoadClock(day, 14, 5, 0))
	w.flush(homeLoadClock(day, 23, 59, 59))
	for minute, stage := range []string{"agent.decision", "strategy.opening_gap_guard", "risk.evaluate", "order.intent", "entry.result", "broker.exit_submit", "broker.exit_reconcile", "paper-day.eod-safety", "broker.final_reconcile", "paper-day.session"} {
		at := homeLoadClock(day, 8, 40+minute, 0)
		w.operation(date, cycleID, "runtime", stage, "started", at, map[string]any{})
		w.operation(date, cycleID, "runtime", stage, "succeeded", at.Add(20*time.Second), map[string]any{"cycle": cycleID})
	}
}

type homeLoadLedger struct {
	revision uint64
	state    multidaypaper.Ledger
	mark     float64
	source   string
}

func (l *homeLoadLedger) initialize(at time.Time, w *homeLoadWriter) {
	l.source = w.token("program")
	l.mark = 22_900
	initial := multidaypaper.Ledger{}
	l.record(w, homeLoadCycleID(at), "initial_reconciliation", at, opsruntime.PortfolioLedgerUpdate{InitialState: &initial}, initial)
}

func (l *homeLoadLedger) record(w *homeLoadWriter, cycleID, reason string, at time.Time, update opsruntime.PortfolioLedgerUpdate, state multidaypaper.Ledger) {
	if err := state.Validate(); err != nil {
		w.t.Fatalf("synthetic ledger state invalid at %s: %v", at, err)
	}
	update.ReleaseID, update.CycleID, update.ExpectedRevision, update.Reason, update.SourceSHA256, update.At = homeLoadRelease, cycleID, l.revision, reason, l.source, at
	l.revision++
	l.state = state
	ledger := opsruntime.PortfolioLedger{Revision: l.revision, State: state}
	w.event("paper.portfolio_ledger", homeLoadRelease, cycleID, homeLoadLedgerKey, map[string]any{"portfolio_ledger_schema_version": 1, "ledger": ledger, "reason": reason, "source_sha256": l.source, "transition": update}, at)
}

func (l *homeLoadLedger) account(w *homeLoadWriter, at time.Time) multidaypaper.AccountSnapshot {
	equity := 200_000 + l.state.RealizedPNLTWD
	net := map[string]int{}
	for _, held := range l.state.Positions {
		sign := 1.0
		if held.Risk.Side == multidaypaper.Short {
			sign = -1
		}
		equity += sign * (l.mark - held.EntryPricePoints) * 10
		net[held.Risk.ContractID] += held.Risk.Contracts
	}
	return multidaypaper.AccountSnapshot{SnapshotID: "broker-snapshot-" + w.token("snapshot")[:20], CapturedAt: at.Add(-1500 * time.Millisecond), VerifiedEquityTWD: int64(math.Floor(equity)), EquityVerified: true, Reconciled: true, NetByContract: net, ActiveStopConditions: []string{}}
}

// snapshot is the event every in-session poll-risk tick appends
// (PortfolioCaller.sync -> RecordPortfolioLedger verified_account_snapshot).
func (l *homeLoadLedger) snapshot(w *homeLoadWriter, day string, at time.Time) {
	l.mark += float64((w.tokens*7919)%9) - 4
	account := l.account(w, at)
	state := l.state
	if account.VerifiedEquityTWD > state.AccountHighWaterTWD {
		state.AccountHighWaterTWD = account.VerifiedEquityTWD
	}
	cycleID := "agent-paper-" + strings.ReplaceAll(day, "-", "")
	l.record(w, cycleID, "verified_account_snapshot", at, opsruntime.PortfolioLedgerUpdate{Account: &account}, state)
	w.operation(day, cycleID, "runtime", "paper-portfolio.poll-risk", "started", at.Add(-2*time.Second), map[string]any{})
	w.operation(day, cycleID, "broker", "broker.snapshot_read", "succeeded", at.Add(-time.Second), map[string]any{"read_attempt": 1})
	w.operation(day, cycleID, "runtime", "paper-portfolio.poll-risk", "succeeded", at.Add(time.Second), map[string]any{"exit_code": 0})
}

func (l *homeLoadLedger) open(w *homeLoadWriter, day string, at time.Time, session string) {
	cycleID := "agent-paper-" + strings.ReplaceAll(day, "-", "")
	before := l.account(w, at.Add(-10*time.Second))
	entry := l.mark
	position := multidaypaper.Position{PositionID: cycleID + "-" + session + "-day", Lane: multidaypaper.DayLane, StrategyID: "tmf-day-price-shock-" + session, StrategyVersion: "1.0.0", ContractID: "TMF202612", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: at, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	fill := multidaypaper.FilledPosition{Risk: position, OwnerTaskID: "tmf-portfolio-paper", EntryCycleID: cycleID, EntryOrderID: cycleID + "-" + session + "-entry", FillEvidenceSHA: w.token("fill"), RuleSHA: w.token("rule"), EntryPricePoints: entry, StopPricePoints: entry - 384, CostsTWD: 160}
	state := l.state
	state.Positions = append(append([]multidaypaper.FilledPosition{}, l.state.Positions...), fill)
	l.state = state
	after := l.account(w, at)
	request := multidaypaper.OpenRequest{PositionID: position.PositionID, Lane: position.Lane, StrategyID: position.StrategyID, StrategyVersion: position.StrategyVersion, ContractID: position.ContractID, Side: position.Side, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: at, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	l.record(w, cycleID, "confirmed_open", at, opsruntime.PortfolioLedgerUpdate{Open: &opsruntime.PortfolioOpenConfirmation{Before: before, Request: request, After: after, Fill: fill}}, state)
}

func (l *homeLoadLedger) close(w *homeLoadWriter, day string, at time.Time) {
	if len(l.state.Positions) == 0 {
		l.snapshot(w, day, at)
		return
	}
	cycleID := "agent-paper-" + strings.ReplaceAll(day, "-", "")
	held := l.state.Positions[0]
	exit := l.mark
	state := l.state
	state.Positions = nil
	state.RealizedPNLTWD += (exit-held.EntryPricePoints)*10 - held.CostsTWD
	l.state = state
	after := l.account(w, at)
	if after.VerifiedEquityTWD > state.AccountHighWaterTWD {
		state.AccountHighWaterTWD = after.VerifiedEquityTWD
	}
	close := multidaypaper.CloseConfirmation{Lane: multidaypaper.DayLane, PositionID: held.Risk.PositionID, EntryOrderID: held.EntryOrderID, CloseOrderID: strings.TrimSuffix(held.EntryOrderID, "-entry") + "-exit", FillEvidenceSHA: w.token("close"), FilledQuantity: 1, FilledAt: at.Add(-3 * time.Second), ExitPricePoints: exit, Reason: "session_end", After: after}
	l.record(w, cycleID, "confirmed_close", at, opsruntime.PortfolioLedgerUpdate{Close: &close}, state)
}

func (l *homeLoadLedger) completeDay(w *homeLoadWriter, day time.Time, at time.Time) {
	date := day.Format(time.DateOnly)
	state := l.state
	state.LastCountedTradingDate = date
	l.record(w, homeLoadCycleID(day), "completed_trading_date", at, opsruntime.PortfolioLedgerUpdate{TradingDate: date, SessionClosedAt: homeLoadClock(day, 13, 45, 0)}, state)
}

func (w *homeLoadWriter) worker(day time.Time, phase string, scheduled, started, completed time.Time) {
	receipt := opsruntime.PaperWorkerReceipt{SchemaVersion: 1, ReleaseID: homeLoadRelease, TradingDate: day.Format(time.DateOnly), Phase: phase, ContextSHA256: w.token("context"), ProgramSHA256: w.token("program"), ImageDigest: "sha256:" + w.token("image"), InvocationID: w.token("invocation")[:32], ScheduledAt: scheduled, DeadlineAt: scheduled.Add(20 * time.Minute), StartedAt: started, Status: "running"}
	key := "paper-worker:" + homeLoadRelease + ":" + receipt.TradingDate + ":" + phase
	w.later("paper.decision_worker_started", homeLoadRelease, "", key, map[string]any{"receipt": receipt}, started)
	receipt.Status, receipt.CompletedAt = "succeeded", completed
	w.later("paper.decision_worker_finished", homeLoadRelease, "", key, map[string]any{"receipt": receipt}, completed)
}

func (w *homeLoadWriter) acceptedDecision(day time.Time, phase agentpaper.Phase, at time.Time, enter bool) {
	date, cycleID := day.Format(time.DateOnly), homeLoadCycleID(day)
	strategy := agentpaper.StrategyBinding{ID: "tmf-day-price-shock-day", Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: w.token("definition"), StateSHA256: w.token("state")}
	candidates := []agentpaper.DailyCandidate{}
	for index, id := range []string{"tmf-day-price-shock-day", "tmf-opening-gap-fade", "tmf-foreign-positioning", "tmf-regime-trend"} {
		candidates = append(candidates, agentpaper.DailyCandidate{DailyStrategy: agentpaper.DailyStrategy{Strategy: agentpaper.StrategyBinding{ID: id, Version: "1.0.0", Stage: "experimental_paper", DefinitionSHA256: w.token("definition"), StateSHA256: w.token("state")}, MarketRoots: []string{"workspace/data/market/taifex/" + date, "workspace/data/market/twse/" + date}, MaximumPlannedLossTWD: 4000, RoundTripCostsTWD: 160}, Eligible: index%2 == 0, Reason: map[bool]string{true: "", false: "observation_window_incomplete"}[index%2 == 0]})
	}
	roots := []agentpaper.MarketEvidenceRoot{}
	for index := 0; index < 8; index++ {
		roots = append(roots, agentpaper.MarketEvidenceRoot{Path: fmt.Sprintf("workspace/data/market/source-%d/%s", index, date), SHA256: w.token("root"), FileCount: 3 + index})
	}
	input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: date, Phase: phase, IssuedAt: at.Add(-5 * time.Minute), ExpiresAt: at.Add(15 * time.Minute), OperationalReleaseID: homeLoadRelease, ExactImageDigest: "sha256:" + w.token("image"), TaskContextSHA256: w.token("context"), Strategy: strategy, Candidates: candidates, Selection: agentpaper.DailySelectionSource{Mode: "selector", StrategyID: strategy.ID, StrategyVersion: strategy.Version}, SelectorSHA256: w.selectorSHA, MarketRoots: roots, MarketBundleSHA256: w.token("bundle"), Position: agentpaper.PaperPosition{Verified: true, AsOf: at.Add(-time.Minute), IdentifiersRedacted: true}, NewRiskPermitted: true, Simulation: true, LiveEffect: "none"}
	action, proposalAction := agentpaper.ActionCash, "cash"
	if enter {
		action, proposalAction = agentpaper.ActionEnter, "enter"
	}
	decision := agentpaper.Decision{SchemaVersion: 2, CycleID: cycleID, TradingDate: date, Phase: phase, IssuedAt: at.Add(-time.Minute), ExpiresAt: at.Add(20 * time.Minute), AutomationID: "aiql-paper", Action: action, Strategy: strategy, Rationale: strings.Repeat("fixed rule rationale ", 8), Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: homeLoadRelease, TaskContextSHA256: input.TaskContextSHA256, InputSnapshotSHA256: w.token("input")}}
	if enter {
		decision.Side = agentpaper.SideBuy
	}
	proposal := agentpaper.DailyProposal{SchemaVersion: 1, TradingDate: date, Phase: phase, Action: proposalAction, StrategyID: strategy.ID, StrategyVersion: strategy.Version, Rationale: strings.Repeat("proposal rationale ", 10), InputSHA256: decision.Binding.InputSnapshotSHA256}
	inputBytes, _ := json.Marshal(input)
	decisionBytes, _ := json.Marshal(decision)
	proposalBytes, _ := json.Marshal(proposal)
	key := "paper-decision-" + date + "-" + string(phase)
	w.later(dailyDecisionAcceptedEvent, homeLoadRelease, cycleID, key, map[string]any{"decision_bytes": decisionBytes, "input_bytes": inputBytes, "proposal_bytes": proposalBytes, "review_plan": agentpaper.DailyReviewPlan{SchemaVersion: 1, Source: "selector"}}, at)
	if phase == agentpaper.PhasePremarket {
		digest := sha256.Sum256(proposalBytes)
		w.later(dailyRegimeAuditEvent, homeLoadRelease, cycleID, "paper-regime-shadow-"+date, map[string]any{"proposal_sha256": hex.EncodeToString(digest[:]), "observation": opsruntime.DailyRegimeShadowObservation{SchemaVersion: 1, Status: "matched", TradingDate: date}}, at.Add(30*time.Second))
	}
}

// portfolioDay models one Portfolio day session (Bash or Go era).
func (w *homeLoadWriter) portfolioDay(day time.Time, era string, index int) {
	date := day.Format(time.DateOnly)
	end := homeLoadClock(day, 23, 59, 59)
	if date == homeLoadToday.Format(time.DateOnly) {
		end = homeLoadNow
	}
	trade := index%3 == 0
	w.worker(day, "premarket", homeLoadClock(day, 8, 15, 0), homeLoadClock(day, 8, 15, 4), homeLoadClock(day, 8, 22, 0))
	w.later("paper.daily_selection.requested", homeLoadRelease, "", "paper-selection-"+date, map[string]any{"source": agentpaper.DailySelectionSource{Mode: "selector"}, "trading_date": date}, homeLoadClock(day, 8, 16, 0))
	w.acceptedDecision(day, agentpaper.PhasePremarket, homeLoadClock(day, 8, 21, 0), trade)
	w.worker(day, "intraday", homeLoadClock(day, 11, 0, 0), homeLoadClock(day, 11, 0, 4), homeLoadClock(day, 11, 21, 0))
	w.acceptedDecision(day, agentpaper.PhaseIntraday, homeLoadClock(day, 11, 20, 30), false)
	w.ledger.snapshot(w, date, homeLoadClock(day, 8, 47, 3))
	if trade {
		w.ledger.open(w, date, homeLoadClock(day, 8, 47, 20), "day")
	}
	for at := homeLoadClock(day, 8, 48, 2); at.Before(homeLoadClock(day, 13, 43, 0)); at = at.Add(time.Minute) {
		w.ledger.snapshot(w, date, at)
	}
	w.ledger.close(w, date, homeLoadClock(day, 13, 43, 4))
	w.ledger.snapshot(w, date, homeLoadClock(day, 13, 44, 3))
	finalizeUntil := homeLoadClock(day, 13, 45, 59)
	if era == "go" {
		finalizeUntil = homeLoadClock(day, 14, 59, 59)
	}
	w.review(day, homeLoadClock(day, 13, 46, 30))
	for at := homeLoadClock(day, 13, 45, 3); at.Before(finalizeUntil) && !at.After(end); at = at.Add(time.Minute) {
		w.ledger.snapshot(w, date, at)
		w.ledger.completeDay(w, day, at.Add(time.Second))
	}
	w.flush(end)
}

func (w *homeLoadWriter) review(day time.Time, at time.Time) {
	date := day.Format(time.DateOnly)
	net := 230.0
	subjects := []opsruntime.PortfolioReviewSubject{
		{Kind: "day_session", Session: "day", ExchangeTradingDate: date, StrategyID: "tmf-day-price-shock-day", StrategyVersion: "1.0.0", Action: "enter", Result: "closed", RealizedNetPNLTWD: &net, Checks: []opsruntime.DailyResearchCheckResult{{Code: "entry_matches_signal", Question: "Did the entry follow the frozen rule?", Outcome: "passed", Observation: strings.Repeat("observation ", 8)}}},
		{Kind: "night_session", Session: "night", ExchangeTradingDate: date, StrategyID: "tmf-day-price-shock-night", StrategyVersion: "1.0.0", Action: "cash", Result: "cash", Checks: []opsruntime.DailyResearchCheckResult{{Code: "signal_flat", Question: "Was the night signal flat?", Outcome: "passed", Observation: strings.Repeat("observation ", 8)}}},
	}
	review := opsruntime.DailyResearchReview{SchemaVersion: 2, ReviewID: "daily-review-" + date + "-r1", TradingDate: date, DayTradingDate: date, NightTradingDate: date, ReleaseID: homeLoadRelease, ProgramSHA256: w.ledger.source, StrategyKeys: []string{"tmf-day-price-shock-day@1.0.0", "tmf-day-price-shock-night@1.0.0"}, Subjects: subjects, Questions: []opsruntime.DailyResearchQuestion{}, MissingEvidence: []string{}, Status: "complete", SourceFingerprint: w.token("fingerprint"), Revision: 1, ReviewedAt: at}
	w.later(dailyResearchReviewEventType, homeLoadRelease, homeLoadCycleID(day), "daily-review:"+date, map[string]any{"review": review}, at)
}

// nightSession models the night session that opens at 15:00 on previous and
// belongs to the exchange trading date day.
func (w *homeLoadWriter) nightSession(previous, day time.Time, era string, index int) {
	date := day.Format(time.DateOnly)
	next := previous.AddDate(0, 0, 1)
	w.ledger.snapshot(w, date, homeLoadClock(previous, 15, 0, 3))
	w.later("paper.portfolio_night_signal_observed", homeLoadRelease, homeLoadCycleID(day), "portfolio-night-signal:"+date, map[string]any{"observation": opsruntime.PortfolioNightSignalObservation{SchemaVersion: 1, TradingDate: date, SignalDate: previous.Format(time.DateOnly), ReleaseID: homeLoadRelease, ProgramSHA256: w.ledger.source, StrategyID: "tmf-day-price-shock-night", StrategyVersion: "1.0.0", RawSignal: "flat", SourceSHA256: w.token("signal"), ObservedAt: homeLoadClock(previous, 15, 0, 30)}}, homeLoadClock(previous, 15, 0, 40))
	trade := index%5 == 0
	if trade {
		w.ledger.open(w, date, homeLoadClock(previous, 15, 0, 50), "night")
	}
	for at := homeLoadClock(previous, 15, 1, 2); at.Before(homeLoadClock(next, 4, 50, 0)); at = at.Add(time.Minute) {
		w.ledger.snapshot(w, date, at)
	}
	w.ledger.close(w, date, homeLoadClock(next, 4, 50, 4))
	w.ledger.snapshot(w, date, homeLoadClock(next, 4, 52, 3))
	finalizeUntil := homeLoadClock(next, 4, 55, 59)
	if era == "go" {
		finalizeUntil = homeLoadClock(next, 4, 59, 59)
	}
	for at := homeLoadClock(next, 4, 55, 3); at.Before(finalizeUntil); at = at.Add(time.Minute) {
		w.ledger.snapshot(w, date, at)
	}
	w.later("paper.portfolio_night_session_observed", homeLoadRelease, homeLoadCycleID(day), "portfolio-night-session:"+date, map[string]any{"observation": opsruntime.PortfolioNightSessionObservation{SchemaVersion: 1, TradingDate: date, ReleaseID: homeLoadRelease, ProgramSHA256: w.ledger.source, LedgerRevision: w.ledger.revision, ResultSHA256: w.token("result"), CompletedAt: homeLoadClock(next, 4, 55, 30)}}, homeLoadClock(next, 4, 55, 40))
}
