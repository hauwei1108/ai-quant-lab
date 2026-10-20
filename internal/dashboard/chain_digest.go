package dashboard

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math"
	"time"
)

// canonicalDigester computes the Runtime event digest that opsruntime writes
// into event_hash: SHA-256 of the canonical JSON object
//
//	{"created_at":…,"cycle_id":…,"event_id":…,"event_type":…,"payload_json":…,
//	 "previous_event_hash":…,"release_id":…,"schedule_id":…}
//
// with keys in that (sorted) order, no insignificant whitespace, HTML not
// escaped, and the nullable columns written as null when empty. It writes the
// bytes directly instead of building and sorting a map; every string value is
// still escaped by encoding/json itself, so the escaping rules (U+2028/U+2029,
// invalid UTF-8, control characters) cannot drift from the writer's. The
// result is fuzzed against the map-based encoding (chain_digest_test.go).
//
// A digester reuses its buffer, so it belongs to one goroutine.
type canonicalDigester struct {
	buffer  bytes.Buffer
	encoder *json.Encoder
}

func newCanonicalDigester() *canonicalDigester {
	digester := &canonicalDigester{}
	digester.encoder = json.NewEncoder(&digester.buffer)
	digester.encoder.SetEscapeHTML(false)
	return digester
}

// field writes prefix (the separator, the quoted key and the colon) and the
// value. A value of printable ASCII without a quote or backslash is one that
// encoding/json writes verbatim between quotes (with HTML escaping off), so it
// is copied; every other value goes through the encoder. Encoding a Go string
// cannot fail; Encode appends one newline, which is removed.
func (d *canonicalDigester) field(prefix, value string, nullable bool) {
	d.buffer.WriteString(prefix)
	if nullable && value == "" {
		d.buffer.WriteString("null")
		return
	}
	if jsonVerbatim(value) {
		d.buffer.WriteByte('"')
		d.buffer.WriteString(value)
		d.buffer.WriteByte('"')
		return
	}
	_ = d.encoder.Encode(value)
	d.buffer.Truncate(d.buffer.Len() - 1)
}

func jsonVerbatim(value string) bool {
	for index := 0; index < len(value); index++ {
		if character := value[index]; character < 0x20 || character > 0x7e || character == '"' || character == '\\' {
			return false
		}
	}
	return true
}

// sum returns the digest of event with previous as its previous_event_hash.
func (d *canonicalDigester) sum(event *runtimeEvent, previous string) [sha256.Size]byte {
	d.buffer.Reset()
	d.field(`{"created_at":`, event.createdRaw, false)
	d.field(`,"cycle_id":`, event.cycleID, true)
	d.field(`,"event_id":`, event.eventID, false)
	d.field(`,"event_type":`, event.eventType, false)
	d.field(`,"payload_json":`, event.payload, false)
	d.field(`,"previous_event_hash":`, previous, true)
	d.field(`,"release_id":`, event.releaseID, true)
	d.field(`,"schedule_id":`, event.scheduleID, true)
	d.buffer.WriteByte('}')
	return sha256.Sum256(d.buffer.Bytes())
}

// digestMatches reports whether event_hash is the lower-case hex of digest,
// as opsruntime writes it.
func digestMatches(digest [sha256.Size]byte, eventHash string) bool {
	var encoded [2 * sha256.Size]byte
	hex.Encode(encoded[:], digest[:])
	return string(encoded[:]) == eventHash
}

// chainCursor is the position a verification has reached: the last row's
// sequence and stored event_hash, and how many rows were read.
type chainCursor struct {
	seq  int64
	hash string
	rows int64
}

// afterSequence is the exclusive lower bound for reading the rows after the
// cursor. Before the first row it admits every sequence, so a row with a
// non-positive sequence is read (and rejected by the chain rules) exactly as
// the full read does.
func (c chainCursor) afterSequence() int64 {
	if c.rows == 0 {
		return math.MinInt64
	}
	return c.seq
}

// chainState is the result of verifying the rows from the start of the chain
// up to cursor. valid and firstInvalidSeq follow verifyRuntimeEventChain: the
// chain is valid while every row has a positive, increasing sequence, a
// non-zero created_at, a previous_event_hash equal to the preceding row's
// event_hash ("" for the first row) and an event_hash equal to its digest.
// After the first invalid row the cursor keeps advancing (so an appended tail
// can still be followed) but the state stays invalid.
type chainState struct {
	cursor           chainCursor
	valid            bool
	firstInvalidSeq  int64
	timestampInvalid bool
}

func newChainState() chainState { return chainState{valid: true} }

// add verifies one row on top of the state and returns the digest of the row's
// own content, computed with the row's stored previous_event_hash. While the
// chain is valid that is exactly the digest the chain rule compares (the link
// rule has just required previous_event_hash to equal the running hash); after
// a break it still fingerprints every column the projections read.
func (s *chainState) add(digester *canonicalDigester, event *runtimeEvent) [sha256.Size]byte {
	own := digester.sum(event, event.previousEventHash)
	if event.createdAt.IsZero() && !runtimeTimestampParses(event.createdRaw) {
		s.timestampInvalid = true
	}
	if s.valid && (event.sequence <= 0 || s.cursor.rows > 0 && event.sequence <= s.cursor.seq || event.createdAt.IsZero() || event.previousEventHash != s.cursor.hash || !digestMatches(own, event.eventHash)) {
		s.valid = false
		s.firstInvalidSeq = event.sequence
	}
	s.cursor = chainCursor{seq: event.sequence, hash: event.eventHash, rows: s.cursor.rows + 1}
	return own
}

// runtimeTimestampParses is the created_at rule of readRuntimeEvents. It only
// needs to run for a zero created_at: a parse failure always leaves it zero.
func runtimeTimestampParses(raw string) bool {
	_, err := time.Parse(time.RFC3339Nano, raw)
	return err == nil
}

// verifyFrom continues the verification in state with the rows next yields,
// in sequence order, until next reports no more rows. A context or read error
// returns err: the verification is then incomplete, never "invalid".
func verifyFrom(ctx context.Context, state chainState, digester *canonicalDigester, next func() (*runtimeEvent, bool, error)) (chainState, error) {
	for {
		if err := ctx.Err(); err != nil {
			return state, err
		}
		event, ok, err := next()
		if err != nil {
			return state, err
		}
		if !ok {
			return state, nil
		}
		state.add(digester, event)
	}
}

// verifyRuntimeEventChain verifies a whole chain read in sequence order. It
// reports false for an incomplete (canceled) verification; callers check ctx.
func verifyRuntimeEventChain(ctx context.Context, events []runtimeEvent) bool {
	position := 0
	state, err := verifyFrom(ctx, newChainState(), newCanonicalDigester(), func() (*runtimeEvent, bool, error) {
		if position == len(events) {
			return nil, false, nil
		}
		position++
		return &events[position-1], true, nil
	})
	return err == nil && state.valid
}

// rowPrefix is the part of a row digest kept in a generation's index.
func rowPrefix(digest [sha256.Size]byte) [8]byte {
	var prefix [8]byte
	copy(prefix[:], digest[:8])
	return prefix
}
