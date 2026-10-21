package dashboard

import (
	"context"
	"crypto/sha256"
	"fmt"
	"math/rand/v2"
	"strings"
	"testing"
	"time"
)

// eventDigest is the map-based digest the Dashboard verified production chains
// with before canonicalDigester. It stays as the oracle the streaming digest
// is fuzzed against, and as the fixtures' writer.
func eventDigest(event runtimeEvent, previous string) string {
	value := map[string]any{
		"event_id": event.eventID, "event_type": event.eventType,
		"release_id": nullableString(event.releaseID), "cycle_id": nullableString(event.cycleID),
		"schedule_id": nullableString(event.scheduleID), "payload_json": event.payload,
		"previous_event_hash": nullableString(previous), "created_at": event.createdRaw,
	}
	encoded := encodeJSONWithoutHTML(value)
	sum := sha256.Sum256(encoded)
	return fmt.Sprintf("%x", sum[:])
}

func FuzzCanonicalEventDigest(f *testing.F) {
	seeds := []string{
		"", "plain", `<>&`, "\u2028\u2029", "\xff\xfe invalid \xc3\x28", "\b\f\n\r\t", "\x00\x01\x1f\x7f", `"quoted" \ back\\slash`,
		`{"nested":"<script>&amp;</script>","n":1}`, "\u65e5\u672c \U0001f389", strings.Repeat("x", 64*1024), "e\u0301", "\xed\xa0\x80 surrogate",
	}
	for index, seed := range seeds {
		other := seeds[(index+3)%len(seeds)]
		f.Add(seed, other, "2026-10-20T09:00:00.123456789+08:00", "", "paper.portfolio_ledger", "")
		f.Add(other, "", seed, seed, "", seed)
	}
	digester := newCanonicalDigester()
	f.Fuzz(func(t *testing.T, payload, cycleID, createdRaw, releaseID, eventType, previous string) {
		event := runtimeEvent{eventID: "event-" + cycleID, eventType: eventType, releaseID: releaseID, cycleID: cycleID, scheduleID: previous + releaseID, payload: payload, createdRaw: createdRaw}
		want := eventDigest(event, previous)
		got := digester.sum(&event, previous)
		if !digestMatches(got, want) {
			t.Fatalf("streaming digest differs from the map encoding for %+v previous=%q", event, previous)
		}
	})
}

// chainFixture builds a valid chain of n rows.
func chainFixture(rng *rand.Rand, n int) []runtimeEvent {
	events := make([]runtimeEvent, 0, n)
	previous := ""
	sequence := int64(0)
	at := time.Date(2026, 10, 20, 8, 45, 0, 0, taipei)
	for index := 0; index < n; index++ {
		sequence += 1 + int64(rng.IntN(3))
		at = at.Add(time.Duration(rng.IntN(90)) * time.Second)
		event := runtimeEvent{sequence: sequence, eventID: fmt.Sprintf("event-%d", index), eventType: []string{"paper.portfolio_ledger", "schedule.heartbeat", "paper.agent_session.state"}[rng.IntN(3)], cycleID: fmt.Sprintf("agent-paper-202610%02d", 20+rng.IntN(3)), payload: fmt.Sprintf(`{"value":%d,"text":"<%d>&"}`, rng.IntN(1000), index), previousEventHash: previous, createdAt: at, createdRaw: at.Format(time.RFC3339Nano)}
		if rng.IntN(5) == 0 {
			event.cycleID = ""
		}
		event.eventHash = eventDigest(event, previous)
		previous = event.eventHash
		events = append(events, event)
	}
	return events
}

// breakChain applies one random defect to events at a random row.
func breakChain(rng *rand.Rand, events []runtimeEvent) string {
	if len(events) == 0 {
		return "none"
	}
	at := rng.IntN(len(events))
	switch rng.IntN(7) {
	case 0:
		events[at].previousEventHash = strings.Repeat("0", 64)
		return "previous"
	case 1:
		events[at].eventHash = strings.Repeat("f", 64)
		return "hash"
	case 2:
		events[at].payload += " "
		return "payload"
	case 3:
		events[at].createdRaw = "not-a-time"
		events[at].createdAt = time.Time{}
		return "created_at"
	case 4:
		if at > 0 {
			events[at].sequence = events[at-1].sequence
			return "sequence"
		}
		events[at].sequence = 0
		return "sequence-zero"
	case 5:
		events[at].createdRaw = "0001-01-01T00:00:00Z"
		events[at].createdAt = time.Time{}
		return "zero-time"
	default:
		return "none"
	}
}

// TestVerifyFromMatchesFullChainAtEverySplit: verifying a prefix and then the
// rest from the prefix's state gives exactly the full verification, for valid
// chains and chains broken in each way the rules reject.
func TestVerifyFromMatchesFullChainAtEverySplit(t *testing.T) {
	ctx := context.Background()
	digester := newCanonicalDigester()
	feed := func(events []runtimeEvent) func() (*runtimeEvent, bool, error) {
		position := 0
		return func() (*runtimeEvent, bool, error) {
			if position == len(events) {
				return nil, false, nil
			}
			position++
			return &events[position-1], true, nil
		}
	}
	defects := map[string]int{}
	for seed := uint64(1); seed <= 120; seed++ {
		rng := rand.New(rand.NewPCG(seed, 7))
		events := chainFixture(rng, 1+rng.IntN(40))
		defect := breakChain(rng, events)
		defects[defect]++
		full, err := verifyFrom(ctx, newChainState(), digester, feed(events))
		if err != nil {
			t.Fatal(err)
		}
		if full.valid != verifyRuntimeEventChain(ctx, events) {
			t.Fatalf("seed %d: verifyFrom and verifyRuntimeEventChain disagree", seed)
		}
		if want := referenceChainValid(events); full.valid != want {
			t.Fatalf("seed %d (%s): valid=%v, reference rules say %v", seed, defect, full.valid, want)
		}
		for split := 0; split <= len(events); split++ {
			head, err := verifyFrom(ctx, newChainState(), digester, feed(events[:split]))
			if err != nil {
				t.Fatal(err)
			}
			whole, err := verifyFrom(ctx, head, digester, feed(events[split:]))
			if err != nil {
				t.Fatal(err)
			}
			if whole != full {
				t.Fatalf("seed %d (%s) split %d: %+v, full %+v", seed, defect, split, whole, full)
			}
		}
	}
	for _, defect := range []string{"previous", "hash", "payload", "created_at", "sequence", "zero-time", "none"} {
		if defects[defect] == 0 {
			t.Fatalf("generator never produced defect %s: %v", defect, defects)
		}
	}
}

// referenceChainValid is the pre-cache verifyRuntimeEventChain, verbatim
// except for the digest function name.
func referenceChainValid(events []runtimeEvent) bool {
	previous := ""
	for index, event := range events {
		if event.sequence <= 0 || index > 0 && event.sequence <= events[index-1].sequence || event.createdAt.IsZero() || event.previousEventHash != previous {
			return false
		}
		if eventDigest(event, previous) != event.eventHash {
			return false
		}
		previous = event.eventHash
	}
	return true
}

func TestVerifyFromCancelledIsIncompleteNotInvalid(t *testing.T) {
	events := chainFixture(rand.New(rand.NewPCG(3, 3)), 20)
	ctx, cancel := context.WithCancel(context.Background())
	position := 0
	state, err := verifyFrom(ctx, newChainState(), newCanonicalDigester(), func() (*runtimeEvent, bool, error) {
		if position == 5 {
			cancel()
		}
		position++
		return &events[position-1], true, nil
	})
	if err == nil {
		t.Fatal("a canceled verification reported completion")
	}
	if !state.valid || state.cursor.rows != 6 {
		t.Fatalf("a canceled verification must stay valid at its last verified row: %+v", state)
	}
	readErr := fmt.Errorf("read failed")
	_, err = verifyFrom(context.Background(), newChainState(), newCanonicalDigester(), func() (*runtimeEvent, bool, error) { return nil, false, readErr })
	if err != readErr {
		t.Fatalf("a read error must be returned, not judged: %v", err)
	}
}

func BenchmarkCanonicalEventDigest(b *testing.B) {
	events := chainFixture(rand.New(rand.NewPCG(1, 1)), 64)
	for index := range events {
		events[index].payload = strings.Repeat(`{"ledger":{"revision":12,"state":{"positions":[]}},"reason":"verified_account_snapshot"}`, 12)
	}
	b.Run("streaming", func(b *testing.B) {
		digester := newCanonicalDigester()
		b.ReportAllocs()
		for i := 0; i < b.N; i++ {
			event := &events[i%len(events)]
			_ = digester.sum(event, event.previousEventHash)
		}
	})
	b.Run("map", func(b *testing.B) {
		b.ReportAllocs()
		for i := 0; i < b.N; i++ {
			event := events[i%len(events)]
			_ = eventDigest(event, event.previousEventHash)
		}
	})
}
