package dashboard

import (
	"context"
	"fmt"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func chainedEvents(count int) []runtimeEvent {
	at := time.Date(2026, 10, 21, 9, 0, 0, 0, taipei)
	events := make([]runtimeEvent, 0, count)
	previous := ""
	for index := 1; index <= count; index++ {
		created := at.Add(time.Duration(index) * time.Minute)
		event := runtimeEvent{sequence: int64(index), eventID: fmt.Sprintf("event-%d", index), eventType: "test.event", payload: fmt.Sprintf(`{"n":%d}`, index), previousEventHash: previous, createdAt: created, createdRaw: created.Format(time.RFC3339Nano)}
		event.eventHash = eventDigest(event, previous)
		previous = event.eventHash
		events = append(events, event)
	}
	return events
}

func TestVerifyRuntimeEventChainFromTrustedPrefix(t *testing.T) {
	ctx := context.Background()
	events := chainedEvents(4)
	valid, tail := verifyRuntimeEventChainFrom(ctx, events, verifiedPrefix{})
	if !valid || tail.sequence != 4 || tail.hash != events[3].eventHash {
		t.Fatalf("full verification: valid=%v tail=%+v", valid, tail)
	}
	trusted := verifiedPrefix{sequence: 2, hash: events[1].eventHash, strict: true}
	if valid, tail = verifyRuntimeEventChainFrom(ctx, events, trusted); !valid || tail.sequence != 4 {
		t.Fatalf("verification after a correct mark: valid=%v tail=%+v", valid, tail)
	}
	if valid, _ = verifyRuntimeEventChainFrom(ctx, events, verifiedPrefix{sequence: 2, hash: strings.Repeat("f", 64), strict: true}); valid {
		t.Fatal("a mark whose row carries another hash must invalidate the chain")
	}
	if valid, _ = verifyRuntimeEventChainFrom(ctx, events, verifiedPrefix{sequence: 9, hash: strings.Repeat("f", 64), strict: true}); valid {
		t.Fatal("a strict mark beyond the rows must invalidate the chain")
	}
	if valid, tail = verifyRuntimeEventChainFrom(ctx, events, verifiedPrefix{sequence: 9, hash: strings.Repeat("f", 64)}); !valid || tail.sequence != 4 {
		t.Fatalf("an advisory prefix beyond the rows must fall back to a full verification: valid=%v tail=%+v", valid, tail)
	}

	tamperedTail := chainedEvents(4)
	tamperedTail[3].payload = `{"n":"tampered"}`
	if valid, _ = verifyRuntimeEventChainFrom(ctx, tamperedTail, trusted); valid {
		t.Fatal("a tampered row after the mark must be detected")
	}

	tamperedPrefix := chainedEvents(4)
	tamperedPrefix[0].payload = `{"n":"tampered"}`
	if valid, _ = verifyRuntimeEventChainFrom(ctx, tamperedPrefix, verifiedPrefix{}); valid {
		t.Fatal("a full verification must detect the tampered prefix")
	}
	if valid, _ = verifyRuntimeEventChainFrom(ctx, tamperedPrefix, trusted); !valid {
		t.Fatal("rows before the mark are trusted by design; the Runtime's daily full verification covers them")
	}

	reordered := chainedEvents(3)
	reordered[1].sequence = 1
	if valid, _ = verifyRuntimeEventChainFrom(ctx, reordered, trusted); valid {
		t.Fatal("sequence order is checked for every row, trusted or not")
	}
}

func TestReaderTrustsTheRuntimeMarkAndFailsClosedWhenItDrifts(t *testing.T) {
	ctx := context.Background()
	path := newCanonicalRuntimeDB(t)
	insertRuntimeAuditRecords(t, path, validAuditRecords(t))
	reader, err := Open(ctx, Config{Mode: ModePaper, RuntimeDBPath: path})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	if prefix := reader.trustedPrefix(ctx); prefix.sequence != 0 {
		t.Fatalf("a store without a mark starts with a full verification: %+v", prefix)
	}
	snapshot, err := reader.loadEvidence(ctx, "")
	if err != nil || !snapshot.runtimeChainValid {
		t.Fatalf("snapshot=%+v err=%v", snapshot.warnings, err)
	}
	remembered := reader.trustedPrefix(ctx)
	if remembered.sequence == 0 || remembered.strict {
		t.Fatalf("the Reader must remember its own verified tail: %+v", remembered)
	}
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: path})
	if err != nil {
		t.Fatal(err)
	}
	if _, err = store.Recover(ctx); err != nil {
		t.Fatal(err)
	}
	if err = store.Close(); err != nil {
		t.Fatal(err)
	}
	marked := reader.trustedPrefix(ctx)
	if !marked.strict || marked.sequence != remembered.sequence || marked.hash != remembered.hash {
		t.Fatalf("the Runtime mark must be preferred: %+v vs %+v", marked, remembered)
	}
	if snapshot, err = reader.loadEvidence(ctx, ""); err != nil || !snapshot.runtimeChainValid {
		t.Fatalf("verification from the mark failed: %v %v", snapshot.warnings, err)
	}
	drifted := fmt.Sprintf(`{"schema_version":1,"event_sequence":%d,"event_hash":"%s","event_count":1,"verified_at":"2026-10-21T00:00:00Z"}`, marked.sequence, strings.Repeat("f", 64))
	if err = os.WriteFile(opsruntime.ChainMarkPath(path), []byte(drifted), 0o644); err != nil {
		t.Fatal(err)
	}
	snapshot, err = reader.loadEvidence(ctx, "")
	if err != nil || snapshot.runtimeChainValid || !contains(snapshot.warnings, "runtime_event_chain_invalid") {
		t.Fatalf("a drifted Runtime mark must be reported as an invalid chain: valid=%v warnings=%v err=%v", snapshot.runtimeChainValid, snapshot.warnings, err)
	}
	// The Runtime's record of a failed full verification is honoured as is.
	if err = opsruntime.InvalidateChainMark(path, "daily integrity_check failed"); err != nil {
		t.Fatal(err)
	}
	if prefix := reader.trustedPrefix(ctx); !prefix.invalid || !prefix.strict {
		t.Fatalf("an invalid Runtime record must be honoured: %+v", prefix)
	}
	snapshot, err = reader.loadEvidence(ctx, "")
	if err != nil || snapshot.runtimeChainValid || !contains(snapshot.warnings, "runtime_event_chain_invalid") {
		t.Fatalf("an invalid Runtime record must be reported as an invalid chain: valid=%v warnings=%v err=%v", snapshot.runtimeChainValid, snapshot.warnings, err)
	}
	// A record damaged on disk is still a record; the reader's own memory of a
	// verified prefix never bypasses it.
	if err = os.WriteFile(opsruntime.ChainInvalidPath(path), []byte("not json"), 0o644); err != nil {
		t.Fatal(err)
	}
	if prefix := reader.trustedPrefix(ctx); !prefix.invalid {
		t.Fatalf("a malformed Runtime record must still read as invalid: %+v", prefix)
	}
}
