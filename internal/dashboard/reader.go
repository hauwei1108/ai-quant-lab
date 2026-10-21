package dashboard

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"iter"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	_ "modernc.org/sqlite"
)

var (
	ErrInvalidConfig       = errors.New("dashboard configuration is invalid")
	ErrInvalidTradingDate  = errors.New("dashboard trading date is invalid")
	ErrDatabaseUnavailable = errors.New("dashboard database is unavailable")
)

var taipei = time.FixedZone("Asia/Taipei", 8*60*60)

type Reader struct {
	db                 *sql.DB
	runtimeDBPath      string
	operationLogDBPath string
	repositoryRoot     string
	researchDBPath     string
	configurationGone  bool
	mode               Mode
	now                func() time.Time
	// calendars are the yearly TAIFEX calendars under repositoryRoot, loaded
	// once when the Reader opens (trading_day.go).
	calendars calendarSet
	closeOnce sync.Once
	closeErr  error
	// evidenceSlots is the single Evidence slot. Generation builds,
	// revalidation and /paper/session (whose opsruntime observation reads and
	// verifies the whole chain) take it, so at most one of them reads the
	// whole store at a time.
	evidenceSlots chan struct{}
	// routeSlots bounds how many Evidence routes project at once (see
	// acquireRoute).
	routeSlots chan struct{}
	// cache is the shared generation state; buildDB is this Reader's second
	// handle for builds, revalidation and on-demand day loads (db stays the
	// probe handle for the per-request probe, the mutable tables and
	// /healthz); identity is the Runtime file both handles opened; opLog is the
	// long-lived Operation Log handle; background tracks the goroutines working
	// on these handles.
	cache      *evidenceCache
	buildDB    *sql.DB
	identity   fileIdentity
	opLog      *operationLogSource
	background backgroundWork
	stale      atomic.Bool
	// warmed is closed when the warm-up LazyReader started has ended (nil
	// without one).
	warmed chan struct{}
	// contextCache is the decoded runtime context file (runtime_context.go).
	contextCache *runtimeContextCache
	// referenceEvidence is set only by tests: it replaces the acquisition with
	// the reference that reads and keeps every row (evidence_reference_test.go).
	referenceEvidence func(ctx context.Context, tradingDate string) (evidenceSnapshot, error)
}

// evidenceAcquisitionSlots is 1: a build, a revalidation chunk and a
// /paper/session observation each read and verify Evidence on the CPU-bound
// pure-Go SQLite and JSON path, and the Paper container has 0.5 CPU and 256
// MiB. Running two at once only time-slices the same CPU while each holds its
// own working set.
const evidenceAcquisitionSlots = 1

// Open opens only existing SQLite files in SQLite's explicit read-only mode.
// It does not run migrations, create directories, set persistent PRAGMAs, or
// expose the underlying database handle.
func Open(ctx context.Context, config Config) (*Reader, error) {
	if ctx == nil || (config.Mode != ModePaper && config.Mode != ModeLive) || strings.TrimSpace(config.RuntimeDBPath) == "" {
		return nil, ErrInvalidConfig
	}
	runtimeDBPath, err := filepath.Abs(config.RuntimeDBPath)
	if err != nil {
		return nil, ErrInvalidConfig
	}
	identity, err := statIdentity(runtimeDBPath)
	if err != nil {
		return nil, fmt.Errorf("%w: runtime store", ErrDatabaseUnavailable)
	}
	db, err := openReadOnly(ctx, runtimeDBPath)
	if err != nil {
		return nil, fmt.Errorf("%w: runtime store", ErrDatabaseUnavailable)
	}
	if err = verifyDashboardSchema(ctx, db); err != nil {
		_ = db.Close()
		return nil, err
	}
	now := config.Now
	if now == nil {
		now = time.Now
	}
	slots := config.evidenceSlots
	if slots == nil {
		slots = make(chan struct{}, evidenceAcquisitionSlots)
	}
	routes := config.evidenceRoutes
	if routes == nil {
		routes = make(chan struct{}, evidenceRouteSlots)
	}
	reader := &Reader{db: db, runtimeDBPath: runtimeDBPath, operationLogDBPath: config.OperationLogDBPath, repositoryRoot: config.RepositoryRoot, researchDBPath: config.ResearchDBPath, configurationGone: config.ConfigurationUnavailable, mode: config.Mode, now: now, calendars: loadCalendarSet(config.RepositoryRoot), evidenceSlots: slots, routeSlots: routes}
	// Both handles must have opened the file that was stat'ed: a file renamed
	// over the path in between is caught here, and every request repeats the
	// check (Reader.replaced).
	if reader.buildDB, err = openReadOnly(ctx, runtimeDBPath); err != nil {
		_ = db.Close()
		return nil, fmt.Errorf("%w: runtime store", ErrDatabaseUnavailable)
	}
	if after, statErr := statIdentity(runtimeDBPath); statErr != nil || !after.same(identity) {
		_ = reader.buildDB.Close()
		_ = db.Close()
		return nil, fmt.Errorf("%w: runtime store replaced while opening", ErrDatabaseUnavailable)
	}
	reader.identity = identity
	reader.cache = config.evidenceCache
	if reader.cache == nil {
		reader.cache = newEvidenceCache(slots, nil)
	}
	reader.contextCache = config.contextCache
	if reader.contextCache == nil {
		reader.contextCache = &runtimeContextCache{}
	}
	reader.background.start()
	if strings.TrimSpace(config.OperationLogDBPath) != "" {
		reader.opLog = &operationLogSource{path: config.OperationLogDBPath, forget: reader.cache.forgetOperationLog}
	}
	return reader, nil
}

// acquireEvidence waits for the Evidence slot, or for the request to end. The
// returned release must be called once the caller no longer needs the slot;
// calling it again is a no-op.
func (r *Reader) acquireEvidence(ctx context.Context) (func(), error) {
	return acquireSlotOf(ctx, r.evidenceSlots)
}

// acquireRoute waits for one of the Evidence route slots, or for the request
// to end, like acquireEvidence.
func (r *Reader) acquireRoute(ctx context.Context) (func(), error) {
	return acquireSlotOf(ctx, r.routeSlots)
}

// acquireSlotOf takes a slot of slots. A free slot is taken without consulting
// ctx, so an uncontended request ends exactly as before the slot existed (an
// already-expired or canceled request still fails in the SQLite acquisition
// as dashboard_unavailable). Only a request that has to queue can end here,
// with ctx.Err().
func acquireSlotOf(ctx context.Context, slots chan struct{}) (func(), error) {
	if ctx == nil {
		return nil, ErrInvalidConfig
	}
	if slots == nil {
		return func() {}, nil
	}
	var once sync.Once
	release := func() { once.Do(func() { <-slots }) }
	select {
	case slots <- struct{}{}:
	default:
		select {
		case slots <- struct{}{}:
			// The slot can free at the same instant the deadline passes; a queued
			// request that ended meanwhile reports its own end, not a store error.
			if err := ctx.Err(); err != nil {
				release()
				return nil, err
			}
		case <-ctx.Done():
			return nil, ctx.Err()
		}
	}
	return release, nil
}

// Close stops this Reader's background Evidence work, waits for it, and then
// closes its handles. A generation it published stays in the shared cache.
func (r *Reader) Close() error {
	if r == nil || r.db == nil {
		return nil
	}
	r.closeOnce.Do(func() {
		r.background.stop()
		if r.opLog != nil {
			r.opLog.close()
		}
		if r.buildDB != nil {
			_ = r.buildDB.Close()
		}
		r.closeErr = r.db.Close()
	})
	return r.closeErr
}

func (r *Reader) Today(ctx context.Context, tradingDate string) (TodayResponse, error) {
	data, release, err := r.load(ctx, tradingDate)
	if err != nil {
		return TodayResponse{}, err
	}
	defer release()
	pnl := data.pnl()
	position := data.positionView()
	status, source := data.todayStatus()
	unknown := append([]string{}, positionUnknownFields(data.position)...)
	if status == nil {
		unknown = append(unknown, "today.status")
	}
	result := TodayResponse{
		ResponseMeta: data.meta(unknown),
		Status:       status,
		StatusSource: source,
		CycleID:      data.latestCycleID(),
		Selection:    data.selection,
		Decision:     data.decision,
		Position:     position,
		System:       data.systemStatus(pnl),
		Execution:    data.executionSummary(),
		Advice:       data.agent.advice,
	}
	return result, nil
}

func (r *Reader) Position(ctx context.Context, tradingDate string) (PositionResponse, error) {
	data, release, err := r.load(ctx, tradingDate)
	if err != nil {
		return PositionResponse{}, err
	}
	defer release()
	return PositionResponse{
		ResponseMeta: data.meta(positionUnknownFields(data.position)),
		Position:     data.positionView(),
	}, nil
}

func (r *Reader) Trades(ctx context.Context, tradingDate string, limit int) (TradesResponse, error) {
	data, release, err := r.load(ctx, tradingDate)
	if err != nil {
		return TradesResponse{}, err
	}
	defer release()
	if limit <= 0 {
		limit = 20
	}
	if limit > 100 {
		return TradesResponse{}, fmt.Errorf("%w: trade limit", ErrInvalidConfig)
	}
	allTrades := data.trades()
	totalTrades := len(allTrades)
	trades := allTrades
	if len(trades) > limit {
		trades = trades[:limit]
	}
	unknown := []string{}
	for _, trade := range trades {
		if trade.PriceTWD == nil {
			unknown = appendUnique(unknown, "trades.price_twd")
		}
		if trade.RealizedPNLTWD == nil {
			unknown = appendUnique(unknown, "trades.realized_pnl_twd")
		}
	}
	return TradesResponse{
		ResponseMeta: data.meta(unknown),
		Trades:       trades,
		TotalTrades:  totalTrades,
	}, nil
}

func (r *Reader) PNL(ctx context.Context, tradingDate string) (PNLResponse, error) {
	data, release, err := r.load(ctx, tradingDate)
	if err != nil {
		return PNLResponse{}, err
	}
	defer release()
	pnl := data.pnl()
	unknown := pnlUnknownFields(pnl)
	return PNLResponse{
		ResponseMeta:             data.meta(unknown),
		TodayRealizedPNLTWD:      pnl.todayRealized,
		CumulativeRealizedPNLTWD: pnl.cumulativeRealized,
		TodayFeesTWD:             pnl.todayFees,
		CumulativeFeesTWD:        pnl.cumulativeFees,
		TodayNetPNLTWD:           pnl.todayNet,
		CumulativePNLTWD:         pnl.cumulative,
		CurrentUnrealizedPNLTWD:  pnl.currentUnrealized,
		AsOf:                     pnl.asOf,
		EvidenceStatus:           pnl.evidenceStatus,
		EvidenceMessage:          pnl.evidenceMessage,
		Source:                   pnl.source,
	}, nil
}

func (r *Reader) Timeline(ctx context.Context, tradingDate string) (TimelineResponse, error) {
	data, release, err := r.loadDetail(ctx, tradingDate)
	if err != nil {
		return TimelineResponse{}, err
	}
	defer release()
	events := data.timeline()
	seen := map[TimelineStage]bool{}
	for _, event := range events {
		seen[event.Stage] = true
	}
	missing := make([]TimelineStage, 0, len(ExpectedTimelineStages))
	for _, stage := range ExpectedTimelineStages {
		if !seen[stage] {
			missing = append(missing, stage)
		}
	}
	unknown := []string{}
	if !data.operationAvailable {
		unknown = append(unknown, "timeline.operation_log")
	}
	return TimelineResponse{
		ResponseMeta:   data.meta(unknown),
		ExpectedStages: append([]TimelineStage(nil), ExpectedTimelineStages...),
		MissingStages:  missing,
		Events:         events,
	}, nil
}

func (r *Reader) SystemStatus(ctx context.Context, tradingDate string) (SystemStatusResponse, error) {
	data, release, err := r.load(ctx, tradingDate)
	if err != nil {
		return SystemStatusResponse{}, err
	}
	defer release()
	pnl := data.pnl()
	unknown := append([]string{}, systemUnknownFields(data)...)
	return SystemStatusResponse{
		ResponseMeta:     data.meta(unknown),
		SystemStatusView: data.systemStatus(pnl),
	}, nil
}

type dashboardData struct {
	mode               Mode
	tradingDate        string
	runtimeChainValid  bool
	warnings           []string
	cycles             []cycleRow
	schedules          []scheduleRow
	openAlerts         int
	audits             auditData
	operationAvailable bool
	// The date's Evidence aggregates (dayInputs) and every trading date's
	// latest broker profit-loss report.
	runtimeDay   runtimeDayAggregate
	operationDay operationDayAggregate
	failures     operationFailureFold
	reports      map[string]brokerProfitLossObservation
	// detail holds the rows the timeline and session views read. A summary
	// projection has none and never reaches those views.
	detail    *dayDetail
	decision  *DecisionSummary
	selection *SelectionSummary
	position  positionEvidence
	agent     agentData
	// ledger is the acquisition's trusted Portfolio ledger fold; integrity
	// its trust state. now, currentDay and calendars place the date against
	// the cycle trading day; calendarUnavailable marks a date defaulted to the
	// civil date because the calendar could not resolve the cycle day.
	ledger              *ledgerFold
	integrity           IntegrityView
	now                 time.Time
	currentDay          string
	calendars           *calendarSet
	calendarUnavailable bool
}

// evidenceSnapshot is one request's fixed-mode, read-only Evidence
// acquisition: integrity status, warnings, audits, cycles, schedules, and the
// Evidence source. Daily and historical projections share this
// implementation so the same persisted Evidence cannot acquire divergent
// meaning through separate loading paths.
type evidenceSnapshot struct {
	ctx                context.Context
	cache              *projectionCache
	mode               Mode
	repositoryRoot     string
	source             evidenceSource
	runtimeChainValid  bool
	warnings           []string
	cycles             []cycleRow
	schedules          []scheduleRow
	openAlerts         int
	audits             auditData
	operationAvailable bool
	// fold is the source's trusted Portfolio ledger fold and integrity its
	// trust state; now is the request's clock, currentDay the cycle trading
	// day at now (the civil date when calendarUnavailable), calendars the
	// Reader's calendar set and runtimeDBPath the Runtime store, next to
	// which the Trial context lives.
	fold                *ledgerFold
	integrity           IntegrityView
	now                 time.Time
	currentDay          string
	calendarUnavailable bool
	calendars           *calendarSet
	runtimeDBPath       string
}

// load holds an Evidence route slot until the caller calls release, so the
// daily views are composed before another projection starts.
func (r *Reader) load(ctx context.Context, tradingDate string) (dashboardData, func(), error) {
	return r.loadDay(ctx, tradingDate, false)
}

// loadDetail is load for a view that needs the date's every row (the
// timeline).
func (r *Reader) loadDetail(ctx context.Context, tradingDate string) (dashboardData, func(), error) {
	return r.loadDay(ctx, tradingDate, true)
}

func (r *Reader) loadDay(ctx context.Context, tradingDate string, detailed bool) (dashboardData, func(), error) {
	if ctx == nil {
		return dashboardData{}, nil, ErrInvalidConfig
	}
	date, calendarUnavailable, err := r.resolveTradingDay(tradingDate)
	if err != nil {
		return dashboardData{}, nil, err
	}
	snapshot, release, err := r.evidence(ctx, date)
	if err != nil {
		return dashboardData{}, nil, err
	}
	// Release on every path that does not hand the slot to the caller,
	// including a panic while projecting (net/http recovers it, and a held
	// slot would make every later request wait for its deadline).
	handedOff := false
	defer func() {
		if !handedOff {
			release()
		}
	}()
	var data dashboardData
	if detailed {
		if data, err = snapshot.detailForDate(date); err != nil {
			return dashboardData{}, nil, err
		}
	} else {
		data = snapshot.forDate(date)
	}
	if err = ctx.Err(); err != nil {
		return dashboardData{}, nil, err
	}
	data.calendarUnavailable = calendarUnavailable
	handedOff = true
	return data, release, nil
}

// evidence acquires the Evidence for one request and an Evidence route slot;
// the caller projects while holding the slot and then calls release. An empty
// trading date acquires retained historical Evidence; a concrete trading date
// reads that date's Operation Log rows instead of the historical log.
//
// The request first obtains a verified generation without holding a slot (it
// may wait for the single builder, which takes the Evidence slot itself), and
// only then takes a route slot to project. A goroutine therefore never waits
// for the builder while holding a slot. A private generation (a store without
// the append-only triggers) stays reserved for the request until release.
func (r *Reader) evidence(ctx context.Context, tradingDate string) (evidenceSnapshot, func(), error) {
	if ctx == nil {
		return evidenceSnapshot{}, nil, ErrInvalidConfig
	}
	if r.referenceEvidence != nil {
		release, err := r.acquireRoute(ctx)
		if err != nil {
			return evidenceSnapshot{}, nil, err
		}
		snapshot, err := r.referenceEvidence(ctx, tradingDate)
		if err != nil {
			release()
			return evidenceSnapshot{}, nil, err
		}
		return snapshot, release, nil
	}
	gen, mutable, runtimeDone, err := r.cache.acquireRuntime(ctx, r, tradingDate, acquireForRequest)
	if err != nil {
		return evidenceSnapshot{}, nil, err
	}
	// held are the releases of what this request took, in order; release runs
	// them in reverse on every return and panic until the snapshot is handed
	// off, so a private generation's slot is never kept by a request that
	// failed or panicked before it projected.
	held := []func(){runtimeDone}
	var once sync.Once
	release := func() {
		once.Do(func() {
			for i := len(held) - 1; i >= 0; i-- {
				held[i]()
			}
		})
	}
	handedOff := false
	defer func() {
		if !handedOff {
			release()
		}
	}()
	var source evidenceSource
	var operationAvailable bool
	var operationWarnings []string
	if tradingDate == "" {
		operations, warnings, operationsDone, err := r.cache.historyOperations(ctx, r, acquireForRequest)
		if err != nil {
			return evidenceSnapshot{}, nil, err
		}
		held = append(held, operationsDone)
		source = generationSource{reader: r, runtime: gen, operations: operations}
		operationAvailable, operationWarnings = operations != nil, warnings
	} else {
		read := r.dayOperations(ctx, tradingDate)
		source = newDailySource(r, gen, tradingDate, read.events, read.sessionRows[tradingDate], read.stray)
		operationAvailable, operationWarnings = read.available, read.warnings
	}
	releaseRoute, err := r.acquireRoute(ctx)
	if err != nil {
		return evidenceSnapshot{}, nil, err
	}
	held = append(held, releaseRoute)
	if r.cache.hooks.project != nil {
		r.cache.hooks.project()
	}
	snapshot, err := r.assembleSnapshot(ctx, source, gen.chain.valid, gen.warnings(), mutable, operationAvailable, operationWarnings)
	if err != nil {
		return evidenceSnapshot{}, nil, err
	}
	r.cache.maybeRevalidate(r)
	handedOff = true
	return snapshot, release, nil
}

// mutableEvidence holds the Runtime tables that are updated in place, so they
// are read fresh by every acquisition.
type mutableEvidence struct {
	cycles           []cycleRow
	cycleWarnings    []string
	schedules        []scheduleRow
	scheduleWarnings []string
	openAlerts       int
	alertWarnings    []string
}

func readMutableEvidence(ctx context.Context, db queryer, tradingDate string) (mutableEvidence, error) {
	var result mutableEvidence
	var err error
	if tradingDate == "" {
		result.cycles, result.cycleWarnings, err = readAllCycles(ctx, db)
		if err == nil {
			result.schedules, result.scheduleWarnings, err = readAllSchedules(ctx, db)
		}
	} else {
		result.cycles, result.cycleWarnings, err = readCycles(ctx, db, tradingDate)
		if err == nil {
			result.schedules, result.scheduleWarnings, err = readSchedules(ctx, db, tradingDate)
		}
	}
	if err != nil {
		return mutableEvidence{}, err
	}
	result.openAlerts, result.alertWarnings, err = readOpenAlerts(ctx, db)
	if err != nil {
		return mutableEvidence{}, err
	}
	return result, nil
}

// assembleSnapshot is the one place an acquisition becomes an
// evidenceSnapshot, so every source assigns the same Evidence the same
// meaning.
func (r *Reader) assembleSnapshot(ctx context.Context, source evidenceSource, chainValid bool, runtimeWarnings []string, mutable mutableEvidence, operationAvailable bool, operationWarnings []string) (evidenceSnapshot, error) {
	configured := strings.TrimSpace(r.operationLogDBPath) != ""
	warnings := append([]string(nil), runtimeWarnings...)
	warnings = append(warnings, mutable.cycleWarnings...)
	warnings = append(warnings, mutable.scheduleWarnings...)
	warnings = append(warnings, mutable.alertWarnings...)
	warnings = append(warnings, operationWarnings...)
	if source.runtimeRows() == 0 {
		warnings = appendUnique(warnings, "no_runtime_evidence")
	}
	if !configured {
		warnings = appendUnique(warnings, "operation_log_not_configured")
	}
	audits, auditWarnings := extractAudits(ctx, source.records())
	if err := ctx.Err(); err != nil {
		return evidenceSnapshot{}, err
	}
	warnings = append(warnings, auditWarnings...)
	now := r.now()
	currentDay, calendarUnavailable := r.cycleDayAt(now)
	fold := source.ledger()
	return evidenceSnapshot{
		ctx:                 ctx,
		cache:               &projectionCache{days: map[string]dashboardData{}},
		mode:                r.mode,
		repositoryRoot:      r.repositoryRoot,
		source:              source,
		runtimeChainValid:   chainValid,
		warnings:            uniqueStrings(warnings),
		cycles:              mutable.cycles,
		schedules:           mutable.schedules,
		openAlerts:          mutable.openAlerts,
		audits:              audits,
		operationAvailable:  operationAvailable,
		fold:                fold,
		integrity:           integrityView(chainValid, fold, source.tailSequence()),
		now:                 now,
		currentDay:          currentDay,
		calendarUnavailable: calendarUnavailable,
		calendars:           &r.calendars,
		runtimeDBPath:       r.runtimeDBPath,
	}, nil
}

// integrityView is the trust state of an acquisition.
func integrityView(chainValid bool, fold *ledgerFold, tail int64) IntegrityView {
	view := IntegrityView{Chain: "verified", Ledger: "verified"}
	if !chainValid {
		view.Chain = "untrusted"
	}
	if tail > 0 {
		view.EvidenceTailSequence = &tail
	}
	switch {
	case fold != nil && fold.cut != nil:
		seq, reason := fold.cut.seq, fold.cut.reason
		view.Ledger, view.UntrustedFromSequence, view.Reason = "untrusted", &seq, &reason
	case fold == nil || fold.trustedRows == 0:
		view.Ledger = "unavailable"
	}
	return view
}

// cycleDayAt is the cycle trading day at now, or now's civil date with
// calendarUnavailable when the calendar cannot resolve it.
func (r *Reader) cycleDayAt(now time.Time) (string, bool) {
	if now.IsZero() {
		return "", true
	}
	if day, err := r.calendars.currentCycleDay(now); err == nil {
		return day, false
	}
	return now.In(taipei).Format(time.DateOnly), true
}

func (r *Reader) resolveTradingDate(value string) (string, error) {
	date, _, err := r.resolveTradingDay(value)
	return date, err
}

// resolveTradingDay validates a requested trading date; an empty one is the
// current cycle trading day, or the civil date with calendarUnavailable set
// when the calendar cannot resolve it.
func (r *Reader) resolveTradingDay(value string) (string, bool, error) {
	calendarUnavailable := false
	if strings.TrimSpace(value) == "" {
		now := r.now()
		if now.IsZero() {
			return "", false, ErrInvalidTradingDate
		}
		value, calendarUnavailable = r.cycleDayAt(now)
	}
	parsed, err := time.Parse(time.DateOnly, value)
	if err != nil || parsed.Format(time.DateOnly) != value {
		return "", false, ErrInvalidTradingDate
	}
	return value, calendarUnavailable, nil
}

func (d dashboardData) meta(unknown []string) ResponseMeta {
	if d.calendarUnavailable {
		unknown = append(unknown, "trading_date.calendar_unavailable")
	}
	if d.agent.portfolioUntrusted {
		unknown = append(unknown, "portfolio.ledger_integrity")
	}
	return ResponseMeta{SchemaVersion: SchemaVersion, Mode: d.mode, TradingDate: d.tradingDate, UnknownFields: uniqueStrings(unknown), EvidenceAsOf: d.evidenceAsOf(), Integrity: d.integrity}
}

func (d dashboardData) latestCycleID() string {
	latestAt := time.Time{}
	latest := ""
	consider := func(at time.Time, cycleID string) {
		if at.After(latestAt) || at.Equal(latestAt) && cycleID > latest {
			latestAt, latest = at, cycleID
		}
	}
	for _, cycle := range d.cycles {
		consider(cycle.updatedAt, cycle.cycleID)
	}
	// The date's Runtime and Operation Log rows enter through their greatest
	// (time, cycle id): the result is the greatest pair over all candidates,
	// which folding each source first does not change.
	if d.runtimeDay.bestCycle != "" {
		consider(d.runtimeDay.bestAt, d.runtimeDay.bestCycle)
	}
	if d.operationDay.bestCycle != "" {
		consider(d.operationDay.bestAt, d.operationDay.bestCycle)
	}
	return latest
}

func (d dashboardData) todayStatus() (*TodayStatus, string) {
	if d.completed() {
		value := StatusCompleted
		return &value, "runtime_evidence"
	}
	if d.executionFailure() != nil {
		value := StatusFailed
		return &value, "operation_log"
	}
	if d.position.known {
		if d.position.contracts != 0 {
			value := StatusHolding
			return &value, d.position.source
		}
		value := StatusIncomplete
		if d.agent.hasObservedFill {
			value = StatusFlat
		} else if d.agent.explicitCash || d.decision != nil && d.decision.Action == "cash" {
			value = StatusCash
		}
		return &value, d.position.source
	}
	if d.decision != nil {
		switch strings.ToLower(d.decision.Action) {
		case "cash", "flat", "flatten":
			value := StatusCash
			return &value, d.decision.Source
		case "hold", "holding":
			value := StatusHolding
			return &value, d.decision.Source
		case "enter", "long", "short":
			if strings.EqualFold(d.decision.Side, "Buy") || strings.EqualFold(d.decision.Side, "long") {
				value := StatusLong
				return &value, d.decision.Source
			}
			if strings.EqualFold(d.decision.Side, "Sell") || strings.EqualFold(d.decision.Side, "short") {
				value := StatusShort
				return &value, d.decision.Source
			}
		}
	}
	if d.agent.explicitCash {
		value := StatusCash
		return &value, "runtime_evidence"
	}
	return nil, "unknown"
}

func (d dashboardData) completed() bool {
	if !d.runtimeChainValid || d.executionFailure() != nil {
		return false
	}
	seen := map[string]bool{}
	for index := len(d.schedules) - 1; index >= 0; index-- {
		schedule := d.schedules[index]
		key := schedule.cycleID + ":" + schedule.scheduleID
		if seen[key] {
			continue
		}
		seen[key] = true
		if schedule.outcome == "failed_closed" || schedule.transactionState == "unsafe_or_unknown" || schedule.governanceState == "failed_closed" {
			return false
		}
	}
	if d.agent.completed {
		return true
	}
	for _, cycle := range d.audits.cycles {
		if cycle.latestDate == d.tradingDate && cycle.completed {
			return true
		}
	}
	return false
}

func (d dashboardData) choosePosition() positionEvidence {
	latestByCycle := map[string]positionEvidence{}
	for _, cycle := range d.audits.cycles {
		if cycle.latestDate <= d.tradingDate {
			candidate := cycle.positionEvidence()
			key := positionKey(candidate)
			latestByCycle[key] = newerPosition(latestByCycle[key], candidate)
		}
	}
	for _, candidate := range d.agent.positions {
		if candidate.portfolio {
			candidate = d.withPortfolioMark(candidate)
		}
		key := positionKey(candidate)
		latestByCycle[key] = newerPosition(latestByCycle[key], candidate)
	}
	candidates := make([]positionEvidence, 0, len(latestByCycle))
	for _, candidate := range latestByCycle {
		candidates = append(candidates, candidate)
	}
	active := 0
	for _, candidate := range candidates {
		if candidate.known && candidate.contracts != 0 {
			active++
		}
	}
	if active > 1 {
		return positionEvidence{source: "unknown", conflict: true}
	}
	var selected positionEvidence
	for _, candidate := range candidates {
		if !candidate.known || candidate.at.IsZero() {
			continue
		}
		if selected.at == nil || candidate.at.After(*selected.at) || candidate.at.Equal(*selected.at) && candidate.source == "runtime_evidence" {
			selected = candidate
		}
	}
	if selected.known {
		return selected
	}
	return positionEvidence{source: "unknown", conflict: active > 1}
}

// portfolioMark is the account mark of the Portfolio book folded through the
// requested date, at the end of that cycle day (markForDate); found is false
// without a Portfolio book.
func (d dashboardData) portfolioMark() (markState, bool) {
	portfolio := d.agent.portfolioPNL
	if portfolio == nil {
		return "", false
	}
	return markForDate(d.tradingDate, d.currentDay, d.now, d.calendars, portfolio.lots, portfolio.pending, portfolio.account), true
}

// withPortfolioMark withholds the Portfolio position's unrealized P&L when
// the book's mark does not prove it, as pnl() does: the value is unknown and
// the position is not verified.
func (d dashboardData) withPortfolioMark(position positionEvidence) positionEvidence {
	if mark, found := d.portfolioMark(); !found || markValueKnown(mark) {
		return position
	}
	position.unrealized = nil
	position.verified = false
	position.markUnknown = true
	return position
}

func positionKey(value positionEvidence) string {
	if value.cycleID != "" {
		return value.cycleID
	}
	return "unknown:" + value.source
}

func newerPosition(previous, candidate positionEvidence) positionEvidence {
	if !previous.known || previous.at == nil || candidate.at == nil || candidate.at.After(*previous.at) || candidate.at.Equal(*previous.at) && candidate.source == "runtime_evidence" {
		return candidate
	}
	return previous
}

func (d dashboardData) positionView() PositionView {
	p := d.position
	return PositionView{
		Product:          p.product,
		Contract:         p.contract,
		Direction:        p.direction,
		Contracts:        p.contractsPtr(),
		EntryPriceTWD:    p.entryPrice,
		CurrentPriceTWD:  p.currentPrice,
		UnrealizedPNLTWD: p.unrealized,
		StopPriceTWD:     p.stopPrice,
		AsOf:             p.asOf,
		Verified:         p.verified,
		Source:           p.source,
	}
}

func (d dashboardData) trades() []TradeView {
	trades := make([]TradeView, 0)
	auditKeys := map[string]bool{}
	for _, cycle := range d.audits.cycles {
		for _, event := range cycle.events {
			if event.TradingDate() != d.tradingDate {
				continue
			}
			if event.Kind() != paperbroker.TMFAuditFilled && event.Kind() != paperbroker.TMFAuditStopFilled && event.Kind() != paperbroker.TMFAuditForceFlat {
				continue
			}
			if event.Kind() != paperbroker.TMFAuditFilled {
				// A force-flat receipt with no exposure is a lifecycle record, not a trade.
				if event.PositionAfter() == 0 && !auditHadPositionBefore(cycle.events, event.Sequence()) {
					continue
				}
			}
			effect := "entry"
			if event.Kind() != paperbroker.TMFAuditFilled {
				effect = "exit"
			}
			product := "TMF"
			side := string(event.Side())
			direction := sideDirection(side)
			quantity := event.Quantity()
			price := event.FillPriceTWD()
			realized := event.RealizedPNLDeltaTWD()
			fee := event.FeeDeltaTWD()
			trade := TradeView{
				ID:             event.CycleID() + ":" + strconv.FormatUint(event.Sequence(), 10),
				Product:        &product,
				Effect:         effect,
				Side:           &side,
				Direction:      &direction,
				Quantity:       &quantity,
				PriceTWD:       &price,
				RealizedPNLTWD: &realized,
				FeeTWD:         &fee,
				Status:         "filled",
				At:             event.EventAt(),
				CycleID:        event.CycleID(),
				Source:         "runtime_evidence",
			}
			trades = append(trades, trade)
			auditKeys[event.CycleID()+"\x00"+effect] = true
		}
	}
	for _, trade := range d.agent.trades {
		if !auditKeys[trade.CycleID+"\x00"+trade.Effect] {
			trades = append(trades, trade)
		}
	}
	sort.SliceStable(trades, func(i, j int) bool {
		if trades[i].At.Equal(trades[j].At) {
			return trades[i].ID > trades[j].ID
		}
		return trades[i].At.After(trades[j].At)
	})
	return trades
}

func (d dashboardData) pnl() pnlData {
	result := pnlData{evidenceStatus: "unavailable", evidenceMessage: "尚未取得可核對的損益 Evidence", source: "unknown"}
	type dailyPNL struct {
		realized float64
		fees     float64
		at       *time.Time
		source   string
	}
	known := map[string]dailyPNL{}
	for _, cycle := range d.audits.cycles {
		for _, event := range cycle.events {
			if event.TradingDate() > d.tradingDate {
				continue
			}
			value := known[event.TradingDate()]
			value.realized += event.RealizedPNLDeltaTWD()
			value.fees += event.FeeDeltaTWD()
			value.at = timePtr(event.EventAt())
			value.source = "runtime_audit"
			known[event.TradingDate()] = value
		}
	}
	reports := d.reports
	currentReport, hasCurrentReport := reports[d.tradingDate]
	reportResolvedCurrent := false
	for date, report := range reports {
		if date > d.tradingDate {
			continue
		}
		if report.knownZero() {
			known[date] = dailyPNL{at: timePtr(report.at), source: "broker_profit_loss_report"}
			reportResolvedCurrent = reportResolvedCurrent || date == d.tradingDate
			continue
		}
		if realized, fees, ok := report.completeRoundTrip(); ok {
			known[date] = dailyPNL{realized: realized, fees: fees, at: timePtr(report.at), source: "broker_profit_loss_report"}
			reportResolvedCurrent = reportResolvedCurrent || date == d.tradingDate
		}
	}
	if d.agent.hasObservedFill && d.observedFillUnmatched() && !reportResolvedCurrent {
		// The current Agent Paper path records order/position evidence but not
		// fill price, fees, or realized P&L. Do not combine partial sources into
		// a number that looks authoritative.
		delete(known, d.tradingDate)
	}
	if _, found := known[d.tradingDate]; !found && explicitCompleteCash(d) {
		known[d.tradingDate] = dailyPNL{source: "completed_cash"}
	}
	if today, found := known[d.tradingDate]; found {
		result.todayRealized = float64Ptr(today.realized)
		result.todayFees = float64Ptr(today.fees)
		result.evidenceStatus = "observed"
		result.source = today.source
		result.asOf = today.at
	}
	if result.todayRealized == nil && d.position.dailyRealized != nil {
		result.todayRealized = d.position.dailyRealized
		result.evidenceStatus = "partial"
		result.evidenceMessage = "已取得券商 Snapshot 的當日已實現損益，但費用或完整成交仍未齊"
		result.source = d.position.source
	}
	var cumulativeRealized, cumulativeFees float64
	for date, value := range known {
		if date <= d.tradingDate {
			cumulativeRealized += value.realized
			cumulativeFees += value.fees
		}
	}
	if len(known) > 0 && (!d.observedFillUnmatched() || reportResolvedCurrent) {
		result.cumulativeRealized = float64Ptr(cumulativeRealized)
		result.cumulativeFees = float64Ptr(cumulativeFees)
	}
	if hasCurrentReport {
		switch {
		case currentReport.knownZero():
			result.evidenceStatus = "observed"
			result.evidenceMessage = "券商模擬帳本已確認本日沒有成交，已實現損益為 NT$0"
			result.source = "broker_profit_loss_report"
			result.asOf = timePtr(currentReport.at)
		case reportResolvedCurrent:
			result.evidenceStatus = "observed"
			result.evidenceMessage = "已由券商模擬成交與費稅報告核對本日損益"
			result.source = "broker_profit_loss_report"
			result.asOf = timePtr(currentReport.at)
		case currentReport.partialRealized() != nil:
			result.todayRealized = currentReport.partialRealized()
			result.evidenceStatus = "partial"
			result.evidenceMessage = "已取得成交損益，但費用或成交配對尚未完整"
			result.source = "broker_profit_loss_report"
			result.asOf = timePtr(currentReport.at)
		default:
			result.evidenceStatus = "partial"
			result.evidenceMessage = "券商損益報告存在，但沒有足夠證據計算策略損益"
			result.source = "broker_profit_loss_report"
			result.asOf = timePtr(currentReport.at)
		}
	} else if result.todayRealized != nil && result.todayFees != nil {
		result.evidenceMessage = "已由保存的 Runtime Evidence 核對本日損益"
	}
	if d.position.known {
		if d.position.contracts == 0 {
			result.currentUnrealized = float64Ptr(0)
		} else if d.position.unrealized != nil {
			result.currentUnrealized = d.position.unrealized
		}
	}
	if result.todayRealized != nil && result.todayFees != nil && result.currentUnrealized != nil {
		result.todayNet = float64Ptr(*result.todayRealized - *result.todayFees + *result.currentUnrealized)
	}
	if result.cumulativeRealized != nil && result.cumulativeFees != nil && result.currentUnrealized != nil {
		result.cumulative = float64Ptr(*result.cumulativeRealized - *result.cumulativeFees + *result.currentUnrealized)
	}
	if d.position.asOf != nil && (result.asOf == nil || d.position.asOf.After(*result.asOf)) {
		result.asOf = d.position.asOf
	}
	if result.asOf == nil {
		for _, cycle := range d.audits.cycles {
			if cycle.asOf != nil && (result.asOf == nil || cycle.asOf.After(*result.asOf)) {
				result.asOf = cycle.asOf
			}
		}
	}
	if d.agent.portfolioUntrusted {
		// On or after the ledger trust cutoff no Portfolio value is proven, and
		// no other source stands in for it.
		return pnlData{evidenceStatus: "unavailable", evidenceMessage: "Portfolio 帳本完整性未通過驗證，無法確認本交易日損益", source: "portfolio_ledger", unknown: []string{"portfolio.ledger_integrity"}}
	}
	if d.agent.portfolioPNL != nil && (d.agent.portfolioPNL.currentDayObserved || !hasCurrentReport && result.todayRealized == nil && result.todayFees == nil) {
		portfolio := d.agent.portfolioPNL
		result.todayRealized, result.todayFees, result.todayNet = nil, nil, nil
		if portfolio.currentDayObserved {
			// Today's realized P&L is the trips whose exit (close intent) day is
			// the date.
			realized, fees := d.portfolioExitsOn(d.tradingDate)
			result.todayRealized = float64Ptr(realized)
			result.todayFees = float64Ptr(fees)
		}
		result.cumulativeRealized = float64Ptr(portfolio.cumulativeRealized)
		result.cumulativeFees = float64Ptr(portfolio.cumulativeFees)
		result.currentUnrealized = portfolio.unrealized
		result.cumulative = portfolio.cumulativeNet
		if portfolio.currentDayObserved && portfolio.cumulativeNet != nil {
			baseline := portfolio.baseline
			if baseline == nil && d.ledger != nil && d.ledger.rev1 != nil && d.ledger.rev1.cycleDay == d.tradingDate {
				value := d.ledger.rev1.realized
				baseline = &value
			}
			if baseline != nil {
				result.todayNet = float64Ptr(*portfolio.cumulativeNet - *baseline)
			} else {
				result.unknown = append(result.unknown, "pnl.today_net_baseline")
			}
		}
		if mark, _ := d.portfolioMark(); !markValueKnown(mark) {
			result.currentUnrealized, result.todayNet, result.cumulative = nil, nil, nil
			if portfolio.pending {
				result.unknown = append(result.unknown, "pnl.pending_order")
			} else {
				result.unknown = append(result.unknown, "pnl.unrealized_mark")
			}
		}
		result.asOf = portfolio.asOf
		result.source = "portfolio_ledger"
		switch {
		case !portfolio.currentDayObserved:
			result.evidenceStatus = "unavailable"
			result.evidenceMessage = "此交易日尚無已保存的 Portfolio 帳本事件"
		case !portfolio.currentDayCompleted || result.todayNet == nil:
			result.evidenceStatus = "partial"
			result.evidenceMessage = "Portfolio 帳本已有本日紀錄，但交易日終態或核對後淨損益尚未齊全"
		default:
			result.evidenceStatus = "observed"
			result.evidenceMessage = "已由 append-only Portfolio 帳本核對本交易日損益"
		}
	}
	return result
}

// portfolioExitsOn sums the trusted round trips whose exit day is date.
func (d dashboardData) portfolioExitsOn(date string) (float64, float64) {
	realized, fees := 0.0, 0.0
	if d.ledger == nil {
		return realized, fees
	}
	for index := range d.ledger.trips {
		if trip := &d.ledger.trips[index]; trip.exitDay == date {
			realized += trip.realized
			fees += trip.fee
		}
	}
	return realized, fees
}

func (d dashboardData) observedFillUnmatched() bool {
	if !d.agent.hasObservedFill {
		return false
	}
	if len(d.agent.trades) == 0 {
		return true
	}
	for _, trade := range d.agent.trades {
		matched := false
		for _, cycle := range d.audits.cycles {
			if cycle.cycleID != trade.CycleID {
				continue
			}
			for _, event := range cycle.events {
				if trade.Effect == "entry" && event.Kind() == paperbroker.TMFAuditFilled || trade.Effect == "exit" && (event.Kind() == paperbroker.TMFAuditStopFilled || event.Kind() == paperbroker.TMFAuditForceFlat) {
					matched = true
					break
				}
			}
		}
		if !matched {
			return true
		}
	}
	return false
}

func (d dashboardData) systemStatus(pnl pnlData) SystemStatusView {
	reasons := append([]string{}, d.warnings...)
	if !d.runtimeChainValid {
		reasons = appendUnique(reasons, "runtime_event_chain_invalid")
	}
	if d.openAlerts > 0 {
		reasons = appendUnique(reasons, "open_alerts")
	}
	if d.position.conflict {
		reasons = appendUnique(reasons, "multiple_active_positions")
	}
	if !d.position.known {
		reasons = appendUnique(reasons, "position_observation_unavailable")
	}
	if pnl.todayRealized == nil || pnl.cumulative == nil {
		reasons = appendUnique(reasons, "pnl_observation_unavailable")
	}
	for _, schedule := range d.schedules {
		if schedule.outcome == "failed_closed" || schedule.transactionState == "unsafe_or_unknown" || schedule.governanceState == "failed_closed" {
			reasons = appendUnique(reasons, "runtime_failed_closed")
		}
	}
	reasons = uniqueStrings(reasons)
	status := SystemNormal
	if len(reasons) > 0 {
		status = SystemWarning
	}
	return SystemStatusView{Status: status, Reasons: reasons}
}

func systemUnknownFields(d dashboardData) []string {
	unknown := []string{}
	if !d.position.known {
		unknown = append(unknown, "position")
	}
	if !d.operationAvailable {
		unknown = append(unknown, "timeline.operation_log")
	}
	return unknown
}

func positionUnknownFields(p positionEvidence) []string {
	if !p.known {
		return []string{"position"}
	}
	unknown := []string{}
	if p.markUnknown {
		unknown = append(unknown, "position.unrealized_mark")
	}
	if p.product == nil {
		unknown = append(unknown, "position.product")
	}
	if p.contract == nil {
		unknown = append(unknown, "position.contract")
	}
	if p.contracts != 0 {
		if p.direction == nil {
			unknown = append(unknown, "position.direction")
		}
		if p.entryPrice == nil {
			unknown = append(unknown, "position.entry_price_twd")
		}
		if p.currentPrice == nil {
			unknown = append(unknown, "position.current_price_twd")
		}
		if p.unrealized == nil {
			unknown = append(unknown, "position.unrealized_pnl_twd")
		}
		if p.stopPrice == nil {
			unknown = append(unknown, "position.stop_price_twd")
		}
	}
	return unknown
}

type pnlData struct {
	todayRealized, cumulativeRealized *float64
	todayFees, cumulativeFees         *float64
	todayNet, cumulative              *float64
	currentUnrealized                 *float64
	asOf                              *time.Time
	evidenceStatus                    string
	evidenceMessage                   string
	source                            string
	// unknown names why a value is null beyond its own field.
	unknown []string
}

func pnlUnknownFields(p pnlData) []string {
	unknown := append([]string{}, p.unknown...)
	if p.todayRealized == nil {
		unknown = append(unknown, "pnl.today_realized_pnl_twd")
	}
	if p.cumulativeRealized == nil {
		unknown = append(unknown, "pnl.cumulative_realized_pnl_twd")
	}
	if p.todayFees == nil {
		unknown = append(unknown, "pnl.today_fees_twd")
	}
	if p.cumulativeFees == nil {
		unknown = append(unknown, "pnl.cumulative_fees_twd")
	}
	if p.todayNet == nil {
		unknown = append(unknown, "pnl.today_net_pnl_twd")
	}
	if p.cumulative == nil {
		unknown = append(unknown, "pnl.cumulative_pnl_twd")
	}
	if p.currentUnrealized == nil {
		unknown = append(unknown, "pnl.current_unrealized_pnl_twd")
	}
	return unknown
}

type runtimeEvent struct {
	projection        *eventProjection
	sequence          int64
	eventID           string
	eventType         string
	releaseID         string
	cycleID           string
	scheduleID        string
	payload           string
	previousEventHash string
	eventHash         string
	createdAt         time.Time
	createdRaw        string
}

type cycleRow struct {
	cycleID, releaseID, state, runtimeMode, tradingDate string
	updatedAt                                           time.Time
}

type scheduleRow struct {
	cycleID, scheduleID, state, outcome, transactionState, governanceState string
}

type operationEvent struct {
	sequence                                     int64
	eventID, cycleID, tradingDate, stage, status string
	errorCode                                    string
	at                                           time.Time
	replay                                       bool
	details                                      map[string]any
}

// readOnlyDSNQuery is the query of every Dashboard SQLite handle: SQLite's
// read-only open mode, query_only as a second refusal of writes, a bounded
// busy wait instead of an immediate SQLITE_BUSY, temporary tables in memory
// (the container root filesystem is read-only), and a 512 KiB page cache per
// connection.
const readOnlyDSNQuery = "mode=ro&_pragma=query_only(1)&_pragma=busy_timeout(2000)&_pragma=temp_store(2)&_pragma=cache_size(-512)"

func readOnlyDSN(path string) string {
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(path), RawQuery: readOnlyDSNQuery, OmitHost: true}
	return u.String()
}

func openReadOnly(ctx context.Context, path string) (*sql.DB, error) {
	if strings.TrimSpace(path) == "" {
		return nil, ErrInvalidConfig
	}
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, ErrDatabaseUnavailable
	}
	db, err := sql.Open("sqlite", readOnlyDSN(path))
	if err != nil {
		return nil, err
	}
	db.SetMaxOpenConns(1)
	db.SetMaxIdleConns(1)
	if err = db.PingContext(ctx); err != nil {
		_ = db.Close()
		return nil, err
	}
	return db, nil
}

func verifyDashboardSchema(ctx context.Context, db *sql.DB) error {
	rows, err := db.QueryContext(ctx, `SELECT name FROM sqlite_master WHERE type='table' AND name IN ('runtime_events','cycles','schedule_runs','alerts')`)
	if err != nil {
		return fmt.Errorf("%w: schema", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	seen := map[string]bool{}
	for rows.Next() {
		var name string
		if err = rows.Scan(&name); err != nil {
			return fmt.Errorf("%w: schema", ErrDatabaseUnavailable)
		}
		seen[name] = true
	}
	if err = rows.Err(); err != nil {
		return fmt.Errorf("%w: schema", ErrDatabaseUnavailable)
	}
	for _, name := range []string{"runtime_events", "cycles", "schedule_runs", "alerts"} {
		if !seen[name] {
			return fmt.Errorf("%w: schema", ErrDatabaseUnavailable)
		}
	}
	return nil
}

// queryer is the read surface shared by a pooled handle and a read
// transaction, so the probe can run today's reads inside one snapshot.
type queryer interface {
	QueryContext(ctx context.Context, query string, args ...any) (*sql.Rows, error)
	QueryRowContext(ctx context.Context, query string, args ...any) *sql.Row
}

// runtimeEventColumns and scanRuntimeEvent are the one definition of a Runtime
// event row, shared by the full read and the cache's range reads.
const runtimeEventColumns = `event_sequence,event_id,event_type,COALESCE(release_id,''),COALESCE(cycle_id,''),COALESCE(schedule_id,''),payload_json,COALESCE(previous_event_hash,''),event_hash,created_at`

// scanRuntimeEvent reads one row; timestampValid is false when created_at is
// not RFC 3339 (createdAt then stays zero).
func scanRuntimeEvent(rows *sql.Rows) (event runtimeEvent, timestampValid bool, err error) {
	if err = rows.Scan(&event.sequence, &event.eventID, &event.eventType, &event.releaseID, &event.cycleID, &event.scheduleID, &event.payload, &event.previousEventHash, &event.eventHash, &event.createdRaw); err != nil {
		return runtimeEvent{}, false, err
	}
	var parseErr error
	event.createdAt, parseErr = time.Parse(time.RFC3339Nano, event.createdRaw)
	return event, parseErr == nil, nil
}

func readCycles(ctx context.Context, db queryer, date string) ([]cycleRow, []string, error) {
	return readCyclesQuery(ctx, db, date, true)
}

func readAllCycles(ctx context.Context, db queryer) ([]cycleRow, []string, error) {
	return readCyclesQuery(ctx, db, "", false)
}

func readCyclesQuery(ctx context.Context, db queryer, date string, filterDate bool) ([]cycleRow, []string, error) {
	query := `SELECT cycle_id,release_id,state,runtime_mode,trading_date,updated_at FROM cycles`
	args := []any{}
	if filterDate {
		query += ` WHERE trading_date=?`
		args = append(args, date)
	}
	query += ` ORDER BY updated_at,cycle_id`
	rows, err := db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: cycles", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	result := []cycleRow{}
	warnings := []string{}
	for rows.Next() {
		var cycle cycleRow
		var updated string
		if err = rows.Scan(&cycle.cycleID, &cycle.releaseID, &cycle.state, &cycle.runtimeMode, &cycle.tradingDate, &updated); err != nil {
			return nil, warnings, fmt.Errorf("%w: cycles", ErrDatabaseUnavailable)
		}
		cycle.updatedAt, err = time.Parse(time.RFC3339Nano, updated)
		if err != nil {
			warnings = appendUnique(warnings, "cycle_timestamp_invalid")
		}
		result = append(result, cycle)
	}
	return result, warnings, rows.Err()
}

func readSchedules(ctx context.Context, db queryer, date string) ([]scheduleRow, []string, error) {
	return readSchedulesQuery(ctx, db, date, true)
}

func readAllSchedules(ctx context.Context, db queryer) ([]scheduleRow, []string, error) {
	return readSchedulesQuery(ctx, db, "", false)
}

func readSchedulesQuery(ctx context.Context, db queryer, date string, filterDate bool) ([]scheduleRow, []string, error) {
	query := `SELECT sr.cycle_id,sr.schedule_id,sr.state,COALESCE(sr.outcome,''),COALESCE(sr.transaction_state,''),COALESCE(sr.governance_state,'') FROM schedule_runs sr JOIN cycles c ON c.cycle_id=sr.cycle_id`
	args := []any{}
	if filterDate {
		query += ` WHERE c.trading_date=?`
		args = append(args, date)
	}
	query += ` ORDER BY sr.updated_at,sr.schedule_id,sr.attempt`
	rows, err := db.QueryContext(ctx, query, args...)
	if err != nil {
		return nil, nil, fmt.Errorf("%w: schedules", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	result := []scheduleRow{}
	for rows.Next() {
		var schedule scheduleRow
		if err = rows.Scan(&schedule.cycleID, &schedule.scheduleID, &schedule.state, &schedule.outcome, &schedule.transactionState, &schedule.governanceState); err != nil {
			return nil, nil, fmt.Errorf("%w: schedules", ErrDatabaseUnavailable)
		}
		result = append(result, schedule)
	}
	return result, nil, rows.Err()
}

func readOpenAlerts(ctx context.Context, db queryer) (int, []string, error) {
	var count int
	if err := db.QueryRowContext(ctx, `SELECT COUNT(1) FROM alerts WHERE status='open'`).Scan(&count); err != nil {
		return 0, nil, fmt.Errorf("%w: alerts", ErrDatabaseUnavailable)
	}
	if count > 0 {
		return count, []string{"open_alerts"}, nil
	}
	return 0, nil, nil
}

// operationEventColumns and operationRow are the one definition of an
// Operation Log row, shared by the full read and the cache's range reads.
const operationEventColumns = `event_sequence,event_id,cycle_id,trading_date,stage,status,COALESCE(error_code,''),occurred_at,duration_ms,replay,details_json`

type operationRow struct {
	sequence                                                          int64
	eventID, cycleID, tradingDate, stage, status, errorCode, occurred string
	duration                                                          int64
	replay                                                            int
	details                                                           string
}

func scanOperationRow(rows *sql.Rows) (operationRow, error) {
	var row operationRow
	err := rows.Scan(&row.sequence, &row.eventID, &row.cycleID, &row.tradingDate, &row.stage, &row.status, &row.errorCode, &row.occurred, &row.duration, &row.replay, &row.details)
	return row, err
}

// paperDaySession reports a paper-day.session row by its raw stage column,
// whether or not classify accepts the row.
func (row operationRow) paperDaySession() bool { return row.stage == paperDaySessionStage }

// classify applies the Operation Log acceptance rules. A rejected row (keep
// false) and an accepted row with an invalid trading date carry a warning.
func (row operationRow) classify() (event operationEvent, warning string, keep bool) {
	event = operationEvent{sequence: row.sequence, eventID: row.eventID, cycleID: row.cycleID, tradingDate: row.tradingDate, stage: row.stage, status: row.status, errorCode: row.errorCode}
	var err error
	event.at, err = time.Parse(time.RFC3339Nano, row.occurred)
	if err != nil {
		return operationEvent{}, "operation_log_timestamp_invalid", false
	}
	if err = json.Unmarshal([]byte(row.details), &event.details); err != nil {
		return operationEvent{}, "operation_log_details_invalid", false
	}
	event.replay = row.replay == 1
	if event.replay {
		return operationEvent{}, "operation_log_mode_mismatch", false
	}
	if _, dateErr := parseHistoryDate(event.tradingDate); dateErr != nil {
		return event, "operation_log_trading_date_invalid", true
	}
	return event, "", true
}

// operationRead is one read of Operation Log rows: the accepted rows, and
// sessionRows, the paper-day.session rows of each trading_date value counted
// by their raw stage column, accepted or not. A session row that fails
// classify still shows that a Paper day session ran (non_portfolio_sources.go).
// stray are the session rows whose trading_date is not a canonical date; a
// daily read finds them among every trading_date value of the mode.
type operationRead struct {
	events      []operationEvent
	sessionRows map[string]int
	stray       []straySession
	available   bool
	warnings    []string
}

// straySession is a paper-day.session Operation Log row whose raw
// trading_date is not a canonical date, so no read or group by trading_date
// counts it for its day. A date with surrounding space is that date; any
// other value counts for the cycle day of the row's occurred_at, and a row
// that cannot be placed on the calendar could be any day's.
type straySession struct {
	date       string
	occurredAt time.Time
}

func newStraySession(row operationRow) straySession {
	var stray straySession
	if parsed, err := parseHistoryDate(row.tradingDate); err == nil {
		stray.date = parsed.Format(time.DateOnly)
	} else if at, err := time.Parse(time.RFC3339Nano, row.occurred); err == nil {
		stray.occurredAt = at
	}
	return stray
}

// straySessionRows counts the stray sessions of a cycle day; known is false
// when one of them cannot be placed, since it may be that day's.
func straySessionRows(stray []straySession, date string, calendars *calendarSet) (int, bool) {
	rows, known := 0, true
	for _, session := range stray {
		if session.date != "" {
			if session.date == date {
				rows++
			}
			continue
		}
		if session.occurredAt.IsZero() || calendars == nil {
			known = false
			continue
		}
		switch day, err := calendars.currentCycleDay(session.occurredAt); {
		case err != nil:
			known = false
		case day == date:
			rows++
		}
	}
	return rows, known
}

// operationTradingDatesQuery lists the distinct trading_date values of a
// mode, one idx_operation_log_day seek per value, so a daily read finds the
// values that are not a canonical date without reading every row.
const operationTradingDatesQuery = `WITH RECURSIVE dates(value) AS (
	SELECT MIN(trading_date) FROM operation_log_events WHERE mode=?1
	UNION ALL
	SELECT (SELECT MIN(trading_date) FROM operation_log_events WHERE mode=?1 AND trading_date>dates.value) FROM dates WHERE dates.value IS NOT NULL
) SELECT value FROM dates WHERE value IS NOT NULL`

// readStraySessions reads the session rows of every trading_date value of the
// mode that is not a canonical date.
func readStraySessions(ctx context.Context, db queryer, mode Mode) ([]straySession, error) {
	rows, err := db.QueryContext(ctx, operationTradingDatesQuery, string(mode))
	if err != nil {
		return nil, err
	}
	malformed := []string{}
	for rows.Next() {
		var value string
		if err = rows.Scan(&value); err != nil {
			_ = rows.Close()
			return nil, err
		}
		if !validDate(value) {
			malformed = append(malformed, value)
		}
	}
	if err = errors.Join(rows.Err(), rows.Close()); err != nil {
		return nil, err
	}
	stray := []straySession{}
	for _, value := range malformed {
		rows, err := db.QueryContext(ctx, `SELECT trading_date,occurred_at FROM operation_log_events WHERE mode=? AND trading_date=? AND stage=? ORDER BY event_sequence`, string(mode), value, paperDaySessionStage)
		if err != nil {
			return nil, err
		}
		for rows.Next() {
			var row operationRow
			if err = rows.Scan(&row.tradingDate, &row.occurred); err != nil {
				_ = rows.Close()
				return nil, err
			}
			stray = append(stray, newStraySession(row))
		}
		if err = errors.Join(rows.Err(), rows.Close()); err != nil {
			return nil, err
		}
	}
	return stray, nil
}

func readOperationEventsFrom(ctx context.Context, db queryer, mode Mode, date string) operationRead {
	query := `SELECT ` + operationEventColumns + ` FROM operation_log_events WHERE mode=?`
	args := []any{string(mode)}
	if date != "" {
		query += ` AND trading_date=?`
		args = append(args, date)
	}
	query += ` ORDER BY event_sequence`
	rows, err := db.QueryContext(ctx, query, args...)
	if err != nil {
		return operationRead{warnings: []string{"operation_log_unavailable"}}
	}
	defer rows.Close()
	result := []operationEvent{}
	sessionRows := map[string]int{}
	stray := []straySession{}
	warnings := []string{}
	for rows.Next() {
		row, err := scanOperationRow(rows)
		if err != nil {
			return operationRead{warnings: []string{"operation_log_unavailable"}}
		}
		if row.paperDaySession() {
			sessionRows[row.tradingDate]++
			if !validDate(row.tradingDate) {
				stray = append(stray, newStraySession(row))
			}
		}
		event, warning, keep := row.classify()
		if warning != "" {
			warnings = appendUnique(warnings, warning)
		}
		if keep {
			result = append(result, event)
		}
	}
	if err = rows.Err(); err != nil {
		return operationRead{warnings: []string{"operation_log_unavailable"}}
	}
	if date != "" {
		// The date's rows were selected by trading_date: a session row whose
		// trading_date is not a canonical date is among the other values.
		if stray, err = readStraySessions(ctx, db, mode); err != nil {
			return operationRead{warnings: []string{"operation_log_unavailable"}}
		}
	}
	return operationRead{events: result, sessionRows: sessionRows, stray: stray, available: true, warnings: warnings}
}

type tmfAuditPayload struct {
	SchemaVersion int                        `json:"tmf_audit_schema_version"`
	Identity      string                     `json:"identity"`
	Record        paperbroker.TMFAuditRecord `json:"record"`
}

type persistedPaperCyclePayload struct {
	SchemaVersion   int                          `json:"paper_cycle_schema_version"`
	Runtime         persistedRuntime             `json:"runtime"`
	BrokerEvents    []paperbroker.TMFAuditRecord `json:"broker_events"`
	FinalReconciled bool                         `json:"final_reconciled"`
}

type persistedRuntime struct {
	Outcome string `json:"outcome"`
	Cycle   struct {
		CycleID string `json:"cycle_id"`
		State   string `json:"state"`
	} `json:"cycle"`
}

type auditData struct {
	cycles       []*auditCycle
	hasAny       bool
	invalid      bool
	completedIDs map[string]bool
}

type auditRecordEntry struct {
	eventID  string
	sequence int64
	event    paperbroker.TMFAuditEvent
}

type auditCycle struct {
	cycleID, latestDate, source string
	events                      []paperbroker.TMFAuditEvent
	completed                   bool
	position                    int
	direction                   *string
	entryPrice, currentPrice    *float64
	unrealized                  *float64
	asOf                        *time.Time
	at, entryAt                 time.Time
	realized, fees              float64
}

func extractAudits(ctx context.Context, events []runtimeEvent) (auditData, []string) {
	result := auditData{completedIDs: map[string]bool{}}
	tmfGrouped := map[string][]auditRecordEntry{}
	fallbackGrouped := map[string][]auditRecordEntry{}
	warnings := []string{}
	for _, event := range events {
		if ctx.Err() != nil {
			break
		}
		switch event.eventType {
		case "tmf.audit":
			result.hasAny = true
			var payload tmfAuditPayload
			if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 {
				result.invalid = true
				continue
			}
			audit, err := paperbroker.ParseTMFAuditRecord(payload.Record)
			if err != nil || event.cycleID == "" || audit.CycleID() != event.cycleID {
				result.invalid = true
				continue
			}
			if payload.Identity != "" && payload.Identity != audit.CycleID()+"|"+audit.CurrentSHA256() {
				result.invalid = true
				continue
			}
			tmfGrouped[event.cycleID] = append(tmfGrouped[event.cycleID], auditRecordEntry{eventID: event.eventID, sequence: event.sequence, event: audit})
		case "paper.cycle":
			var payload persistedPaperCyclePayload
			if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 {
				result.invalid = true
				continue
			}
			cycleID := event.cycleID
			if cycleID == "" {
				cycleID = payload.Runtime.Cycle.CycleID
			}
			if cycleID != "" && (payload.FinalReconciled || payload.Runtime.Cycle.State == "completed") {
				result.completedIDs[cycleID] = true
			}
			if cycleID == "" || len(payload.BrokerEvents) == 0 {
				continue
			}
			result.hasAny = true
			for _, record := range payload.BrokerEvents {
				audit, err := paperbroker.ParseTMFAuditRecord(record)
				if err != nil || audit.CycleID() != cycleID {
					result.invalid = true
					continue
				}
				fallbackGrouped[cycleID] = append(fallbackGrouped[cycleID], auditRecordEntry{eventID: event.eventID, sequence: event.sequence, event: audit})
			}
		}
	}
	cycleIDs := map[string]bool{}
	for cycleID := range tmfGrouped {
		cycleIDs[cycleID] = true
	}
	for cycleID := range fallbackGrouped {
		cycleIDs[cycleID] = true
	}
	for cycleID := range cycleIDs {
		if ctx.Err() != nil {
			break
		}
		entries := tmfGrouped[cycleID]
		if len(entries) == 0 {
			entries = fallbackGrouped[cycleID]
		}
		sort.Slice(entries, func(i, j int) bool { return entries[i].event.Sequence() < entries[j].event.Sequence() })
		chain := make([]paperbroker.TMFAuditEvent, 0, len(entries))
		for _, entry := range entries {
			chain = append(chain, entry.event)
		}
		if err := paperbroker.ValidateTMFAuditChain(chain); err != nil {
			result.invalid = true
			continue
		}
		cycle, err := buildAuditCycle(cycleID, chain)
		if err != nil {
			result.invalid = true
			continue
		}
		cycle.completed = result.completedIDs[cycleID]
		result.cycles = append(result.cycles, cycle)
	}
	if result.invalid {
		warnings = append(warnings, "tmf_audit_invalid")
	}
	sort.Slice(result.cycles, func(i, j int) bool { return result.cycles[i].at.Before(result.cycles[j].at) })
	return result, warnings
}

func buildAuditCycle(cycleID string, events []paperbroker.TMFAuditEvent) (*auditCycle, error) {
	mark := 1.0
	cycle := &auditCycle{cycleID: cycleID, source: "runtime_evidence", events: append([]paperbroker.TMFAuditEvent(nil), events...)}
	position := 0
	entryPrice := 0.0
	entryAt := time.Time{}
	lastSnapshotAt := time.Time{}
	lastSnapshotPrice := 0.0
	var direction string
	for _, event := range events {
		if event.EventAt().After(cycle.at) {
			cycle.at = event.EventAt()
		}
		if event.TradingDate() > cycle.latestDate {
			cycle.latestDate = event.TradingDate()
		}
		cycle.realized += event.RealizedPNLDeltaTWD()
		cycle.fees += event.FeeDeltaTWD()
		if event.FillPriceTWD() > 0 {
			mark = event.FillPriceTWD()
		}
		switch event.Kind() {
		case paperbroker.TMFAuditFilled:
			position = event.PositionAfter()
			entryPrice = event.FillPriceTWD()
			at := event.EventAt()
			entryAt = at
			value := sideDirection(string(event.Side()))
			direction = value
		case paperbroker.TMFAuditStopFilled, paperbroker.TMFAuditForceFlat:
			position = event.PositionAfter()
			if position == 0 {
				entryPrice = 0
				entryAt = time.Time{}
			}
		case paperbroker.TMFAuditSnapshot:
			lastSnapshotAt = event.ObservedAt()
			lastSnapshotPrice = event.FillPriceTWD()
		}
	}
	projection, err := paperbroker.ProjectTMFAuditEvents(events, mark, paperbroker.TMFInitialEquityTWD)
	if err != nil {
		return nil, err
	}
	cycle.realized = projection.RealizedPNLTWD()
	cycle.fees = projection.CumulativeFeesTWD()
	cycle.position = position
	if position != 0 {
		entry := entryPrice
		cycle.entryPrice = &entry
		if entryAt.After(lastSnapshotAt) || lastSnapshotAt.IsZero() {
			// A snapshot older than the current entry cannot be used as the
			// current mark for an active position.
			cycle.currentPrice = nil
		} else if lastSnapshotPrice > 0 {
			current := lastSnapshotPrice
			cycle.currentPrice = &current
			unrealized := float64(position) * (current - entryPrice) * paperbroker.TMFContractMultiplier
			cycle.unrealized = &unrealized
		}
	} else {
		zero := 0.0
		cycle.unrealized = &zero
		direction = "flat"
	}
	if direction != "" {
		cycle.direction = stringPtr(direction)
	}
	if !lastSnapshotAt.IsZero() {
		at := lastSnapshotAt
		cycle.asOf = &at
	} else if !cycle.at.IsZero() {
		at := cycle.at
		cycle.asOf = &at
	}
	if cycle.at.IsZero() {
		return nil, errors.New("audit cycle has no event time")
	}
	return cycle, nil
}

func (c *auditCycle) positionEvidence() positionEvidence {
	if c == nil || c.at.IsZero() {
		return positionEvidence{source: "unknown"}
	}
	return positionEvidence{
		known: true, contracts: c.position, product: stringPtr("TMF"), direction: c.direction,
		entryPrice: c.entryPrice, currentPrice: c.currentPrice, unrealized: c.unrealized,
		asOf: c.asOf, at: timePtr(c.at), cycleID: c.cycleID, source: c.source, verified: true,
	}
}

type positionEvidence struct {
	known             bool
	contracts         int
	cycleID           string
	product, contract *string
	direction         *string
	entryPrice        *float64
	currentPrice      *float64
	unrealized        *float64
	stopPrice         *float64
	dailyRealized     *float64
	asOf, at          *time.Time
	source            string
	verified          bool
	conflict          bool
	// portfolio marks the Portfolio book's position (portfolioPosition);
	// markUnknown is set when its account mark withheld the unrealized P&L.
	portfolio, markUnknown bool
}

func (p positionEvidence) contractsPtr() *int {
	if !p.known {
		return nil
	}
	value := p.contracts
	return &value
}

type dayResultEvidence struct {
	fillCount int
	complete  bool
}

type agentData struct {
	decision        *DecisionSummary
	positions       []positionEvidence
	trades          []TradeView
	dayResult       *dayResultEvidence
	completed       bool
	explicitCash    bool
	hasObservedFill bool
	entrySide       map[string]string
	exitSide        map[string]string
	quantity        map[string]int
	entryOrder      map[string]string
	exitOrder       map[string]string
	contract        map[string]string
	advice          *AdviceSummary
	portfolioPNL    *portfolioPNL
	// agentFill is an observed fill outside the Portfolio ledger.
	agentFill bool
	// portfolioUntrusted is a date on or after the ledger trust cutoff: no
	// Portfolio value of it is shown.
	portfolioUntrusted bool
}

type agentEvent struct {
	id, cycleID, stage, state, status string
	at                                time.Time
	source                            string
	details                           map[string]any
	sequence                          int64
}

// extractAgentDataFrom projects one date. dayEvents must contain, in sequence
// order, at least every Runtime event that belongs to date; the Portfolio
// ledger comes from the acquisition-wide projection.
func extractAgentDataFrom(ctx context.Context, dayEvents iter.Seq[runtimeEvent], operations []operationEvent, date string, portfolio *portfolioProjection, portfolioUntrusted bool) agentData {
	data := agentData{entrySide: map[string]string{}, exitSide: map[string]string{}, quantity: map[string]int{}, entryOrder: map[string]string{}, exitOrder: map[string]string{}, contract: map[string]string{}}
	agentEvents := []agentEvent{}
	for _, event := range operations {
		if ctx.Err() != nil {
			return data
		}
		agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, stage: event.stage, status: event.status, at: event.at, source: "operation_log", details: event.details, sequence: event.sequence})
	}
	for event := range dayEvents {
		if ctx.Err() != nil {
			return data
		}
		if !runtimeEventBelongsToDate(event, date) {
			continue
		}
		switch event.eventType {
		case "paper.agent_session.state":
			var payload struct {
				SchemaVersion int            `json:"agent_paper_state_schema_version"`
				State         string         `json:"state"`
				Details       map[string]any `json:"details"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 {
				agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, state: payload.State, at: event.createdAt, source: "runtime_evidence", details: payload.Details, sequence: event.sequence})
			}
		case "paper.agent_session.day_result":
			var payload struct {
				SchemaVersion int `json:"agent_paper_day_result_schema_version"`
				Result        struct {
					TradingDate       string `json:"trading_date"`
					IntradayRechecked bool   `json:"intraday_rechecked"`
					EndOfDayFlat      bool   `json:"end_of_day_flat"`
					Reconciled        bool   `json:"reconciled"`
					FillCount         int    `json:"fill_count"`
				} `json:"result"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 && payload.Result.TradingDate == date {
				data.dayResult = &dayResultEvidence{fillCount: payload.Result.FillCount, complete: payload.Result.IntradayRechecked && payload.Result.EndOfDayFlat && payload.Result.Reconciled}
				data.completed = data.dayResult.complete
			}
		case "paper.agent_decision":
			var payload struct {
				SchemaVersion int `json:"agent_decision_schema_version"`
				Decision      struct {
					Decision        string `json:"decision"`
					StrategyID      string `json:"strategy_id"`
					StrategyVersion string `json:"strategy_version"`
				} `json:"decision"`
			}
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 {
				agentEvents = append(agentEvents, agentEvent{id: event.eventID, cycleID: event.cycleID, stage: "agent.decision", state: payload.Decision.Decision, at: event.createdAt, source: "runtime_evidence", sequence: event.sequence})
			}
		case "paper.cycle":
			var payload persistedPaperCyclePayload
			if json.Unmarshal([]byte(event.payload), &payload) == nil && payload.SchemaVersion == 1 && payload.Runtime.Cycle.State == "completed" {
				data.completed = true
			}
		}
	}
	sort.SliceStable(agentEvents, func(i, j int) bool {
		if agentEvents[i].at.Equal(agentEvents[j].at) {
			return agentEvents[i].sequence < agentEvents[j].sequence
		}
		return agentEvents[i].at.Before(agentEvents[j].at)
	})
	for _, event := range agentEvents {
		data.collectIntent(event)
	}
	for _, event := range agentEvents {
		data.collectObservation(event)
	}
	data.applyPortfolio(ctx, portfolio, date, portfolioUntrusted)
	return data
}

func (d *agentData) collectIntent(event agentEvent) {
	if event.cycleID == "" {
		return
	}
	if event.state == "intraday_advice_observed" {
		advice := &AdviceSummary{Status: stringValue(event.details, "status"), At: timePtr(event.at), PositionEffect: stringValue(event.details, "position_effect")}
		if value := stringValue(event.details, "action"); value != "" {
			advice.Action = stringPtr(value)
		}
		if value := stringValue(event.details, "rationale"); value != "" {
			advice.Rationale = stringPtr(value)
		}
		if d.advice == nil || !event.at.Before(*d.advice.At) {
			d.advice = advice
		}
		return
	}
	if event.stage == "agent.decision" && stringValue(event.details, "phase") == "intraday" {
		return
	}
	action := stringValue(event.details, "action")
	side := stringValue(event.details, "side")
	strategyID := stringValue(event.details, "strategy_id")
	strategyVersion := stringValue(event.details, "strategy_version")
	rationale := stringValue(event.details, "rationale")
	if event.stage == "agent.decision" || event.state == "premarket_decision_accepted" || event.state == "intraday_decision_applied" {
		if action == "" {
			action = event.state
		}
		if event.stage == "agent.decision" && action == "" {
			action = event.state
		}
		if event.state == "premarket_decision_accepted" && action == "cash" {
			d.explicitCash = true
		}
		if action == "cash" || action == "flat" {
			d.explicitCash = true
		}
		if d.decision != nil {
			if side == "" {
				side = d.decision.Side
			}
			if strategyID == "" {
				strategyID = d.decision.StrategyID
			}
			if strategyVersion == "" {
				strategyVersion = d.decision.StrategyVersion
			}
			if rationale == "" {
				rationale = d.decision.Rationale
			}
		}
		decision := &DecisionSummary{Action: action, Side: side, StrategyID: strategyID, StrategyVersion: strategyVersion, Rationale: rationale}
		decision.At = timePtr(event.at)
		decision.Source = event.source
		if d.decision == nil || decision.At.After(*d.decision.At) || decision.At.Equal(*d.decision.At) {
			d.decision = decision
		}
		if side == "Buy" || strings.EqualFold(side, "long") {
			d.entrySide[event.cycleID] = "Buy"
		} else if side == "Sell" || strings.EqualFold(side, "short") {
			d.entrySide[event.cycleID] = "Sell"
		}
	}
	if event.stage == "order.intent" {
		if side != "" {
			d.entrySide[event.cycleID] = normalizeSide(side)
		}
		if quantity := intValue(event.details, "quantity"); quantity > 0 {
			d.quantity[event.cycleID] = quantity
		}
		if orderID := stringValue(event.details, "client_order_id"); orderID != "" {
			d.entryOrder[event.cycleID] = orderID
		}
	}
	if event.stage == "order.exit_intent" {
		if side != "" {
			d.exitSide[event.cycleID] = normalizeSide(side)
		}
		if orderID := stringValue(event.details, "client_order_id"); orderID != "" {
			d.exitOrder[event.cycleID] = orderID
		}
	}
	if strings.Contains(event.stage, "opening_observation") {
		if contract := stringValue(event.details, "contract"); contract != "" {
			d.contract[event.cycleID] = contract
		}
	}
}

func (d *agentData) collectObservation(event agentEvent) {
	if event.cycleID == "" {
		return
	}
	if event.source == "operation_log" && event.status != "succeeded" {
		return
	}
	if position, ok := intValueOK(event.details, "position"); ok {
		d.positions = append(d.positions, d.positionEvidence(event, position))
	}
	state := event.state
	if state == "" {
		state = event.stage
	}
	orderState := stringValue(event.details, "state")
	if event.stage == "entry.result" && orderState == "filled" {
		d.hasObservedFill, d.agentFill = true, true
		position := intSign(d.entrySide[event.cycleID])
		if _, ok := intValueOK(event.details, "position"); !ok && position != 0 {
			d.positions = append(d.positions, d.positionEvidence(event, position))
		}
		d.addTrade(event, "entry", d.entryOrder[event.cycleID], d.entrySide[event.cycleID])
	}
	if event.stage == "broker.exit_reconcile" && orderState == "filled" {
		d.hasObservedFill, d.agentFill = true, true
		d.positions = append(d.positions, d.positionEvidence(event, 0))
		d.addTrade(event, "exit", d.exitOrder[event.cycleID], d.exitSide[event.cycleID])
	}
	switch state {
	case "agent_entry_reconciled", "agent_entry_fill_observed":
		if orderState == "filled" {
			d.hasObservedFill, d.agentFill = true, true
			position := intSign(d.entrySide[event.cycleID])
			if position != 0 {
				d.positions = append(d.positions, d.positionEvidence(event, position))
			}
			d.addTrade(event, "entry", stringValue(event.details, "client_order_id"), d.entrySide[event.cycleID])
		}
	case "agent_exit_reconciled":
		if orderState == "filled" {
			d.hasObservedFill, d.agentFill = true, true
			d.positions = append(d.positions, d.positionEvidence(event, 0))
			d.addTrade(event, "exit", stringValue(event.details, "client_order_id"), d.exitSide[event.cycleID])
		}
	case "agent_entry_reduced_to_cash":
		d.explicitCash = true
	case "agent_end_of_day_safety_completed":
		if boolValue(event.details, "reconciled") {
			d.positions = append(d.positions, d.positionEvidence(event, 0))
		}
	}
}

func (d agentData) positionEvidence(event agentEvent, position int) positionEvidence {
	var direction *string
	if position > 0 {
		value := "long"
		direction = &value
	} else if position < 0 {
		value := "short"
		direction = &value
	} else {
		value := "flat"
		direction = &value
	}
	contract := stringValue(event.details, "contract")
	if contract == "" {
		contract = d.contract[event.cycleID]
	}
	var contractPtr *string
	if contract != "" {
		contractPtr = &contract
	}
	var productPtr *string
	if product := stringValue(event.details, "product"); product != "" {
		productPtr = stringPtr(product)
	}
	entryPrice, _ := floatValuePtr(event.details, "entry_price_twd")
	currentPrice, _ := floatValuePtr(event.details, "mark_price_twd")
	unrealized, _ := floatValuePtr(event.details, "unrealized_pnl_twd")
	stopPrice, _ := floatValuePtr(event.details, "stop_price_twd")
	dailyRealized, _ := floatValuePtr(event.details, "daily_realized_pnl_twd")
	asOf := timePtr(event.at)
	if value := stringValue(event.details, "as_of"); value != "" {
		if parsed, err := time.Parse(time.RFC3339Nano, value); err == nil {
			asOf = timePtr(parsed)
		}
	}
	return positionEvidence{known: true, contracts: position, cycleID: event.cycleID, product: productPtr, direction: direction, contract: contractPtr, entryPrice: entryPrice, currentPrice: currentPrice, unrealized: unrealized, stopPrice: stopPrice, dailyRealized: dailyRealized, at: timePtr(event.at), asOf: asOf, source: event.source, verified: event.source == "runtime_evidence" || boolValue(event.details, "verified")}
}

func (d *agentData) addTrade(event agentEvent, effect, orderID, exposureSide string) {
	if orderID == "" {
		orderID = stringValue(event.details, "client_order_id")
	}
	var side *string
	if exposureSide != "" {
		value := normalizeSide(exposureSide)
		side = &value
	}
	var direction *string
	if side != nil {
		value := sideDirection(*side)
		direction = &value
	}
	var contract *string
	contractValue := stringValue(event.details, "contract")
	if contractValue == "" {
		contractValue = d.contract[event.cycleID]
	}
	if value := contractValue; value != "" {
		contract = &value
	}
	quantity := d.quantity[event.cycleID]
	if quantity == 0 {
		quantity = intValue(event.details, "quantity")
	}
	var quantityPtr *int
	if quantity > 0 {
		quantityPtr = &quantity
	}
	id := event.id
	if id == "" {
		id = orderID
	}
	price := observedFillPrice(event.details, effect)
	var product *string
	if value := stringValue(event.details, "product"); value != "" {
		product = stringPtr(value)
	}
	for index := range d.trades {
		existing := &d.trades[index]
		if existing.CycleID != event.cycleID || existing.Effect != effect {
			continue
		}
		if existing.Product == nil {
			existing.Product = product
		}
		if existing.Contract == nil {
			existing.Contract = contract
		}
		if existing.Side == nil {
			existing.Side, existing.Direction = side, direction
		}
		if existing.Quantity == nil {
			existing.Quantity = quantityPtr
		}
		if existing.PriceTWD == nil {
			existing.PriceTWD = price
		}
		return
	}
	d.trades = append(d.trades, TradeView{ID: id, Product: product, Contract: contract, Effect: effect, Side: side, Direction: direction, Quantity: quantityPtr, PriceTWD: price, Status: "observed", At: event.at, CycleID: event.cycleID, Source: event.source})
}

// timeline needs the detailed day (detailForDate).
func (d dashboardData) timeline() []TimelineEvent {
	items := []timelineItem{}
	for _, event := range d.detail.operations {
		stage, ok := operationTimelineStage(event.stage, event.details)
		if !ok {
			continue
		}
		items = append(items, timelineItem{at: event.at, sequence: event.sequence, event: TimelineEvent{ID: event.eventID, Stage: stage, Source: "operation_log", OriginalStage: event.stage, CycleID: event.cycleID, Status: event.status, ErrorCode: event.errorCode, At: event.at}})
	}
	for _, event := range d.detail.timeline {
		stage, at, status, original, ok := runtimeTimelineStage(event, d.tradingDate)
		if !ok {
			continue
		}
		items = append(items, timelineItem{at: at, sequence: event.sequence, event: TimelineEvent{ID: event.eventID, Stage: stage, Source: "runtime_evidence", OriginalStage: original, CycleID: event.cycleID, Status: status, At: at}})
	}
	sort.SliceStable(items, func(i, j int) bool {
		if items[i].at.Equal(items[j].at) {
			return items[i].sequence < items[j].sequence
		}
		return items[i].at.Before(items[j].at)
	})
	result := make([]TimelineEvent, 0, len(items))
	for _, item := range items {
		result = append(result, item.event)
	}
	return result
}

type timelineItem struct {
	at       time.Time
	sequence int64
	event    TimelineEvent
}

func operationTimelineStage(stage string, details map[string]any) (TimelineStage, bool) {
	lower := strings.ToLower(stage)
	switch {
	case lower == "paper-portfolio.open" || lower == "paper-portfolio.open-daily":
		return StageRuntime, true
	case lower == "paper-portfolio.poll-risk":
		return StageRisk, true
	case lower == "paper-portfolio.close-day" || lower == "paper-portfolio.close-all":
		return StageExit, true
	case lower == "paper-portfolio.close-session":
		return StageEOD, true
	case lower == "paper-portfolio.reconcile" || lower == "paper-portfolio.recover":
		return StageReconcile, true
	case lower == "paper-day.capture-input" || strings.HasPrefix(lower, "input.capture."):
		return StagePreparation, true
	case lower == "paper-day.session" || lower == "paper-day.activate":
		return StageRuntime, true
	case lower == "market.regime-shadow":
		return StageDecision, true
	case lower == "paper-day.trade-report":
		return StageReconcile, true
	case lower == "agent.decision" || lower == "decision" || strings.Contains(lower, "accept-decision"):
		return StageDecision, true
	case strings.Contains(lower, "opening_gap_guard"):
		return StageGapCheck, true
	case strings.HasPrefix(lower, "risk."):
		return StageRisk, true
	case lower == "entry.result":
		if strings.EqualFold(stringValue(details, "state"), "filled") {
			return StageFill, true
		}
		return StageOrder, true
	case lower == "broker.order_state" && strings.EqualFold(stringValue(details, "state"), "filled"):
		return StageFill, true
	case strings.Contains(lower, "final_reconcile") || lower == "broker.exit_reconcile" || lower == "broker.snapshot.final":
		return StageReconcile, true
	case strings.Contains(lower, "eod") || strings.Contains(lower, "end_of_day"):
		return StageEOD, true
	case strings.Contains(lower, "exit") || lower == "broker.snapshot.close":
		return StageExit, true
	case strings.Contains(lower, "order") || strings.Contains(lower, "submit"):
		return StageOrder, true
	default:
		return "", false
	}
}

func runtimeTimelineStage(event runtimeEvent, date string) (TimelineStage, time.Time, string, string, bool) {
	at := event.createdAt
	switch event.eventType {
	case "tmf.audit":
		var payload tmfAuditPayload
		if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 {
			return "", time.Time{}, "", "", false
		}
		audit, err := paperbroker.ParseTMFAuditRecord(payload.Record)
		if err != nil || audit.TradingDate() != date {
			return "", time.Time{}, "", "", false
		}
		at = audit.EventAt()
		original := string(audit.Kind())
		switch audit.Kind() {
		case paperbroker.TMFAuditSubmitted, paperbroker.TMFAuditExpired:
			return StageOrder, at, "succeeded", original, true
		case paperbroker.TMFAuditFilled:
			return StageFill, at, "succeeded", original, true
		case paperbroker.TMFAuditStopChecked:
			return StageRisk, at, "succeeded", original, true
		case paperbroker.TMFAuditStopFilled, paperbroker.TMFAuditForceFlat:
			return StageExit, at, "succeeded", original, true
		case paperbroker.TMFAuditSnapshot:
			return StageReconcile, at, "succeeded", original, true
		}
	case "paper.agent_session.state":
		if !runtimeEventBelongsToDate(event, date) {
			return "", time.Time{}, "", "", false
		}
		var payload struct {
			SchemaVersion int            `json:"agent_paper_state_schema_version"`
			State         string         `json:"state"`
			Details       map[string]any `json:"details"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 {
			return "", time.Time{}, "", "", false
		}
		stage, _, status, original, ok := stateTimelineStage(payload.State)
		if !ok {
			return "", time.Time{}, "", "", false
		}
		if payload.State == "agent_entry_reconciled" && !strings.EqualFold(stringValue(payload.Details, "state"), "filled") {
			stage = StageOrder
		}
		return stage, at, status, original, true
	case dailyDecisionAcceptedEvent:
		if dailySelectionEventDate(event) != date {
			return "", time.Time{}, "", "", false
		}
		return StageDecision, at, "succeeded", event.eventType, true
	case "paper.daily_selection.requested":
		if dailySelectionEventDate(event) != date {
			return "", time.Time{}, "", "", false
		}
		return StageDecision, at, "succeeded", event.eventType, true
	case dailyRegimeAuditEvent:
		if dailySelectionEventDate(event) != date {
			return "", time.Time{}, "", "", false
		}
		return StageDecision, at, "succeeded", "market.regime-audit", true
	case "paper.agent_session.day_result":
		if event.createdAt.IsZero() || event.createdAt.In(taipei).Format(time.DateOnly) != date {
			return "", time.Time{}, "", "", false
		}
		var payload struct {
			SchemaVersion int `json:"agent_paper_day_result_schema_version"`
			Result        struct {
				TradingDate string `json:"trading_date"`
			} `json:"result"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) != nil || payload.SchemaVersion != 1 || payload.Result.TradingDate != date {
			return "", time.Time{}, "", "", false
		}
		return StageReconcile, at, "succeeded", "day_result", true
	case "paper.agent_decision":
		if event.createdAt.IsZero() || event.createdAt.In(taipei).Format(time.DateOnly) != date {
			return "", time.Time{}, "", "", false
		}
		return StageDecision, at, "succeeded", "agent.decision", true
	case "paper.cycle":
		if event.createdAt.IsZero() || event.createdAt.In(taipei).Format(time.DateOnly) != date {
			return "", time.Time{}, "", "", false
		}
		return StageReconcile, at, "succeeded", "paper.cycle", true
	case "schedule.terminal":
		if event.createdAt.IsZero() || event.createdAt.In(taipei).Format(time.DateOnly) != date {
			return "", time.Time{}, "", "", false
		}
		return StageReconcile, at, "succeeded", event.eventType, true
	case "paper.portfolio_ledger":
		if portfolioCycleDate(event.cycleID) != date {
			return "", time.Time{}, "", "", false
		}
		var payload struct {
			Schema int    `json:"portfolio_ledger_schema_version"`
			Reason string `json:"reason"`
		}
		if json.Unmarshal([]byte(event.payload), &payload) != nil {
			return "", time.Time{}, "", "", false
		}
		if stage, ok := ledgerTimelineStage(payload.Schema, payload.Reason); ok {
			return stage, at, "succeeded", payload.Reason, true
		}
	}
	return "", time.Time{}, "", "", false
}

// ledgerTimelineStage is the timeline stage of a decoded Portfolio ledger
// payload on its cycle date (at its created_at, status succeeded, original
// event its reason). The generation build passes the payload it has already
// decoded for the ledger fold.
func ledgerTimelineStage(schema int, reason string) (TimelineStage, bool) {
	if schema != 1 {
		return "", false
	}
	switch reason {
	case "authorized_order_intent":
		return StageRisk, true
	case "confirmed_open":
		return StageFill, true
	case "confirmed_close":
		return StageExit, true
	case "completed_trading_date":
		return StageEOD, true
	case "initial_reconciliation", "verified_account_snapshot":
		return StageReconcile, true
	case "cancelled_order_intent", "abandoned_unsubmitted_intent":
		return StageOrder, true
	}
	return "", false
}

func stateTimelineStage(state string) (TimelineStage, time.Time, string, string, bool) {
	// This helper is completed by runtimeTimelineStage, which supplies the
	// timestamp. The zero timestamp is replaced by its caller below.
	switch state {
	case "premarket_decision_accepted":
		return StageDecision, time.Time{}, "succeeded", state, true
	case "agent_entry_reduced_to_cash":
		return StageGapCheck, time.Time{}, "succeeded", state, true
	case "agent_risk_approved":
		return StageRisk, time.Time{}, "succeeded", state, true
	case "agent_entry_submitted", "agent_pending_entry_cancelled":
		return StageOrder, time.Time{}, "succeeded", state, true
	case "agent_entry_reconciled", "agent_entry_fill_observed":
		return StageFill, time.Time{}, "succeeded", state, true
	case "agent_exit_submitted", "agent_position_adopted_for_risk_reducing_close":
		return StageExit, time.Time{}, "succeeded", state, true
	case "agent_exit_reconciled":
		return StageExit, time.Time{}, "succeeded", state, true
	case "agent_end_of_day_safety_completed":
		return StageEOD, time.Time{}, "succeeded", state, true
	case brokerProfitLossObservedState:
		return StageReconcile, time.Time{}, "succeeded", state, true
	}
	return "", time.Time{}, "", "", false
}

func runtimeEventBelongsToDate(event runtimeEvent, date string) bool {
	if event.projection != nil {
		return event.projection.belongsDate != "" && event.projection.belongsDate == date
	}
	if observation, ok := brokerProfitLossFromEvent(event); ok {
		return observation.tradingDate == date
	}
	if observed := dailySelectionEventDate(event); observed != "" {
		return observed == date
	}
	return !event.createdAt.IsZero() && event.createdAt.In(taipei).Format(time.DateOnly) == date
}

func sideDirection(side string) string {
	if strings.EqualFold(side, "buy") || strings.EqualFold(side, "long") {
		return "long"
	}
	return "short"
}

func normalizeSide(side string) string {
	if strings.EqualFold(side, "buy") || strings.EqualFold(side, "long") {
		return "Buy"
	}
	if strings.EqualFold(side, "sell") || strings.EqualFold(side, "short") {
		return "Sell"
	}
	return side
}

func intSign(side string) int {
	if strings.EqualFold(side, "Buy") || strings.EqualFold(side, "long") {
		return 1
	}
	if strings.EqualFold(side, "Sell") || strings.EqualFold(side, "short") {
		return -1
	}
	return 0
}

func auditHadPositionBefore(events []paperbroker.TMFAuditEvent, sequence uint64) bool {
	position := 0
	for _, event := range events {
		if event.Sequence() >= sequence {
			break
		}
		position = event.PositionAfter()
	}
	return position != 0
}

func stringValue(values map[string]any, key string) string {
	if values == nil {
		return ""
	}
	value, ok := values[key]
	if !ok {
		return ""
	}
	if typed, ok := value.(string); ok {
		return typed
	}
	return ""
}

func intValue(values map[string]any, key string) int {
	value, ok := intValueOK(values, key)
	if !ok {
		return 0
	}
	return value
}

func intValueOK(values map[string]any, key string) (int, bool) {
	if values == nil {
		return 0, false
	}
	switch value := values[key].(type) {
	case int:
		return value, true
	case int64:
		return int(value), int64(int(value)) == value
	case float64:
		return int(value), value == float64(int(value))
	case json.Number:
		parsed, err := strconv.Atoi(string(value))
		return parsed, err == nil
	default:
		return 0, false
	}
}

func floatValueOK(values map[string]any, key string) (float64, bool) {
	if values == nil {
		return 0, false
	}
	switch value := values[key].(type) {
	case int:
		return float64(value), true
	case int64:
		return float64(value), true
	case float64:
		return value, true
	case json.Number:
		parsed, err := value.Float64()
		return parsed, err == nil
	default:
		return 0, false
	}
}

func floatValuePtr(values map[string]any, key string) (*float64, bool) {
	value, ok := floatValueOK(values, key)
	if !ok {
		return nil, false
	}
	return float64Ptr(value), true
}

func boolValue(values map[string]any, key string) bool {
	value, ok := values[key].(bool)
	return ok && value
}

func timePtr(value time.Time) *time.Time {
	if value.IsZero() {
		return nil
	}
	return &value
}

func float64Ptr(value float64) *float64 { return &value }
func stringPtr(value string) *string    { return &value }

func appendUnique(values []string, value string) []string {
	for _, existing := range values {
		if existing == value {
			return values
		}
	}
	return append(values, value)
}

func uniqueStrings(values []string) []string {
	result := []string{}
	for _, value := range values {
		if value != "" {
			result = appendUnique(result, value)
		}
	}
	sort.Strings(result)
	return result
}
