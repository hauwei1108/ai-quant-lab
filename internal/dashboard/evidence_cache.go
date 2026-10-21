package dashboard

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"sync"
	"sync/atomic"
	"time"
)

// The Evidence cache keeps a verified generation of the append-only Evidence
// across requests, so a request verifies only the rows appended since the
// previous one instead of re-reading and re-hashing the whole history.
//
//   - Every request probes the Runtime store in one read transaction: the tail
//     (sequence, event_hash), the event_hash at the cached tail, the schema
//     cookie, the append-only triggers and the mutable tables (cycles,
//     schedules, alerts), which are always read fresh.
//   - An unchanged tail reuses the generation. A tail that advanced over the
//     same row verifies only the appended rows, continuing the hash chain from
//     the cached tail. Anything else (a lower or rewritten tail, a replaced or
//     shrunk file, a schema or trigger change) discards the generation and
//     rebuilds it from the first row. Without both append-only triggers
//     nothing is kept: every request builds a private generation from every
//     row (slow, but bounded in memory) and discards it.
//   - A build reads in chunks on a second handle. It is published only when it
//     ran to completion, uncanceled, within its memory budget, ended at
//     exactly the probed tail and the file was not replaced meanwhile;
//     otherwise the previous generation stays (or, over budget, is dropped)
//     and the request fails as unavailable.
//   - Revalidation re-reads one chunk a minute and compares it with the
//     generation, so a row changed underneath the triggers is found and the
//     generation rebuilt.
//
// A generation keeps derived structures, not rows (evidence_ingest.go). A
// published generation is immutable: its slices are capped views of arrays
// only the single builder appends to, beyond every published length, and its
// maps and per-date entries are copied before a builder changes them.

var (
	errGenerationDiscarded = errors.New("dashboard evidence generation discarded during the build")
	errReaderClosed        = errors.New("dashboard reader closed")
	errReaderReplaced      = fmt.Errorf("%w: runtime store replaced", ErrDatabaseUnavailable)
)

const (
	evidenceChunkRows     = 5000
	revalidationChunkRows = 20000
	// The Operation Log chunk re-reads whole trading_date groups through the
	// index and decodes nothing, so it covers more rows a minute.
	revalidationOperationChunkRows = 50000
	revalidationInterval           = time.Minute
	evidenceAcquireAttempts        = 8
)

type evidenceCache struct {
	slots chan struct{}
	log   io.Writer
	logMu sync.Mutex
	// chunkRows, revalidationRows, revalidationEvery and the budgets are the
	// constants of this file and cache_budget.go; tests shrink them on their
	// own instance.
	chunkRows        int
	revalidationRows int
	// revalidationOperationRows bounds the Operation Log rows one chunk
	// re-reads.
	revalidationOperationRows int
	revalidationEvery         time.Duration
	runtimeBudget             int64
	operationBudget           int64
	dayDetailBudget           int64
	runtime                   runtimeCache
	operations                operationCache
	reval                     revalidationState
	hooks                     cacheHooks
}

// cacheHooks are test seams; production leaves them nil.
type cacheHooks struct {
	runtimeProbe   func(*sourceProbe)
	operationProbe func(*sourceProbe)
	chunk          func(ctx context.Context, kind string) error
	// project runs once a request holds its Evidence route slot.
	project func()
}

func newEvidenceCache(slots chan struct{}, log io.Writer) *evidenceCache {
	return &evidenceCache{slots: slots, log: log, chunkRows: evidenceChunkRows, revalidationRows: revalidationChunkRows, revalidationOperationRows: revalidationOperationChunkRows, revalidationEvery: revalidationInterval,
		runtimeBudget: runtimeGenerationBudget, operationBudget: operationGenerationBudget, dayDetailBudget: dayDetailBudget}
}

func (c *evidenceCache) logf(format string, args ...any) {
	if c.log == nil {
		return
	}
	c.logMu.Lock()
	defer c.logMu.Unlock()
	fmt.Fprintf(c.log, format+"\n", args...)
}

// acquireSlot takes the shared Evidence slot for build or revalidation work.
func (c *evidenceCache) acquireSlot(ctx context.Context) (func(), error) {
	if c.slots == nil {
		return func() {}, nil
	}
	select {
	case c.slots <- struct{}{}:
		return func() { <-c.slots }, nil
	case <-ctx.Done():
		return nil, ctx.Err()
	}
}

// generationSlot publishes generations of one kind and runs at most one
// refresh at a time.
type generationSlot[G any] struct {
	current  atomic.Pointer[G]
	mu       sync.Mutex
	inflight *refreshCall[G]
	// epoch changes whenever the current generation is discarded, so a build
	// that started before the discard is never published.
	epoch    uint64
	lineages uint64
	ids      uint64
}

type refreshCall[G any] struct {
	done  chan struct{}
	epoch uint64
	gen   *G
	err   error
}

// waitIdle waits for the refresh in flight, if any, or for ctx.
func (s *generationSlot[G]) waitIdle(ctx context.Context) error {
	s.mu.Lock()
	call := s.inflight
	s.mu.Unlock()
	if call == nil {
		return nil
	}
	select {
	case <-call.done:
		return nil
	case <-ctx.Done():
		return ctx.Err()
	}
}

// begin registers a refresh from base, or returns nil when another refresh is
// in flight or base is no longer current (the caller then probes again). A
// cold rebuild of an existing generation first discards it, so no request
// reuses a generation found to differ from the store.
func (s *generationSlot[G]) begin(base *G, rebuild bool) *refreshCall[G] {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.inflight != nil || s.current.Load() != base {
		return nil
	}
	if rebuild && base != nil {
		s.epoch++
		s.current.Store(nil)
	}
	call := &refreshCall[G]{done: make(chan struct{}), epoch: s.epoch}
	s.inflight = call
	return call
}

// finish publishes gen when the build succeeded and nothing was discarded
// since it began, and wakes every waiter.
func (s *generationSlot[G]) finish(call *refreshCall[G], gen *G, err error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err == nil && call.epoch != s.epoch {
		err = errGenerationDiscarded
	}
	if err == nil {
		s.current.Store(gen)
	} else {
		gen = nil
	}
	s.inflight = nil
	call.gen, call.err = gen, err
	close(call.done)
}

// discard drops the current generation; the next request rebuilds.
func (s *generationSlot[G]) discard() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.epoch++
	s.current.Store(nil)
}

func (s *generationSlot[G]) nextLineage() uint64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.lineages++
	return s.lineages
}

func (s *generationSlot[G]) nextID() uint64 {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.ids++
	return s.ids
}

// budgetRetry remembers a build that went over its budget, so no build
// starts again before until.
type budgetRetry struct {
	mu    sync.Mutex
	until time.Time
	err   error
}

// blocked reads the clock only while a retry is pending.
func (b *budgetRetry) blocked(now func() time.Time) error {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.err != nil && now().Before(b.until) {
		return b.err
	}
	return nil
}

func (b *budgetRetry) record(now time.Time, err error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.until, b.err = now.Add(overBudgetRetry), err
}

// overBudget handles a build that went over its budget: it drops the current
// generation, logs, and blocks builds for overBudgetRetry. Other errors are
// left to the caller.
func (c *evidenceCache) overBudget(r *Reader, retry *budgetRetry, discard func(), err error) {
	var over overBudgetError
	if !errors.As(err, &over) {
		return
	}
	if discard != nil {
		discard()
	}
	retry.record(r.now(), over)
	c.logf("%s", over.Error())
}

type runtimeCache struct {
	generationSlot[runtimeGeneration]
	retry       budgetRetry
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// acquireRuntime returns a generation that equals the store as this request's
// own probe saw it, and the mutable tables from that probe. Without the
// append-only triggers the request builds a private generation from every row
// instead, and nothing is kept.
func (c *evidenceCache) acquireRuntime(ctx context.Context, r *Reader, tradingDate string) (*runtimeGeneration, mutableEvidence, error) {
	slot := &c.runtime
	for attempt := 0; attempt < evidenceAcquireAttempts; attempt++ {
		if err := slot.waitIdle(ctx); err != nil {
			return nil, mutableEvidence{}, err
		}
		identity, err := r.currentIdentity()
		if err != nil {
			return nil, mutableEvidence{}, err
		}
		if err = slot.retry.blocked(r.now); err != nil {
			return nil, mutableEvidence{}, fmt.Errorf("%w: %v", ErrDatabaseUnavailable, err)
		}
		base := slot.current.Load()
		var cached evidenceTail
		var baseKey *generationKey
		if base != nil {
			cached, baseKey = base.key.tail, &base.key
		}
		probe, err := probeRuntime(ctx, r.db, cached, tradingDate)
		if err != nil {
			return nil, mutableEvidence{}, fmt.Errorf("%w: runtime evidence probe", ErrDatabaseUnavailable)
		}
		probe.identity = identity
		if c.hooks.runtimeProbe != nil {
			c.hooks.runtimeProbe(&probe.sourceProbe)
		}
		if !probe.appendOnly {
			if base != nil {
				slot.discard()
				c.logf("dashboard evidence cache bypassed: runtime_events append-only triggers missing or changed")
			}
			gen, err := c.buildRuntime(ctx, r, runtimeBuildJob{probe: probe.sourceProbe})
			if err != nil {
				c.overBudget(r, &slot.retry, nil, err)
				return nil, mutableEvidence{}, fmt.Errorf("%w: runtime evidence: %v", ErrDatabaseUnavailable, err)
			}
			return gen, probe.mutable, nil
		}
		decision, reason := decideRefresh(baseKey, probe.sourceProbe)
		if decision == reuseGeneration {
			return base, probe.mutable, nil
		}
		call := slot.begin(base, decision == coldBuild)
		if call == nil {
			continue
		}
		if reason != "" {
			c.logf("dashboard evidence cache rebuilt: runtime %s", reason)
		}
		build := runtimeBuildJob{probe: probe.sourceProbe, published: true}
		if decision == appendRows {
			build.base = base
		}
		if !r.background.run(func(lifetime context.Context) {
			gen, err := c.buildRuntime(lifetime, r, build)
			c.overBudget(r, &slot.retry, slot.discard, err)
			slot.finish(call, gen, err)
		}) {
			slot.finish(call, nil, errReaderClosed)
		}
		select {
		case <-call.done:
		case <-ctx.Done():
			return nil, mutableEvidence{}, ctx.Err()
		}
		if call.err != nil {
			return nil, mutableEvidence{}, fmt.Errorf("%w: runtime evidence: %v", ErrDatabaseUnavailable, call.err)
		}
		return call.gen, probe.mutable, nil
	}
	return nil, mutableEvidence{}, fmt.Errorf("%w: runtime evidence kept changing", ErrDatabaseUnavailable)
}

type runtimeBuildJob struct {
	base  *runtimeGeneration // nil for a cold build
	probe sourceProbe
	// published is set for a build of the shared generation (on the builder
	// goroutine); a private build runs in its request and is never kept.
	published bool
}

// buildRuntime reads and verifies the rows after the base (all rows for a cold
// build) up to the probed tail. A cold build, or an append larger than one
// chunk, holds the Evidence slot for each chunk.
func (c *evidenceCache) buildRuntime(ctx context.Context, r *Reader, job runtimeBuildJob) (*runtimeGeneration, error) {
	var builder *runtimeBuilder
	var lineage uint64
	if job.base != nil {
		builder, lineage = continueRuntimeBuilder(job.base, c.runtimeBudget), job.base.lineage
		c.runtime.appendBuild.Add(1)
	} else {
		builder, lineage = newRuntimeBuilder(c.runtimeBudget), c.runtime.nextLineage()
		if job.published {
			c.runtime.coldBuilds.Add(1)
		}
	}
	target := job.probe.tail
	for target.exists {
		cursor := builder.chain.cursor
		if cursor.rows > 0 && cursor.seq >= target.seq {
			break
		}
		if c.hooks.chunk != nil {
			if err := c.hooks.chunk(ctx, "runtime"); err != nil {
				return nil, err
			}
		}
		release := func() {}
		if job.base == nil || cursor.rows == 0 || target.seq-cursor.seq > int64(c.chunkRows) {
			var err error
			if release, err = c.acquireSlot(ctx); err != nil {
				return nil, err
			}
		}
		count, err := readRuntimeRange(ctx, r.buildDB, cursor.afterSequence(), target.seq, c.chunkRows, builder.add)
		release()
		if err != nil {
			return nil, err
		}
		if err = ctx.Err(); err != nil {
			return nil, err
		}
		if count < c.chunkRows {
			break
		}
	}
	if cursor := builder.chain.cursor; (cursor.rows > 0) != target.exists || cursor.seq != target.seq || cursor.hash != target.key {
		return nil, errors.New("runtime rows did not end at the probed tail")
	}
	if after, err := statIdentity(r.runtimeDBPath); err != nil || !after.same(job.probe.identity) {
		return nil, errors.New("runtime store replaced during the build")
	}
	key := generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target}
	return builder.generation(key, c.runtime.nextID(), lineage), nil
}

type operationCache struct {
	generationSlot[operationGeneration]
	retry       budgetRetry
	unreadable  *sourceProbe // guarded by mu: a file and schema with a row the full read cannot scan
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// historyOperations is the Operation Log of a historical acquisition. A log
// that cannot be read is unavailable, never empty, as in the full read; only a
// generation over its budget fails the request.
func (c *evidenceCache) historyOperations(ctx context.Context, r *Reader) (*operationGeneration, []string, error) {
	if r.opLog == nil {
		return nil, []string{}, nil
	}
	db, identity, err := r.opLog.handle(ctx)
	if err != nil {
		return nil, []string{"operation_log_unavailable"}, nil
	}
	gen, err := c.acquireOperations(ctx, r, db, identity)
	if errors.Is(err, errOverBudget) {
		return nil, nil, fmt.Errorf("%w: %v", ErrDatabaseUnavailable, err)
	}
	if err != nil {
		return nil, []string{"operation_log_unavailable"}, nil
	}
	return gen, gen.warned.list(), nil
}

func (c *evidenceCache) acquireOperations(ctx context.Context, r *Reader, db *sql.DB, identity fileIdentity) (*operationGeneration, error) {
	slot := &c.operations
	for attempt := 0; attempt < evidenceAcquireAttempts; attempt++ {
		if err := slot.waitIdle(ctx); err != nil {
			return nil, err
		}
		if err := slot.retry.blocked(r.now); err != nil {
			return nil, err
		}
		base := slot.current.Load()
		var cached evidenceTail
		var baseKey *generationKey
		if base != nil {
			cached, baseKey = base.key.tail, &base.key
		}
		probe, err := probeOperations(ctx, db, cached)
		if err != nil {
			return nil, err
		}
		probe.identity = identity
		if c.hooks.operationProbe != nil {
			c.hooks.operationProbe(&probe)
		}
		slot.mu.Lock()
		unreadable := slot.unreadable != nil && slot.unreadable.identity.same(probe.identity) && slot.unreadable.schemaVersion == probe.schemaVersion && slot.unreadable.triggers == probe.triggers
		slot.mu.Unlock()
		if unreadable {
			return nil, errOperationRowUnreadable
		}
		if !probe.appendOnly {
			if base != nil {
				slot.discard()
				c.logf("dashboard evidence cache bypassed: operation_log_events append-only triggers missing or changed")
			}
			gen, err := c.buildOperations(ctx, r, operationBuildJob{probe: probe, db: db})
			if err != nil {
				c.overBudget(r, &slot.retry, nil, err)
				return nil, err
			}
			return gen, nil
		}
		decision, reason := decideRefresh(baseKey, probe)
		if decision == reuseGeneration {
			return base, nil
		}
		call := slot.begin(base, decision == coldBuild)
		if call == nil {
			continue
		}
		if reason != "" {
			c.logf("dashboard evidence cache rebuilt: operation log %s", reason)
		}
		build := operationBuildJob{probe: probe, db: db, published: true}
		if decision == appendRows {
			build.base = base
		}
		if !r.background.run(func(lifetime context.Context) {
			gen, err := c.buildOperations(lifetime, r, build)
			if errors.Is(err, errOperationRowUnreadable) {
				// The rows are append-only, so the unreadable row stays below
				// every later tail of this file and schema.
				slot.mu.Lock()
				slot.unreadable = &build.probe
				slot.mu.Unlock()
			}
			c.overBudget(r, &slot.retry, slot.discard, err)
			slot.finish(call, gen, err)
		}) {
			slot.finish(call, nil, errReaderClosed)
		}
		select {
		case <-call.done:
		case <-ctx.Done():
			return nil, ctx.Err()
		}
		if call.err != nil {
			return nil, call.err
		}
		return call.gen, nil
	}
	return nil, errors.New("operation log kept changing")
}

type operationBuildJob struct {
	base      *operationGeneration
	probe     sourceProbe
	db        *sql.DB
	published bool
}

func (c *evidenceCache) buildOperations(ctx context.Context, r *Reader, job operationBuildJob) (*operationGeneration, error) {
	var builder *operationBuilder
	var lineage uint64
	after := evidenceTail{}
	if job.base != nil {
		builder, lineage, after = continueOperationBuilder(job.base, c.operationBudget), job.base.lineage, job.base.key.tail
		c.operations.appendBuild.Add(1)
	} else {
		builder, lineage = newOperationBuilder(c.operationBudget), c.operations.nextLineage()
		if job.published {
			c.operations.coldBuilds.Add(1)
		}
	}
	target := job.probe.tail
	lower := chainCursor{rows: 0}
	if after.exists {
		lower = chainCursor{seq: after.seq, rows: 1}
	}
	visit := func(row operationRow) error {
		lower = chainCursor{seq: row.sequence, rows: lower.rows + 1}
		return builder.add(row)
	}
	for target.exists {
		if c.hooks.chunk != nil {
			if err := c.hooks.chunk(ctx, "operations"); err != nil {
				return nil, err
			}
		}
		release := func() {}
		if job.base == nil {
			var err error
			if release, err = c.acquireSlot(ctx); err != nil {
				return nil, err
			}
		}
		count, err := readOperationRange(ctx, job.db, r.mode, lower.afterSequence(), target.seq, c.chunkRows, visit)
		release()
		if err != nil {
			return nil, err
		}
		if err = ctx.Err(); err != nil {
			return nil, err
		}
		if count < c.chunkRows {
			break
		}
	}
	if after, err := statIdentity(r.opLog.path); err != nil || !after.same(job.probe.identity) {
		return nil, errors.New("operation log replaced during the build")
	}
	key := generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target}
	return builder.generation(key, c.operations.nextID(), lineage), nil
}

// dayOperations is the Operation Log of a daily acquisition: the rows of its
// trading date by the trading_date column, with that date's warnings, read
// fresh by every request.
func (r *Reader) dayOperations(ctx context.Context, date string) ([]operationEvent, bool, []string) {
	if r.opLog == nil {
		return nil, false, []string{}
	}
	db, _, err := r.opLog.handle(ctx)
	if err != nil {
		return nil, false, []string{"operation_log_unavailable"}
	}
	return readOperationEventsFrom(ctx, db, r.mode, date)
}

// currentIdentity checks that the Runtime path still names the file this
// Reader's handles opened. A replaced file makes the Reader stale for good;
// LazyReader then opens a new one.
func (r *Reader) currentIdentity() (fileIdentity, error) {
	if r.stale.Load() {
		return fileIdentity{}, errReaderReplaced
	}
	identity, err := statIdentity(r.runtimeDBPath)
	if err != nil || !identity.same(r.identity) {
		r.stale.Store(true)
		return fileIdentity{}, errReaderReplaced
	}
	return identity, nil
}

// replaced reports a Reader whose Runtime file is no longer the one at its
// path.
func (r *Reader) replaced() bool {
	if r == nil || r.cache == nil {
		return false
	}
	_, err := r.currentIdentity()
	return err != nil
}

// backgroundWork runs a Reader's build and revalidation goroutines with a
// lifetime context that Close cancels before waiting for them.
type backgroundWork struct {
	mu      sync.Mutex
	ctx     context.Context
	cancel  context.CancelFunc
	group   sync.WaitGroup
	stopped bool
}

func (b *backgroundWork) start() {
	b.ctx, b.cancel = context.WithCancel(context.Background())
}

// run starts fn unless the work was stopped (or never started).
func (b *backgroundWork) run(fn func(context.Context)) bool {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.stopped || b.ctx == nil {
		return false
	}
	b.group.Add(1)
	go func() {
		defer b.group.Done()
		fn(b.ctx)
	}()
	return true
}

func (b *backgroundWork) stop() {
	b.mu.Lock()
	b.stopped = true
	cancel := b.cancel
	b.mu.Unlock()
	if cancel != nil {
		cancel()
	}
	b.group.Wait()
}

// operationLogSource is the long-lived Operation Log handle. Every use stats
// the path first: a missing file is unavailable (as the per-request open
// was), and a replaced file is reopened.
type operationLogSource struct {
	path     string
	mu       sync.Mutex
	db       *sql.DB
	identity fileIdentity
	closed   bool
}

func (s *operationLogSource) handle(ctx context.Context) (*sql.DB, fileIdentity, error) {
	identity, statErr := statIdentity(s.path)
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.closed {
		return nil, fileIdentity{}, errReaderClosed
	}
	if statErr != nil {
		s.retireLocked()
		return nil, fileIdentity{}, ErrDatabaseUnavailable
	}
	if s.db != nil && s.identity.same(identity) {
		return s.db, identity, nil
	}
	s.retireLocked()
	db, err := openReadOnly(ctx, s.path)
	if err != nil {
		return nil, fileIdentity{}, ErrDatabaseUnavailable
	}
	if after, err := statIdentity(s.path); err != nil || !after.same(identity) {
		_ = db.Close()
		return nil, fileIdentity{}, ErrDatabaseUnavailable
	}
	s.db, s.identity = db, identity
	return db, identity, nil
}

// retireLocked closes the current handle. Queries already running on it end
// with an error; database/sql closes their connections when they return.
func (s *operationLogSource) retireLocked() {
	if s.db != nil {
		_ = s.db.Close()
		s.db = nil
	}
}

func (s *operationLogSource) close() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.closed = true
	s.retireLocked()
}
