package dashboard

import (
	"context"
	"fmt"
	"sort"
	"sync"
	"time"
)

// Revalidation re-reads the published Evidence one chunk at a time and
// compares it with the generation. An edited, removed or inserted row that the
// probe cannot see (the append-only triggers make it impossible, but a file
// rewritten underneath them would) is found within about rows/chunk + 1
// minutes of request activity, and the generation is discarded. A schema or
// trigger change is already found by every probe.
//
// Runtime: every row is compared with the generation's index (its sequence
// and content digest prefix, by position), and the pass re-runs the chain
// rules, so the integrity result itself is revalidated: the re-read must break
// at exactly the generation's first invalid row, and at the tail its cursor,
// validity and timestamp warning must equal the generation's.
//
// Operation Log: the generation keeps no row index; each trading_date group
// is re-read through idx_operation_log_day and its row count and chained
// digest compared, a chunk of groups at a time, and a pass ends by comparing
// the mode's row count up to the tail, which also finds a row added under a
// trading date the generation does not have.

type revalidationState struct {
	mu         sync.Mutex
	running    bool
	last       time.Time
	runtime    runtimeRevalidation
	operations operationRevalidation
	// passes and operationPasses count completed full passes (tests).
	passes          int
	operationPasses int
}

type runtimeRevalidation struct {
	lineage  uint64
	position int
	state    chainState
}

type operationRevalidation struct {
	lineage  uint64
	groups   []string
	position int
}

// maybeRevalidate starts one revalidation chunk when the injected clock shows
// at least revalidationEvery since the last one and none is running. It never
// blocks the request: the chunk runs in the background on this Reader's build
// handles and takes the Evidence slot like a build.
func (c *evidenceCache) maybeRevalidate(r *Reader) {
	now := r.now()
	c.reval.mu.Lock()
	if c.reval.running {
		c.reval.mu.Unlock()
		return
	}
	if c.reval.last.IsZero() {
		c.reval.last = now
		c.reval.mu.Unlock()
		return
	}
	if now.Sub(c.reval.last) < c.revalidationEvery {
		c.reval.mu.Unlock()
		return
	}
	c.reval.running, c.reval.last = true, now
	c.reval.mu.Unlock()
	done := func() {
		c.reval.mu.Lock()
		c.reval.running = false
		c.reval.mu.Unlock()
	}
	if !r.background.run(func(ctx context.Context) {
		defer done()
		release, err := c.acquireSlot(ctx)
		if err != nil {
			return
		}
		defer release()
		c.revalidateRuntime(ctx, r)
		c.revalidateOperations(ctx, r)
	}) {
		done()
	}
}

// revalidateRuntime checks the next chunk of the current Runtime generation.
// The caller holds the Evidence slot. A read error leaves the cursor in place.
func (c *evidenceCache) revalidateRuntime(ctx context.Context, r *Reader) {
	gen := c.runtime.current.Load()
	if gen == nil || len(gen.index) == 0 {
		return
	}
	cursor := &c.reval.runtime
	if cursor.lineage != gen.lineage || cursor.position > len(gen.index) {
		*cursor = runtimeRevalidation{lineage: gen.lineage, state: newChainState()}
	}
	state, position := cursor.state, cursor.position
	digester := newCanonicalDigester()
	mismatch := ""
	count, err := readRuntimeRange(ctx, r.buildDB, state.cursor.afterSequence(), gen.key.tail.seq, c.revalidationRows, func(event *runtimeEvent) error {
		wasValid := state.valid
		own := state.add(digester, event)
		switch {
		case position >= len(gen.index) || gen.index[position].seq != event.sequence:
			mismatch = fmt.Sprintf("runtime row inserted or removed near sequence %d", event.sequence)
		case gen.index[position].row != rowPrefix(own):
			mismatch = fmt.Sprintf("runtime row changed at sequence %d", event.sequence)
		case wasValid && !state.valid && (gen.chain.valid || gen.chain.firstInvalidSeq != event.sequence):
			mismatch = fmt.Sprintf("runtime chain breaks at sequence %d", event.sequence)
		case state.valid && !gen.chain.valid && gen.chain.firstInvalidSeq == event.sequence:
			mismatch = fmt.Sprintf("runtime chain no longer breaks at sequence %d", event.sequence)
		}
		if mismatch != "" {
			return errStopRange
		}
		position++
		return nil
	})
	if mismatch == "" && err == nil {
		switch {
		case count < c.revalidationRows && position != len(gen.index):
			mismatch = fmt.Sprintf("runtime rows missing after sequence %d", state.cursor.seq)
		case position == len(gen.index) && (state.cursor != gen.chain.cursor || state.valid != gen.chain.valid || state.timestampInvalid != gen.chain.timestampInvalid):
			mismatch = "runtime chain differs at the tail"
		}
	}
	if mismatch != "" {
		*cursor = runtimeRevalidation{}
		c.discardRuntime(gen, mismatch)
		return
	}
	if err != nil {
		return
	}
	if position == len(gen.index) {
		*cursor = runtimeRevalidation{lineage: gen.lineage, state: newChainState()}
		c.reval.mu.Lock()
		c.reval.passes++
		c.reval.mu.Unlock()
		return
	}
	cursor.state, cursor.position = state, position
}

// revalidateOperations checks the next chunk of trading_date groups of the
// current Operation Log generation.
func (c *evidenceCache) revalidateOperations(ctx context.Context, r *Reader) {
	gen := c.operations.current.Load()
	if gen == nil || r.opLog == nil {
		return
	}
	db, identity, err := r.opLog.handle(ctx)
	if err != nil || !identity.same(gen.key.identity) {
		return
	}
	cursor := &c.reval.operations
	if cursor.lineage != gen.lineage || cursor.groups == nil {
		groups := make([]string, 0, len(gen.groups))
		for group := range gen.groups {
			groups = append(groups, group)
		}
		sort.Strings(groups)
		*cursor = operationRevalidation{lineage: gen.lineage, groups: groups}
	}
	mismatch := ""
	checked := 0
	for cursor.position < len(cursor.groups) && checked < c.revalidationOperationRows {
		name := cursor.groups[cursor.position]
		group := gen.groups[name]
		rows, digest, err := operationGroupDigest(ctx, db, r.mode, name, gen.key.tail.seq)
		if err != nil {
			return
		}
		if rows != group.rows || digest != group.digest {
			mismatch = fmt.Sprintf("operation log rows of trading date %q changed", name)
			break
		}
		checked += rows
		cursor.position++
	}
	if mismatch == "" && cursor.position == len(cursor.groups) {
		var total int64
		if err := db.QueryRowContext(ctx, `SELECT COUNT(1) FROM operation_log_events WHERE mode=? AND event_sequence<=?`, string(r.mode), gen.key.tail.seq).Scan(&total); err != nil {
			return
		}
		if total != gen.rows {
			mismatch = fmt.Sprintf("operation log has %d rows up to its tail, generation %d", total, gen.rows)
		} else {
			*cursor = operationRevalidation{}
			c.reval.mu.Lock()
			c.reval.operationPasses++
			c.reval.mu.Unlock()
			return
		}
	}
	if mismatch != "" {
		*cursor = operationRevalidation{}
		c.discardOperations(gen, mismatch)
	}
}

// operationGroupDigest re-reads one trading_date group up to upTo.
func operationGroupDigest(ctx context.Context, db queryer, mode Mode, tradingDate string, upTo int64) (int, [8]byte, error) {
	var digest [8]byte
	rows, err := db.QueryContext(ctx, `SELECT `+operationEventColumns+` FROM operation_log_events WHERE mode=? AND trading_date=? AND event_sequence<=? ORDER BY event_sequence`, string(mode), tradingDate, upTo)
	if err != nil {
		return 0, digest, err
	}
	defer rows.Close()
	count := 0
	for rows.Next() {
		row, err := scanOperationRow(rows)
		if err != nil {
			return 0, digest, err
		}
		digest = chainGroupDigest(digest, operationRowDigest(row))
		count++
	}
	return count, digest, rows.Err()
}

// discardRuntime drops the current Runtime generation if it belongs to gen's
// lineage (a rebuild since then has already replaced it; a private
// generation has a lineage of its own).
func (c *evidenceCache) discardRuntime(gen *runtimeGeneration, reason string) {
	slot := &c.runtime
	slot.mu.Lock()
	if current := slot.current.Load(); current != nil && current.lineage == gen.lineage {
		slot.epoch++
		slot.current.Store(nil)
	}
	slot.mu.Unlock()
	c.logf("dashboard evidence cache rebuilt: %s", reason)
}

func (c *evidenceCache) discardOperations(gen *operationGeneration, reason string) {
	if gen == nil {
		return
	}
	slot := &c.operations
	slot.mu.Lock()
	if current := slot.current.Load(); current != nil && current.lineage == gen.lineage {
		slot.epoch++
		slot.current.Store(nil)
	}
	slot.mu.Unlock()
	c.logf("dashboard evidence cache rebuilt: %s", reason)
}
