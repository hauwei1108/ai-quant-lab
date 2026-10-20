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
//     rebuilds it from the first row. Without both append-only triggers the
//     cache is bypassed and the request reads every row as before.
//   - A build reads in chunks on a second handle. It is published only when it
//     ran to completion, uncanceled, ended at exactly the probed tail and the
//     file was not replaced meanwhile; otherwise the previous generation stays
//     and the request fails as unavailable.
//   - Revalidation re-reads one chunk a minute and compares every row with the
//     generation's index, so a row changed underneath the triggers is found and
//     the generation rebuilt.
//
// A published generation is immutable: its slices are capped views of arrays
// only the single builder appends to, beyond every published length.

var (
	// errEvidenceCacheBypass sends a request to the uncached acquisition.
	errEvidenceCacheBypass = errors.New("dashboard evidence cache bypassed")
	errGenerationDiscarded = errors.New("dashboard evidence generation discarded during the build")
	errReaderClosed        = errors.New("dashboard reader closed")
	errReaderReplaced      = fmt.Errorf("%w: runtime store replaced", ErrDatabaseUnavailable)
)

const (
	evidenceChunkRows       = 5000
	revalidationChunkRows   = 20000
	revalidationInterval    = time.Minute
	evidenceAcquireAttempts = 8
)

type evidenceCache struct {
	slots chan struct{}
	log   io.Writer
	logMu sync.Mutex
	// chunkRows, revalidationRows and revalidationEvery are the constants
	// above; tests shrink them on their own instance.
	chunkRows         int
	revalidationRows  int
	revalidationEvery time.Duration
	runtime           runtimeCache
	operations        operationCache
	reval             revalidationState
	hooks             cacheHooks
}

// cacheHooks are test seams; production leaves them nil.
type cacheHooks struct {
	runtimeProbe func(*sourceProbe)
	chunk        func(ctx context.Context, kind string) error
}

func newEvidenceCache(slots chan struct{}, log io.Writer) *evidenceCache {
	return &evidenceCache{slots: slots, log: log, chunkRows: evidenceChunkRows, revalidationRows: revalidationChunkRows, revalidationEvery: revalidationInterval}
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
// since it began, runs publish under the lock, and wakes every waiter.
func (s *generationSlot[G]) finish(call *refreshCall[G], gen *G, err error, publish func()) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if err == nil && call.epoch != s.epoch {
		err = errGenerationDiscarded
	}
	if err == nil {
		if publish != nil {
			publish()
		}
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

// runtimeGeneration is the verified Runtime chain up to key.tail. Stage A keeps
// every row (with its projection prepared once) so the routes project from it
// with the per-request code.
type runtimeGeneration struct {
	key     generationKey
	id      uint64
	lineage uint64
	chain   chainState
	index   []indexEntry
	events  []runtimeEvent
}

// warnings are the Runtime acquisition warnings, as readRuntimeEvents reports
// them for the same rows.
func (g *runtimeGeneration) warnings() []string {
	warnings := []string{}
	if g.chain.timestampInvalid {
		warnings = append(warnings, "runtime_event_timestamp_invalid")
	}
	if !g.chain.valid {
		warnings = append(warnings, "runtime_event_chain_invalid")
	}
	return warnings
}

// runtimeBacking is the builder's full-capacity view of the arrays the
// published generations of one lineage share.
type runtimeBacking struct {
	lineage uint64
	events  []runtimeEvent
	index   []indexEntry
}

type runtimeCache struct {
	generationSlot[runtimeGeneration]
	backing     runtimeBacking // guarded by mu
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// acquireRuntime returns a generation that equals the store as this request's
// own probe saw it, and the mutable tables from that probe.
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
			return nil, probe.mutable, errEvidenceCacheBypass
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
		build := runtimeBuildJob{call: call, probe: probe.sourceProbe}
		if decision == appendRows {
			build.base = base
		}
		slot.mu.Lock()
		build.backing = slot.backing
		slot.mu.Unlock()
		if !r.background.run(func(lifetime context.Context) {
			gen, backing, err := c.buildRuntime(lifetime, r, build)
			slot.finish(call, gen, err, func() { slot.backing = backing })
		}) {
			slot.finish(call, nil, errReaderClosed, nil)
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
	call    *refreshCall[runtimeGeneration]
	base    *runtimeGeneration // nil for a cold build
	backing runtimeBacking
	probe   sourceProbe
}

// buildRuntime reads and verifies the rows after the base (all rows for a cold
// build) up to the probed tail. A cold build, or an append larger than one
// chunk, holds the Evidence slot for each chunk.
func (c *evidenceCache) buildRuntime(ctx context.Context, r *Reader, job runtimeBuildJob) (*runtimeGeneration, runtimeBacking, error) {
	state := newChainState()
	var events []runtimeEvent
	var index []indexEntry
	var lineage uint64
	if job.base != nil {
		n := len(job.base.events)
		if job.backing.lineage != job.base.lineage || len(job.backing.events) != n || len(job.backing.index) != n {
			return nil, runtimeBacking{}, errors.New("generation backing does not match its base")
		}
		state, lineage = job.base.chain, job.base.lineage
		events, index = job.backing.events[:n], job.backing.index[:n]
		c.runtime.appendBuild.Add(1)
	} else {
		lineage = c.runtime.nextLineage()
		events, index = make([]runtimeEvent, 0, 1024), make([]indexEntry, 0, 1024)
		c.runtime.coldBuilds.Add(1)
	}
	target := job.probe.tail
	digester := newCanonicalDigester()
	visit := func(event *runtimeEvent) error {
		own := state.add(digester, event)
		event.projection = prepareEventProjection(*event)
		events = append(events, *event)
		index = append(index, indexEntry{seq: event.sequence, row: rowPrefix(own)})
		return nil
	}
	for target.exists {
		if state.cursor.rows > 0 && state.cursor.seq >= target.seq {
			break
		}
		if c.hooks.chunk != nil {
			if err := c.hooks.chunk(ctx, "runtime"); err != nil {
				return nil, runtimeBacking{}, err
			}
		}
		release := func() {}
		if job.base == nil || state.cursor.rows == 0 || target.seq-state.cursor.seq > int64(c.chunkRows) {
			var err error
			if release, err = c.acquireSlot(ctx); err != nil {
				return nil, runtimeBacking{}, err
			}
		}
		count, err := readRuntimeRange(ctx, r.buildDB, state.cursor.afterSequence(), target.seq, c.chunkRows, visit)
		release()
		if err != nil {
			return nil, runtimeBacking{}, err
		}
		if err = ctx.Err(); err != nil {
			return nil, runtimeBacking{}, err
		}
		if count < c.chunkRows {
			break
		}
	}
	if (state.cursor.rows > 0) != target.exists || state.cursor.seq != target.seq || state.cursor.hash != target.key {
		return nil, runtimeBacking{}, errors.New("runtime rows did not end at the probed tail")
	}
	if after, err := statIdentity(r.runtimeDBPath); err != nil || !after.same(job.probe.identity) {
		return nil, runtimeBacking{}, errors.New("runtime store replaced during the build")
	}
	gen := &runtimeGeneration{
		key:     generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target},
		id:      c.runtime.nextID(),
		lineage: lineage,
		chain:   state,
		index:   index[:len(index):len(index)],
		events:  events[:len(events):len(events)],
	}
	return gen, runtimeBacking{lineage: lineage, events: events, index: index}, nil
}

// operationGeneration is the Operation Log of this Reader's mode up to the
// table tail, with the rows the full read accepts and the warnings it reports.
type operationGeneration struct {
	key     generationKey
	id      uint64
	lineage uint64
	index   []indexEntry
	events  []operationEvent
	warned  operationWarnings
}

// operationWarnings records which acquisition warnings the rows produced.
type operationWarnings struct {
	timestamp, details, mode, tradingDate bool
}

func (w *operationWarnings) add(code string) {
	switch code {
	case "operation_log_timestamp_invalid":
		w.timestamp = true
	case "operation_log_details_invalid":
		w.details = true
	case "operation_log_mode_mismatch":
		w.mode = true
	case "operation_log_trading_date_invalid":
		w.tradingDate = true
	}
}

func (w operationWarnings) list() []string {
	warnings := []string{}
	if w.timestamp {
		warnings = append(warnings, "operation_log_timestamp_invalid")
	}
	if w.details {
		warnings = append(warnings, "operation_log_details_invalid")
	}
	if w.mode {
		warnings = append(warnings, "operation_log_mode_mismatch")
	}
	if w.tradingDate {
		warnings = append(warnings, "operation_log_trading_date_invalid")
	}
	return warnings
}

type operationBacking struct {
	lineage uint64
	events  []operationEvent
	index   []indexEntry
}

type operationCache struct {
	generationSlot[operationGeneration]
	backing     operationBacking // guarded by mu
	unreadable  *sourceProbe     // guarded by mu: a file and schema with a row the full read cannot scan
	coldBuilds  atomic.Int64
	appendBuild atomic.Int64
}

// historyOperations is the Operation Log for a historical acquisition. Any
// failure of the cached path falls back to the full read on the same handle,
// so the log keeps its meaning: unreadable is unavailable, never empty.
func (c *evidenceCache) historyOperations(ctx context.Context, r *Reader) ([]operationEvent, bool, []string) {
	if r.opLog == nil {
		return nil, false, []string{}
	}
	db, identity, err := r.opLog.handle(ctx)
	if err != nil {
		return nil, false, []string{"operation_log_unavailable"}
	}
	gen, err := c.acquireOperations(ctx, r, db, identity)
	if err != nil {
		return readOperationEventsFrom(ctx, db, r.mode, "")
	}
	return gen.events, true, gen.warned.list()
}

func (c *evidenceCache) acquireOperations(ctx context.Context, r *Reader, db *sql.DB, identity fileIdentity) (*operationGeneration, error) {
	slot := &c.operations
	for attempt := 0; attempt < evidenceAcquireAttempts; attempt++ {
		if err := slot.waitIdle(ctx); err != nil {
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
		if !probe.appendOnly {
			if base != nil {
				slot.discard()
				c.logf("dashboard evidence cache bypassed: operation_log_events append-only triggers missing or changed")
			}
			return nil, errEvidenceCacheBypass
		}
		slot.mu.Lock()
		unreadable := slot.unreadable != nil && slot.unreadable.identity.same(probe.identity) && slot.unreadable.schemaVersion == probe.schemaVersion && slot.unreadable.triggers == probe.triggers
		slot.mu.Unlock()
		if unreadable {
			return nil, errEvidenceCacheBypass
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
		build := operationBuildJob{call: call, probe: probe, db: db}
		if decision == appendRows {
			build.base = base
		}
		slot.mu.Lock()
		build.backing = slot.backing
		slot.mu.Unlock()
		if !r.background.run(func(lifetime context.Context) {
			gen, backing, err := c.buildOperations(lifetime, r, build)
			if errors.Is(err, errOperationRowUnreadable) {
				// The rows are append-only, so the unreadable row stays below
				// every later tail of this file and schema.
				slot.mu.Lock()
				slot.unreadable = &build.probe
				slot.mu.Unlock()
			}
			slot.finish(call, gen, err, func() { slot.backing = backing })
		}) {
			slot.finish(call, nil, errReaderClosed, nil)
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
	call    *refreshCall[operationGeneration]
	base    *operationGeneration
	backing operationBacking
	probe   sourceProbe
	db      *sql.DB
}

func (c *evidenceCache) buildOperations(ctx context.Context, r *Reader, job operationBuildJob) (*operationGeneration, operationBacking, error) {
	var events []operationEvent
	var index []indexEntry
	var lineage uint64
	var warned operationWarnings
	after := evidenceTail{}
	if job.base != nil {
		n, m := len(job.base.index), len(job.base.events)
		if job.backing.lineage != job.base.lineage || len(job.backing.index) != n || len(job.backing.events) != m {
			return nil, operationBacking{}, errors.New("generation backing does not match its base")
		}
		lineage, warned, after = job.base.lineage, job.base.warned, job.base.key.tail
		events, index = job.backing.events[:m], job.backing.index[:n]
		c.operations.appendBuild.Add(1)
	} else {
		lineage = c.operations.nextLineage()
		events, index = make([]operationEvent, 0, 1024), make([]indexEntry, 0, 1024)
		c.operations.coldBuilds.Add(1)
	}
	target := job.probe.tail
	lower := chainCursor{rows: 0}
	if after.exists {
		lower = chainCursor{seq: after.seq, rows: 1}
	}
	visit := func(row operationRow) error {
		index = append(index, indexEntry{seq: row.sequence, row: rowPrefix(operationRowDigest(row))})
		event, warning, keep := row.classify()
		warned.add(warning)
		if keep {
			events = append(events, event)
		}
		lower = chainCursor{seq: row.sequence, rows: lower.rows + 1}
		return nil
	}
	for target.exists {
		if c.hooks.chunk != nil {
			if err := c.hooks.chunk(ctx, "operations"); err != nil {
				return nil, operationBacking{}, err
			}
		}
		release := func() {}
		if job.base == nil {
			var err error
			if release, err = c.acquireSlot(ctx); err != nil {
				return nil, operationBacking{}, err
			}
		}
		count, err := readOperationRange(ctx, job.db, r.mode, lower.afterSequence(), target.seq, c.chunkRows, visit)
		release()
		if err != nil {
			return nil, operationBacking{}, err
		}
		if err = ctx.Err(); err != nil {
			return nil, operationBacking{}, err
		}
		if count < c.chunkRows {
			break
		}
	}
	if after, err := statIdentity(r.opLog.path); err != nil || !after.same(job.probe.identity) {
		return nil, operationBacking{}, errors.New("operation log replaced during the build")
	}
	gen := &operationGeneration{
		key:     generationKey{identity: job.probe.identity, schemaVersion: job.probe.schemaVersion, triggers: job.probe.triggers, tail: target},
		id:      c.operations.nextID(),
		lineage: lineage,
		index:   index[:len(index):len(index)],
		events:  events[:len(events):len(events)],
		warned:  warned,
	}
	return gen, operationBacking{lineage: lineage, events: events, index: index}, nil
}

// cachedEvidenceParts acquires a request's Evidence from the cache. The daily
// Operation Log view keeps reading only its trading date's rows (selected by
// the trading_date column, with that date's warnings); the historical view
// uses the cached log.
func (r *Reader) cachedEvidenceParts(ctx context.Context, tradingDate string) (evidenceParts, error) {
	gen, mutable, err := r.cache.acquireRuntime(ctx, r, tradingDate)
	if err != nil {
		return evidenceParts{}, err
	}
	parts := evidenceParts{events: gen.events, chainValid: gen.chain.valid, runtimeWarnings: gen.warnings(), mutable: mutable, prepared: true}
	if tradingDate == "" {
		parts.operations, parts.operationAvailable, parts.operationWarnings = r.cache.historyOperations(ctx, r)
	} else {
		parts.operations, parts.operationAvailable, parts.operationWarnings = r.dayOperations(ctx, tradingDate)
	}
	return parts, nil
}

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

// replaced reports a cached Reader whose Runtime file is no longer the one at
// its path. An uncached Reader keeps its historical behavior.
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
