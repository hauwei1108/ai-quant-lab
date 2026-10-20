package dashboard

import (
	"context"
	"fmt"
	"sync"
	"time"
)

// Revalidation re-reads the published Evidence one chunk at a time and
// compares every row with the generation's index (its sequence and content
// digest prefix, by position). An edited, removed or inserted row that the
// probe cannot see (the append-only triggers make it impossible, but a file
// rewritten underneath them would) is found within about rows/chunk + 1
// minutes of request activity, and the generation is discarded. A schema or
// trigger change is already found by every probe.
//
// For the Runtime chain the pass also re-runs the chain rules, so the
// integrity result itself is revalidated: the re-read must break at exactly
// the generation's first invalid row, and at the tail its cursor, validity and
// timestamp warning must equal the generation's.

type revalidationState struct {
	mu         sync.Mutex
	running    bool
	last       time.Time
	runtime    runtimeRevalidation
	operations operationRevalidation
	// passes counts completed full passes (tests).
	passes int
}

type runtimeRevalidation struct {
	lineage  uint64
	position int
	state    chainState
}

type operationRevalidation struct {
	lineage  uint64
	position int
	after    chainCursor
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
		c.discardRuntime(gen.lineage, mismatch)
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

// revalidateOperations checks the next chunk of the current Operation Log
// generation by position and row digest.
func (c *evidenceCache) revalidateOperations(ctx context.Context, r *Reader) {
	gen := c.operations.current.Load()
	if gen == nil || r.opLog == nil || len(gen.index) == 0 {
		return
	}
	db, identity, err := r.opLog.handle(ctx)
	if err != nil || !identity.same(gen.key.identity) {
		return
	}
	cursor := &c.reval.operations
	if cursor.lineage != gen.lineage || cursor.position > len(gen.index) {
		*cursor = operationRevalidation{lineage: gen.lineage}
	}
	after, position := cursor.after, cursor.position
	mismatch := ""
	count, err := readOperationRange(ctx, db, r.mode, after.afterSequence(), gen.key.tail.seq, c.revalidationRows, func(row operationRow) error {
		switch {
		case position >= len(gen.index) || gen.index[position].seq != row.sequence:
			mismatch = fmt.Sprintf("operation log row inserted or removed near sequence %d", row.sequence)
		case gen.index[position].row != rowPrefix(operationRowDigest(row)):
			mismatch = fmt.Sprintf("operation log row changed at sequence %d", row.sequence)
		}
		if mismatch != "" {
			return errStopRange
		}
		after = chainCursor{seq: row.sequence, rows: after.rows + 1}
		position++
		return nil
	})
	if mismatch == "" && err == nil && count < c.revalidationRows && position != len(gen.index) {
		mismatch = fmt.Sprintf("operation log rows missing after sequence %d", after.seq)
	}
	if mismatch != "" {
		*cursor = operationRevalidation{}
		c.discardOperations(gen.lineage, mismatch)
		return
	}
	if err != nil {
		return
	}
	if position == len(gen.index) {
		*cursor = operationRevalidation{lineage: gen.lineage}
		return
	}
	cursor.after, cursor.position = after, position
}

// discardRuntime drops the current Runtime generation if it still belongs to
// lineage (a rebuild since then has already replaced it).
func (c *evidenceCache) discardRuntime(lineage uint64, reason string) {
	slot := &c.runtime
	slot.mu.Lock()
	current := slot.current.Load()
	if current != nil && current.lineage == lineage {
		slot.epoch++
		slot.current.Store(nil)
	}
	slot.mu.Unlock()
	c.logf("dashboard evidence cache rebuilt: %s", reason)
}

func (c *evidenceCache) discardOperations(lineage uint64, reason string) {
	slot := &c.operations
	slot.mu.Lock()
	current := slot.current.Load()
	if current != nil && current.lineage == lineage {
		slot.epoch++
		slot.current.Store(nil)
	}
	slot.mu.Unlock()
	c.logf("dashboard evidence cache rebuilt: %s", reason)
}
