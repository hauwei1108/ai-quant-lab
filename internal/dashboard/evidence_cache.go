package dashboard

import (
	"context"
	"database/sql"
	"errors"
	"fmt"
	"io"
	"math"
	"runtime/debug"
	"sync"
	"sync/atomic"
	"time"
)

// The Evidence cache keeps a verified generation of the append-only Evidence
// across requests, so a request verifies only the rows appended since the
// previous one instead of re-reading and re-hashing the whole history.
//
//   - Every request probes the Runtime store in one read transaction: the tail
//     (sequence, event_hash), the row at the cached tail (its event_hash and
//     digest) and the rows after it, the schema cookie, the append-only
//     triggers and the mutable tables (cycles, schedules, alerts), which are
//     always read fresh. A probe without a generation also counts the rows.
//   - An unchanged tail reuses the generation, unless it was discarded while
//     the request probed. A tail that advanced over the same row verifies only
//     the appended rows, continuing the hash chain from the cached tail.
//     Anything else (a lower or rewritten tail, the first rows after an empty
//     generation, a replaced or shrunk file, a schema or trigger change)
//     discards the generation and rebuilds it from the first row. Without both
//     append-only triggers nothing is kept: a request builds a private
//     generation from every row, one request at a time, and drops it when it
//     is done.
//   - A build reads in chunks on a second handle; a cold build holds the
//     Evidence slot for its whole read. It is published only when it ran to
//     completion, uncanceled, within its memory budget, and ended at exactly
//     the probed tail having read exactly the rows the probe counted, and the
//     file was not replaced meanwhile. Otherwise the previous generation stays
//     (or, over budget or after a panic, is dropped and no build of that kind
//     starts again for the same file and schema) and the request probes again
//     or fails as unavailable. A LazyReader starts the cold builds when it
//     opens the store.
//   - Each revalidation tick (one per minute of request activity) compares the
//     generations' row counts with the store, which finds a row inserted into
//     a sequence gap or moved below the tail, and re-reads one chunk, which
//     finds a row changed underneath the triggers at its own sequence; either
//     discards the generation.
//
// A generation keeps derived structures, not rows (evidence_ingest.go). A
// published generation is immutable: its slices are capped views of arrays
// only the single builder appends to, beyond every published length, and its
// maps and per-date entries are copied before a builder changes them.

var (
	errGenerationDiscarded = errors.New("dashboard evidence generation discarded during the build")
	// errEvidenceChanged is a build that read other rows than its probe saw;
	// the request probes again.
	errEvidenceChanged = errors.New("dashboard evidence changed during the build")
	errReaderClosed    = errors.New("dashboard reader closed")
	errReaderReplaced  = fmt.Errorf("%w: runtime store replaced", ErrDatabaseUnavailable)
	// errOperationLogReplaced is an Operation Log file replaced during the
	// build; the request opens the new one.
	errOperationLogReplaced = errors.New("dashboard operation log replaced during the build")
	// errOperationLogUnavailable is a log that cannot be opened or read, which
	// the history views report as operation_log_unavailable, as the full read
	// did.
	errOperationLogUnavailable = errors.New("dashboard operation log unavailable")
	// errWarmingSkipped: warming does not build a private generation.
	errWarmingSkipped = errors.New("dashboard evidence warm-up skipped without append-only triggers")
	// errStatusNoBuild: /api/status does not start a cold or private build;
	// it reports the cache state instead.
	errStatusNoBuild = errors.New("dashboard status does not build evidence")
	// errStatusRebuild: the current generation differs from the store in a
	// way only a cold build resolves, so status must not report it either.
	errStatusRebuild = errors.New("dashboard evidence generation needs a cold build")
	errEvidencePanic = errors.New("dashboard evidence cache work panicked")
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

// acquirePurpose is why a generation is acquired: a request may build
// anything, the warm-up builds only shared generations, and /api/status only
// reuses a generation or appends to it.
type acquirePurpose int

const (
	acquireForRequest acquirePurpose = iota
	acquireForWarming
	acquireForStatus
)

type evidenceCache struct {
	slots chan struct{}
	// privateRuntimeSlot and privateOperationSlot let one request at a time
	// hold a private generation (see privateRuntime).
	privateRuntimeSlot   chan struct{}
	privateOperationSlot chan struct{}
	log                  io.Writer
	logMu                sync.Mutex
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
	// ingest runs for every row a build or revalidation reads, before the
	// row is used.
	ingest func(kind string, sequence int64)
	// tickRows sees the row count checkRowCounts read.
	tickRows func(kind string, rows *int64)
	// project runs once a request holds its Evidence route slot.
	project func()
}

func newEvidenceCache(slots chan struct{}, log io.Writer) *evidenceCache {
	return &evidenceCache{slots: slots, privateRuntimeSlot: make(chan struct{}, 1), privateOperationSlot: make(chan struct{}, 1), log: log,
		chunkRows: evidenceChunkRows, revalidationRows: revalidationChunkRows, revalidationOperationRows: revalidationOperationChunkRows, revalidationEvery: revalidationInterval,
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

// panicError is cache work that panicked. Builds and revalidation run on
// goroutines of their own, where an unrecovered panic would end the process
// (and, as the row stays in the append-only store, so would every restart's
// cold build). The panic is recovered into this error and handled like a
// generation over its budget (failClosed).
type panicError struct {
	value any
	stack []byte
}

func (e panicError) Error() string {
	return fmt.Sprintf("dashboard evidence cache work panicked: %v", e.value)
}

func (e panicError) Unwrap() error { return errEvidencePanic }

// recoverPanic, deferred, turns a panic of the deferring function into *err.
func recoverPanic(err *error) {
	if value := recover(); value != nil {
		*err = panicError{value: value, stack: debug.Stack()}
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

// begin registers a refresh from base (nil for a cold build), or returns nil
// when another refresh is in flight or base is no longer current (the caller
// then probes again).
func (s *generationSlot[G]) begin(base *G) *refreshCall[G] {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.inflight != nil || s.current.Load() != base {
		return nil
	}
	call := &refreshCall[G]{done: make(chan struct{}), epoch: s.epoch}
	s.inflight = call
	return call
}

// retire discards base, found to differ from the store, unless a refresh is
// in flight or base is no longer current, so no request reuses it; the caller
// then probes again without it, which reads the row count a cold build is
// checked against. It reports whether it discarded base.
func (s *generationSlot[G]) retire(base *G) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.inflight != nil || s.current.Load() != base {
		return false
	}
	s.epoch++
	s.current.Store(nil)
	return true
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

// buildBlock remembers a build that cannot succeed again for its file and
// schema: one over its budget (the Evidence only grows) or one that panicked.
// No build of that kind starts again until the file, its schema or its
// triggers change; a restart clears it. Retrying instead would repeat the
// whole cold build every time and fail again.
type buildBlock struct {
	mu  sync.Mutex
	key generationKey
	err error
}

func (b *buildBlock) blocked(probe sourceProbe) error {
	b.mu.Lock()
	defer b.mu.Unlock()
	if b.err != nil && b.key.identity.same(probe.identity) && b.key.schemaVersion == probe.schemaVersion && b.key.triggers == probe.triggers {
		return b.err
	}
	return nil
}

func (b *buildBlock) record(probe sourceProbe, err error) {
	b.mu.Lock()
	defer b.mu.Unlock()
	b.key = generationKey{identity: probe.identity, schemaVersion: probe.schemaVersion, triggers: probe.triggers}
	b.err = err
}

// failClosed handles cache work that went over its budget or panicked: it
// drops the generation (discard, when set), blocks the kind's builds for the
// probed file and schema (buildBlock) and logs. Other errors are left to the
// caller.
func (c *evidenceCache) failClosed(block *buildBlock, probe sourceProbe, discard func(), err error) {
	var over overBudgetError
	var crash panicError
	switch {
	case errors.As(err, &over):
		c.logf("%s", over.Error())
	case errors.As(err, &crash):
		c.logf("%s\n%s", crash.Error(), crash.stack)
	default:
		return
	}
	if discard != nil {
		discard()
	}
	block.record(probe, err)
}

type runtimeCache struct {
	generationSlot[runtimeGeneration]
	block       buildBlock
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// acquireRuntime returns a generation that equals the store as this request's
// own probe saw it, the mutable tables from that probe, and done, which the
// caller calls once it no longer uses the generation. Without the append-only
// triggers the request builds a private generation from every row instead
// and nothing is kept; warming skips that case.
func (c *evidenceCache) acquireRuntime(ctx context.Context, r *Reader, tradingDate string, purpose acquirePurpose) (*runtimeGeneration, mutableEvidence, func(), error) {
	slot := &c.runtime
	for attempt := 0; attempt < evidenceAcquireAttempts; attempt++ {
		if err := slot.waitIdle(ctx); err != nil {
			return nil, mutableEvidence{}, nil, err
		}
		identity, err := r.currentIdentity()
		if err != nil {
			return nil, mutableEvidence{}, nil, err
		}
		base := slot.current.Load()
		var cached evidenceTail
		var baseKey *generationKey
		if base != nil {
			cached, baseKey = base.key.tail, &base.key
		}
		probe, err := probeRuntime(ctx, r.db, cached, tradingDate)
		if err != nil {
			return nil, mutableEvidence{}, nil, fmt.Errorf("%w: runtime evidence probe", ErrDatabaseUnavailable)
		}
		probe.identity = identity
		if c.hooks.runtimeProbe != nil {
			c.hooks.runtimeProbe(&probe.sourceProbe)
		}
		if err = slot.block.blocked(probe.sourceProbe); err != nil {
			return nil, mutableEvidence{}, nil, fmt.Errorf("%w: %v", ErrDatabaseUnavailable, err)
		}
		if !probe.appendOnly {
			if base != nil {
				// Probe again without the cached tail: the private build is
				// checked against the probe's whole-table row count.
				slot.discard()
				c.logf("dashboard evidence cache bypassed: runtime_events append-only triggers missing or changed")
				continue
			}
			switch purpose {
			case acquireForWarming:
				return nil, mutableEvidence{}, nil, errWarmingSkipped
			case acquireForStatus:
				return nil, mutableEvidence{}, nil, errStatusNoBuild
			}
			gen, done, err := c.privateRuntime(ctx, r, probe.sourceProbe)
			switch {
			case err == nil:
				return gen, probe.mutable, done, nil
			case errors.Is(err, errEvidenceChanged):
				continue
			case ctx.Err() != nil && errors.Is(err, ctx.Err()):
				return nil, mutableEvidence{}, nil, err
			}
			return nil, mutableEvidence{}, nil, fmt.Errorf("%w: runtime evidence: %v", ErrDatabaseUnavailable, err)
		}
		decision, reason := decideRefresh(baseKey, probe.sourceProbe)
		if decision == reuseGeneration {
			if slot.current.Load() != base {
				// Revalidation or a detailed day load discarded base while
				// this request probed: they found what the probe cannot see.
				continue
			}
			return base, probe.mutable, func() {}, nil
		}
		if decision == coldBuild && purpose == acquireForStatus {
			if base != nil {
				return nil, mutableEvidence{}, nil, errStatusRebuild
			}
			return nil, mutableEvidence{}, nil, errStatusNoBuild
		}
		if decision == coldBuild && base != nil {
			if slot.retire(base) {
				c.logf("dashboard evidence cache rebuilt: runtime %s", reason)
			}
			continue
		}
		call := slot.begin(base)
		if call == nil {
			continue
		}
		build := runtimeBuildJob{probe: probe.sourceProbe, published: true}
		if decision == appendRows {
			build.base = base
		}
		if !r.background.run(func(lifetime context.Context) {
			gen, err := c.buildRuntime(lifetime, r, build)
			if err != nil && lifetime.Err() != nil {
				err = errReaderClosed
			}
			c.failClosed(&slot.block, build.probe, slot.discard, err)
			slot.finish(call, gen, err)
		}) {
			slot.finish(call, nil, errReaderClosed)
		}
		select {
		case <-call.done:
		case <-ctx.Done():
			return nil, mutableEvidence{}, nil, ctx.Err()
		}
		switch {
		case call.err == nil:
			return call.gen, probe.mutable, func() {}, nil
		case errors.Is(call.err, errGenerationDiscarded) || errors.Is(call.err, errEvidenceChanged):
			// Revalidation, an on-demand load or a replaced file discarded
			// the generation, or the rows changed after the probe: probe
			// again, as the full read would simply have read the store now.
			continue
		}
		return nil, mutableEvidence{}, nil, fmt.Errorf("%w: runtime evidence: %v", ErrDatabaseUnavailable, call.err)
	}
	return nil, mutableEvidence{}, nil, fmt.Errorf("%w: runtime evidence kept changing", ErrDatabaseUnavailable)
}

// privateRuntime builds a generation from every row for this request alone.
// One request at a time holds a private generation: the token is held from
// before the build until done, so concurrent requests without the triggers
// queue for it (until their deadline) instead of each holding a generation of
// up to the budget, which several at once would take past the container's
// memory.
func (c *evidenceCache) privateRuntime(ctx context.Context, r *Reader, probe sourceProbe) (*runtimeGeneration, func(), error) {
	release, err := acquireSlotOf(ctx, c.privateRuntimeSlot)
	if err != nil {
		return nil, nil, err
	}
	gen, err := c.buildRuntime(ctx, r, runtimeBuildJob{probe: probe})
	if err != nil {
		release()
		c.failClosed(&c.runtime.block, probe, nil, err)
		return nil, nil, err
	}
	return gen, release, nil
}

type runtimeBuildJob struct {
	base  *runtimeGeneration // nil for a cold build
	probe sourceProbe
	// published is set for a build of the shared generation (on the builder
	// goroutine); a private build runs in its request and is never kept.
	published bool
}

// buildRuntime reads and verifies the rows after the base (all rows for a cold
// build) up to the probed tail. A panic is returned as a panicError.
func (c *evidenceCache) buildRuntime(ctx context.Context, r *Reader, job runtimeBuildJob) (gen *runtimeGeneration, err error) {
	defer recoverPanic(&err)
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
	// A cold build, or an append of more than one chunk, holds the Evidence
	// slot for its whole read: taken per chunk, every /paper/session
	// observation (which holds the slot for seconds) between two chunks would
	// stretch the build, without bound while the page keeps polling.
	if target.exists && (job.base == nil || job.base.chain.cursor.rows == 0 || target.seq-job.base.chain.cursor.seq > int64(c.chunkRows)) {
		release, err := c.acquireSlot(ctx)
		if err != nil {
			return nil, err
		}
		defer release()
	}
	visit := builder.add
	if c.hooks.ingest != nil {
		visit = func(event *runtimeEvent) error {
			c.hooks.ingest("runtime", event.sequence)
			return builder.add(event)
		}
	}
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
		count, err := readRuntimeRange(ctx, r.buildDB, cursor.afterSequence(), target.seq, c.chunkRows, visit)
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
	cursor := builder.chain.cursor
	if (cursor.rows > 0) != target.exists || cursor.seq != target.seq || cursor.hash != target.key {
		return nil, fmt.Errorf("%w: runtime rows did not end at the probed tail", errEvidenceChanged)
	}
	// A cold build read every row the probe counted; an append the rows the
	// probe counted after the cached tail.
	want := job.probe.rows
	if job.base != nil {
		want = job.base.chain.cursor.rows + job.probe.rowsAbove
	}
	if cursor.rows != want {
		return nil, fmt.Errorf("%w: runtime rows %d up to the tail, probe %d", errEvidenceChanged, cursor.rows, want)
	}
	if after, err := statIdentity(r.runtimeDBPath); err != nil || !after.same(job.probe.identity) {
		// Mark the Reader stale (and forget the replaced file's
		// generations); LazyReader opens the new file.
		_, _ = r.currentIdentity()
		return nil, errors.New("runtime store replaced during the build")
	}
	key := generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target, rows: cursor.rows}
	if target.exists {
		key.tailRow = builder.index[len(builder.index)-1].row
	}
	return builder.generation(key, c.runtime.nextID(), lineage), nil
}

type operationCache struct {
	generationSlot[operationGeneration]
	block       buildBlock
	unreadable  *sourceProbe // guarded by mu: a file and schema with a row the full read cannot scan
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// historyOperations is the Operation Log of a historical acquisition and done
// (see acquireRuntime). A log that cannot be opened or read is unavailable,
// never empty, as in the full read. A generation over its budget, a panic, a
// closed Reader, a log that kept changing or the end of the request fails the
// request instead: those are not states of the log.
func (c *evidenceCache) historyOperations(ctx context.Context, r *Reader, purpose acquirePurpose) (*operationGeneration, []string, func(), error) {
	if r.opLog == nil {
		return nil, []string{}, func() {}, nil
	}
	gen, done, err := c.acquireOperations(ctx, r, purpose)
	switch {
	case err == nil:
		return gen, gen.warned.list(), done, nil
	case errors.Is(err, errOperationLogUnavailable):
		return nil, []string{"operation_log_unavailable"}, func() {}, nil
	case ctx.Err() != nil:
		return nil, nil, nil, fmt.Errorf("%w: %w", ErrDatabaseUnavailable, ctx.Err())
	}
	return nil, nil, nil, fmt.Errorf("%w: operation log: %v", ErrDatabaseUnavailable, err)
}

func (c *evidenceCache) acquireOperations(ctx context.Context, r *Reader, purpose acquirePurpose) (*operationGeneration, func(), error) {
	slot := &c.operations
	for attempt := 0; attempt < evidenceAcquireAttempts; attempt++ {
		if err := slot.waitIdle(ctx); err != nil {
			return nil, nil, err
		}
		db, identity, err := r.opLog.handle(ctx)
		if err != nil {
			if errors.Is(err, errReaderClosed) {
				return nil, nil, err
			}
			return nil, nil, fmt.Errorf("%w: %v", errOperationLogUnavailable, err)
		}
		base := slot.current.Load()
		var cached evidenceTail
		var baseKey *generationKey
		if base != nil {
			cached, baseKey = base.key.tail, &base.key
		}
		probe, err := probeOperations(ctx, db, cached, r.mode)
		if err != nil {
			if ctx.Err() != nil {
				return nil, nil, ctx.Err()
			}
			return nil, nil, fmt.Errorf("%w: probe: %v", errOperationLogUnavailable, err)
		}
		probe.identity = identity
		if c.hooks.operationProbe != nil {
			c.hooks.operationProbe(&probe)
		}
		if err = slot.block.blocked(probe); err != nil {
			return nil, nil, err
		}
		slot.mu.Lock()
		unreadable := slot.unreadable != nil && slot.unreadable.identity.same(probe.identity) && slot.unreadable.schemaVersion == probe.schemaVersion && slot.unreadable.triggers == probe.triggers
		slot.mu.Unlock()
		if unreadable {
			return nil, nil, fmt.Errorf("%w: %w", errOperationLogUnavailable, errOperationRowUnreadable)
		}
		if !probe.appendOnly {
			if base != nil {
				slot.discard()
				c.logf("dashboard evidence cache bypassed: operation_log_events append-only triggers missing or changed")
				continue
			}
			switch purpose {
			case acquireForWarming:
				return nil, nil, errWarmingSkipped
			case acquireForStatus:
				return nil, nil, errStatusNoBuild
			}
			gen, done, err := c.privateOperations(ctx, r, probe, db)
			switch {
			case err == nil:
				return gen, done, nil
			case errors.Is(err, errEvidenceChanged) || errors.Is(err, errOperationLogReplaced):
				continue
			}
			return nil, nil, err
		}
		decision, reason := decideRefresh(baseKey, probe)
		if decision == reuseGeneration {
			if slot.current.Load() != base {
				// Discarded while this request probed (see acquireRuntime).
				continue
			}
			return base, func() {}, nil
		}
		if decision == coldBuild && purpose == acquireForStatus {
			if base != nil {
				return nil, nil, errStatusRebuild
			}
			return nil, nil, errStatusNoBuild
		}
		if decision == coldBuild && base != nil {
			if slot.retire(base) {
				c.logf("dashboard evidence cache rebuilt: operation log %s", reason)
			}
			continue
		}
		call := slot.begin(base)
		if call == nil {
			continue
		}
		build := operationBuildJob{probe: probe, db: db, published: true}
		if decision == appendRows {
			build.base = base
		}
		if !r.background.run(func(lifetime context.Context) {
			gen, err := c.buildOperations(lifetime, r, build)
			if err != nil && lifetime.Err() != nil {
				err = errReaderClosed
			}
			if errors.Is(err, errOperationRowUnreadable) {
				// The rows are append-only, so the unreadable row stays below
				// every later tail of this file and schema.
				slot.mu.Lock()
				slot.unreadable = &build.probe
				slot.mu.Unlock()
			}
			c.failClosed(&slot.block, build.probe, slot.discard, err)
			slot.finish(call, gen, err)
		}) {
			slot.finish(call, nil, errReaderClosed)
		}
		select {
		case <-call.done:
		case <-ctx.Done():
			return nil, nil, ctx.Err()
		}
		switch {
		case call.err == nil:
			return call.gen, func() {}, nil
		case errors.Is(call.err, errGenerationDiscarded) || errors.Is(call.err, errEvidenceChanged) || errors.Is(call.err, errOperationLogReplaced):
			continue
		}
		return nil, nil, call.err
	}
	return nil, nil, errors.New("operation log kept changing")
}

// privateOperations is privateRuntime for the Operation Log.
func (c *evidenceCache) privateOperations(ctx context.Context, r *Reader, probe sourceProbe, db *sql.DB) (*operationGeneration, func(), error) {
	release, err := acquireSlotOf(ctx, c.privateOperationSlot)
	if err != nil {
		return nil, nil, err
	}
	gen, err := c.buildOperations(ctx, r, operationBuildJob{probe: probe, db: db})
	if err != nil {
		release()
		c.failClosed(&c.operations.block, probe, nil, err)
		return nil, nil, err
	}
	return gen, release, nil
}

type operationBuildJob struct {
	base      *operationGeneration
	probe     sourceProbe
	db        *sql.DB
	published bool
}

// buildOperations folds the rows of the mode after the base (all of them for
// a cold build) up to the probed tail, and checks that the rows of every mode
// up to the tail are as many as the probe counted and that the tail row is
// the probed one. A panic is returned as a panicError.
func (c *evidenceCache) buildOperations(ctx context.Context, r *Reader, job operationBuildJob) (gen *operationGeneration, err error) {
	defer recoverPanic(&err)
	var builder *operationBuilder
	var lineage uint64
	after := evidenceTail{}
	var rows int64
	if job.base != nil {
		builder, lineage, after, rows = continueOperationBuilder(job.base, c.operationBudget), job.base.lineage, job.base.key.tail, job.base.key.rows
		c.operations.appendBuild.Add(1)
	} else {
		builder, lineage = newOperationBuilder(c.operationBudget), c.operations.nextLineage()
		if job.published {
			c.operations.coldBuilds.Add(1)
		}
	}
	target := job.probe.tail
	if target.exists && job.base == nil {
		release, err := c.acquireSlot(ctx)
		if err != nil {
			return nil, err
		}
		defer release()
	}
	lower := chainCursor{rows: 0}
	if after.exists {
		lower = chainCursor{seq: after.seq, rows: 1}
	}
	var tailRow [8]byte
	tailVisited, tailKey := false, ""
	visit := func(row operationRow) error {
		if c.hooks.ingest != nil {
			c.hooks.ingest("operations", row.sequence)
		}
		lower = chainCursor{seq: row.sequence, rows: lower.rows + 1}
		if row.sequence == target.seq {
			tailRow, tailVisited, tailKey = rowPrefix(operationRowDigest(row)), true, row.eventID
		}
		return builder.add(row)
	}
	for target.exists {
		if c.hooks.chunk != nil {
			if err := c.hooks.chunk(ctx, "operations"); err != nil {
				return nil, err
			}
		}
		count, err := readOperationRange(ctx, job.db, r.mode, lower.afterSequence(), target.seq, c.chunkRows, visit)
		if err != nil {
			return nil, operationReadError(ctx, r, job, err)
		}
		if err = ctx.Err(); err != nil {
			return nil, err
		}
		if count < c.chunkRows {
			break
		}
	}
	if target.exists {
		lowerBound := int64(math.MinInt64)
		if after.exists {
			lowerBound = after.seq
		}
		var added int64
		if err := job.db.QueryRowContext(ctx, `SELECT COUNT(*) FROM operation_log_events WHERE event_sequence>? AND event_sequence<=?`, lowerBound, target.seq).Scan(&added); err != nil {
			return nil, operationReadError(ctx, r, job, err)
		}
		rows += added
		if tailVisited {
			if tailKey != target.key {
				return nil, fmt.Errorf("%w: operation log tail row", errEvidenceChanged)
			}
		} else {
			// The rows of the mode were read up to the tail, so a tail row
			// that was not among them must be of another mode.
			key, fingerprint, found, err := operationRowFingerprint(r.mode)(ctx, job.db, target.seq)
			if err != nil {
				return nil, operationReadError(ctx, r, job, err)
			}
			if !found || key != target.key || fingerprint != otherModeFingerprint {
				return nil, fmt.Errorf("%w: operation log tail row", errEvidenceChanged)
			}
			tailRow = fingerprint
		}
	}
	want := job.probe.rows
	if job.base != nil {
		want = job.base.key.rows + job.probe.rowsAbove
	}
	if rows != want {
		return nil, fmt.Errorf("%w: operation log rows %d up to the tail, probe %d", errEvidenceChanged, rows, want)
	}
	if after, err := statIdentity(r.opLog.path); err != nil || !after.same(job.probe.identity) {
		return nil, errOperationLogReplaced
	}
	key := generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target, tailRow: tailRow, rows: rows}
	return builder.generation(key, c.operations.nextID(), lineage), nil
}

// operationReadError classifies a failed read of an Operation Log build: a
// canceled build, a file replaced meanwhile (the request opens the new one),
// or a log the full read could not have read either. A generation over its
// budget (returned by the fold) stays as it is.
func operationReadError(ctx context.Context, r *Reader, job operationBuildJob, err error) error {
	if ctxErr := ctx.Err(); ctxErr != nil {
		return ctxErr
	}
	var over overBudgetError
	if errors.As(err, &over) {
		return err
	}
	if after, statErr := statIdentity(r.opLog.path); statErr == nil && !after.same(job.probe.identity) {
		return errOperationLogReplaced
	}
	return fmt.Errorf("%w: %w", errOperationLogUnavailable, err)
}

// dayOperations is the Operation Log of a daily acquisition: the rows of its
// trading date by the trading_date column, with that date's warnings, read
// fresh by every request.
func (r *Reader) dayOperations(ctx context.Context, date string) operationRead {
	if r.opLog == nil {
		return operationRead{warnings: []string{}}
	}
	db, _, err := r.opLog.handle(ctx)
	if err != nil {
		return operationRead{warnings: []string{"operation_log_unavailable"}}
	}
	return readOperationEventsFrom(ctx, db, r.mode, date)
}

// currentIdentity checks that the Runtime path still names the file this
// Reader's handles opened. A replaced (or removed) file makes the Reader
// stale for good, and the first Reader to see it forgets the generations: a
// file restored at the path can get the old file's inode number, which the
// identity check alone would take for the old file. LazyReader then opens a
// new Reader.
func (r *Reader) currentIdentity() (fileIdentity, error) {
	if r.stale.Load() {
		return fileIdentity{}, errReaderReplaced
	}
	identity, err := statIdentity(r.runtimeDBPath)
	if err != nil || !identity.same(r.identity) {
		if r.stale.CompareAndSwap(false, true) && r.cache != nil {
			r.cache.forgetStores("runtime store replaced or removed")
		}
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

// forgetStores drops both generations and the Operation Log's unreadable
// marker, and stops any build in flight from publishing; a restore usually
// replaces both stores.
func (c *evidenceCache) forgetStores(reason string) {
	c.runtime.discard()
	c.forgetOperationLog()
	c.logf("dashboard evidence cache rebuilt: %s", reason)
}

// forgetOperationLog drops the Operation Log generation and its unreadable
// marker once the log's file is seen removed or replaced.
func (c *evidenceCache) forgetOperationLog() {
	slot := &c.operations
	slot.mu.Lock()
	defer slot.mu.Unlock()
	slot.epoch++
	slot.current.Store(nil)
	slot.unreadable = nil
}

// warm starts the cold builds in the background; LazyReader calls it when it
// opens the store, so after a restart the first history request finds the
// generations built, or being built, instead of starting the build itself.
// Without the append-only triggers it builds nothing.
func (r *Reader) warm() {
	warmed := make(chan struct{})
	r.warmed = warmed
	if !r.background.run(func(ctx context.Context) {
		defer close(warmed)
		_, _, done, err := r.cache.acquireRuntime(ctx, r, "", acquireForWarming)
		if err != nil {
			return
		}
		done()
		if _, _, done, err = r.cache.historyOperations(ctx, r, acquireForWarming); err == nil {
			done()
		}
	}) {
		close(warmed)
	}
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
// was), and a replaced file is reopened. A missing or replaced file also
// makes the cache forget the log's generation (see currentIdentity).
type operationLogSource struct {
	path     string
	forget   func()
	mu       sync.Mutex
	db       *sql.DB
	identity fileIdentity
	opened   bool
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
		s.forgetLocked()
		return nil, fileIdentity{}, ErrDatabaseUnavailable
	}
	if s.db != nil && s.identity.same(identity) {
		return s.db, identity, nil
	}
	if s.opened {
		s.forgetLocked()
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
	s.db, s.identity, s.opened = db, identity, true
	return db, identity, nil
}

func (s *operationLogSource) forgetLocked() {
	if s.forget != nil {
		s.forget()
	}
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
