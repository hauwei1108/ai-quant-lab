package dashboard

import (
	"context"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"reflect"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// replayHistory writes a Portfolio history through the production writer
// that uses every ledger reason: an abandoned and a cancelled intent, a day
// round trip, a multi-day short closed by its protective stop, the trend
// reset that follows it, a reopened multi-day lot and end-of-day markers.
func replayHistory(t *testing.T) (*ledgerWriter, []ledgerRow) {
	t.Helper()
	w := newLedgerWriter(t)
	rows := []ledgerRow{}
	add := func(more ...ledgerRow) { rows = append(rows, more...) }
	at := func(day, hour, minute int) time.Time { return time.Date(2026, 9, day, hour, minute, 0, 0, taipei) }
	c15, c16, c17, c18 := fixtureCycle("2026-09-15"), fixtureCycle("2026-09-16"), fixtureCycle("2026-09-17"), fixtureCycle("2026-09-18")
	add(w.initial(c15, at(15, 8, 40)))
	add(w.snapshot(c15, at(15, 8, 45), 0))
	add(w.intentOpen(c15, lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23000}, at(15, 8, 46))...)
	add(w.cancel(c15, at(15, 8, 46).Add(20*time.Second), true))
	opened, day := w.open(c15, lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23010}, at(15, 8, 48))
	add(opened...)
	add(w.snapshot(c15, at(15, 10, 0), 120))
	add(w.close(c15, day, 23060, at(15, 13, 40), "session_end")...)
	add(w.completed(c15, "2026-09-15", at(15, 13, 46)))
	opened, multi := w.open(c16, lotSpec{lane: multidaypaper.MultiDayLane, side: multidaypaper.Short, entry: 23100}, at(16, 9, 0))
	add(opened...)
	add(w.completed(c16, "2026-09-16", at(16, 13, 46)))
	add(w.close(c17, multi, 23140, at(17, 9, 30), "protective_stop")...)
	add(w.must(opsruntime.PortfolioLedgerUpdate{CycleID: c17, Reason: "completed_trend_reset", At: at(17, 9, 40), ResetStrategyID: "tmf-portfolio-multi_day", ResetStrategyVersion: "1.0.0", ResetObservedAt: at(17, 9, 39)}))
	add(w.completed(c17, "2026-09-17", at(17, 13, 46)))
	opened, _ = w.open(c18, lotSpec{lane: multidaypaper.MultiDayLane, side: multidaypaper.Long, entry: 23000}, at(18, 9, 0))
	add(opened...)
	add(w.intentOpen(c18, lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 23020}, at(18, 10, 0))...)
	add(w.cancel(c18, at(18, 10, 1), false))
	add(w.completed(c18, "2026-09-18", at(18, 13, 46)))
	return w, rows
}

func ledgerEvents(rows []ledgerRow) []runtimeEvent {
	events := make([]runtimeEvent, 0, len(rows))
	for index, row := range rows {
		event := row.event(fmt.Sprintf("replay-%03d", index+1))
		event.sequence = int64(index + 1)
		events = append(events, event)
	}
	return events
}

func foldEvents(events []runtimeEvent) *ledgerFold {
	builder := newLedgerFoldBuilder(nil, nextBuilderStamp())
	for index := range events {
		if events[index].eventType != portfolioLedgerEventType {
			continue
		}
		payload, decoded := decodePortfolioLedgerPayload(&events[index])
		builder.add(&events[index], payload, decoded)
	}
	return builder.publish()
}

func reasonOf(t *testing.T, event runtimeEvent) string {
	t.Helper()
	var payload struct {
		Reason string `json:"reason"`
	}
	if err := json.Unmarshal([]byte(event.payload), &payload); err != nil {
		t.Fatal(err)
	}
	return payload.Reason
}

// TestLedgerReplayTrustsEveryProductionReason is the parity test: every row
// the production writer records, for every reason, replays to the state it
// recorded.
func TestLedgerReplayTrustsEveryProductionReason(t *testing.T) {
	w, rows := replayHistory(t)
	events := ledgerEvents(rows)
	fold := foldEvents(events)
	if fold.cut != nil {
		t.Fatalf("a production row failed replay at %d (%s): %s", fold.cut.seq, reasonOf(t, events[fold.cut.seq-1]), fold.cut.reason)
	}
	seen := map[string]bool{}
	for _, event := range events {
		seen[reasonOf(t, event)] = true
	}
	for reason := range ledgerReasons {
		if !seen[reason] {
			t.Fatalf("the history lacks %s", reason)
		}
	}
	if fold.trustedRows != int64(len(events)) || fold.latest.revision != w.ledger.Revision || fold.rev1 == nil || fold.rev1.cycleDay != "2026-09-15" {
		t.Fatalf("fold=%+v latest=%+v", fold, fold.latest)
	}
	if len(fold.trips) != 2 || fold.trips[0].exitDay != "2026-09-15" || fold.trips[1].exitDay != "2026-09-17" || fold.trips[1].lot.Risk.Side != multidaypaper.Short {
		t.Fatalf("trips=%+v", fold.trips)
	}
	want := w.ledger.State.RealizedPNLTWD
	got := fold.rev1.realized
	for _, trip := range fold.trips {
		got += trip.realized - trip.fee
	}
	if diff := got - want; diff > 1e-6 || diff < -1e-6 {
		t.Fatalf("trips sum %v, ledger realized %v", got, want)
	}
	for _, date := range []string{"2026-09-15", "2026-09-16", "2026-09-17", "2026-09-18"} {
		if _, found := fold.markers[date]; !found {
			t.Fatalf("marker %s missing", date)
		}
	}
	if len(fold.opens) != 1 || fold.latestSnapshot == nil {
		t.Fatalf("opens=%+v snapshot=%+v", fold.opens, fold.latestSnapshot)
	}
}

// TestLedgerReplayRejectsForgedRows: each forged row fails at its own
// sequence, and every earlier row stays trusted.
func TestLedgerReplayRejectsForgedRows(t *testing.T) {
	_, rows := replayHistory(t)
	base := ledgerEvents(rows)
	index := func(reason string, nth int) int {
		count := 0
		for position, event := range base {
			if reasonOf(t, event) == reason {
				if count == nth {
					return position
				}
				count++
			}
		}
		t.Fatalf("no %s #%d", reason, nth)
		return -1
	}
	forgePayload := func(position int, change func(map[string]any)) []runtimeEvent {
		events := append([]runtimeEvent(nil), base...)
		var payload map[string]any
		if err := json.Unmarshal([]byte(events[position].payload), &payload); err != nil {
			t.Fatal(err)
		}
		change(payload)
		events[position].payload = string(encodeJSONWithoutHTML(payload))
		return events
	}
	state := func(payload map[string]any) map[string]any {
		return payload["ledger"].(map[string]any)["state"].(map[string]any)
	}
	snapshot := index("verified_account_snapshot", 2)
	closeRow := index("confirmed_close", 0)
	cases := map[string]struct {
		events []runtimeEvent
		at     int
		reason string
	}{
		"realized": {forgePayload(snapshot, func(p map[string]any) { state(p)["realized_pnl_twd"] = state(p)["realized_pnl_twd"].(float64) + 1 }), snapshot, ledgerFailStateMismatch},
		"pending": {forgePayload(snapshot, func(p map[string]any) {
			p["ledger"].(map[string]any)["pending_order_intent"] = map[string]any{"client_order_id": "forged", "cycle_id": "agent-paper-20260915", "position_effect": "Open"}
		}), snapshot, ledgerFailPendingMismatch},
		"last_counted": {forgePayload(snapshot, func(p map[string]any) { state(p)["last_counted_trading_date"] = "2026-09-30" }), snapshot, ledgerFailStateMismatch},
		"stopped_at": {forgePayload(snapshot, func(p map[string]any) {
			state(p)["stopped_at_by_strategy"] = map[string]any{"tmf-portfolio-day@1.0.0": "2026-09-15T09:00:00+08:00"}
		}), snapshot, ledgerFailStateMismatch},
		"high_water": {forgePayload(snapshot, func(p map[string]any) {
			state(p)["account_high_water_twd"] = state(p)["account_high_water_twd"].(float64) + 1000
		}), snapshot, ledgerFailStateMismatch},
		"revision_gap": {forgePayload(snapshot, func(p map[string]any) {
			ledger := p["ledger"].(map[string]any)
			ledger["revision"] = ledger["revision"].(float64) + 1
		}), snapshot, ledgerFailRevision},
		"unpaired_close": {forgePayload(closeRow, func(p map[string]any) {
			p["transition"].(map[string]any)["Close"].(map[string]any)["close_order_id"] = "forged-close-order"
		}), closeRow, ledgerFailPending},
		"quantity": {forgePayload(closeRow, func(p map[string]any) {
			p["transition"].(map[string]any)["Close"].(map[string]any)["filled_quantity"] = 2
		}), closeRow, ledgerFailTransition},
		"schema": {forgePayload(snapshot, func(p map[string]any) { p["portfolio_ledger_schema_version"] = 2 }), snapshot, ledgerFailSchema},
	}
	cycle := append([]runtimeEvent(nil), base...)
	cycle[snapshot].cycleID = "agent-paper-2026091"
	cases["cycle"] = struct {
		events []runtimeEvent
		at     int
		reason string
	}{cycle, snapshot, ledgerFailCycle}
	schedule := append([]runtimeEvent(nil), base...)
	schedule[snapshot].scheduleID = "another-schedule"
	cases["schedule"] = struct {
		events []runtimeEvent
		at     int
		reason string
	}{schedule, snapshot, ledgerFailSchedule}
	undecodable := append([]runtimeEvent(nil), base...)
	undecodable[snapshot].payload = "{"
	cases["undecodable"] = struct {
		events []runtimeEvent
		at     int
		reason string
	}{undecodable, snapshot, ledgerFailUndecodable}
	for name, test := range cases {
		t.Run(name, func(t *testing.T) {
			fold := foldEvents(test.events)
			if fold.cut == nil || fold.cut.seq != int64(test.at+1) || fold.cut.reason != test.reason {
				t.Fatalf("cut=%+v want seq %d reason %s", fold.cut, test.at+1, test.reason)
			}
			if fold.trustedRows != int64(test.at) || fold.latest.seq != int64(test.at) {
				t.Fatalf("trusted=%d latest=%d", fold.trustedRows, fold.latest.seq)
			}
			if fold.cut.cycleDay != fold.lastTrustedDay && fold.cut.cycleDay > fold.lastTrustedDay {
				t.Fatalf("cutoff day %s after the last trusted day %s", fold.cut.cycleDay, fold.lastTrustedDay)
			}
		})
	}
}

// TestLedgerReplayRejectsSnapshotIDConflict: a SnapshotID recorded again with
// another equity is a conflict even though the writer accepted it.
func TestLedgerReplayRejectsSnapshotIDConflict(t *testing.T) {
	w := newLedgerWriter(t)
	at := time.Date(2026, 9, 15, 8, 40, 0, 0, taipei)
	cycle := fixtureCycle("2026-09-15")
	rows := []ledgerRow{w.initial(cycle, at), w.snapshot(cycle, at.Add(time.Minute), 0)}
	reused := w.account(at.Add(2*time.Minute), 50, nil)
	reused.SnapshotID = w.last.SnapshotID
	rows = append(rows, w.must(opsruntime.PortfolioLedgerUpdate{CycleID: cycle, Reason: "verified_account_snapshot", At: at.Add(2 * time.Minute), Account: &reused}))
	fold := foldEvents(ledgerEvents(rows))
	if fold.cut == nil || fold.cut.seq != 3 || fold.cut.reason != ledgerFailSnapshotConflict {
		t.Fatalf("cut=%+v", fold.cut)
	}
}

// chainedEvents gives events valid sequence numbers and hash links.
func chainedEvents(events []runtimeEvent) []runtimeEvent {
	result := append([]runtimeEvent(nil), events...)
	previous := ""
	for index := range result {
		result[index].sequence = int64(index + 1)
		result[index].previousEventHash = previous
		result[index].eventHash = eventDigest(result[index], previous)
		previous = result[index].eventHash
	}
	return result
}

// TestLedgerFoldCutsAtChainBreak: no row at or after a hash-chain break is
// trusted; the cutoff day is the last trusted ledger row's cycle day.
func TestLedgerFoldCutsAtChainBreak(t *testing.T) {
	_, rows := replayHistory(t)
	events := ledgerEvents(rows)
	tail := runtimeEvent{eventID: "tail-heartbeat", eventType: "schedule.heartbeat", payload: "{}", createdAt: time.Date(2026, 9, 18, 14, 0, 0, 0, taipei), createdRaw: "2026-09-18T14:00:00+08:00"}
	events = chainedEvents(append(events, tail))
	ctx := context.Background()
	if _, fold := buildLedgerEvidence(ctx, events, true); fold.cut != nil || fold.trustedRows != int64(len(events)-1) {
		t.Fatalf("a valid chain was cut: %+v", fold.cut)
	}
	for name, position := range map[string]int{"first_row": 0, "between_revisions": 7, "after_tail": len(events) - 1} {
		t.Run(name, func(t *testing.T) {
			broken := append([]runtimeEvent(nil), events...)
			broken[position].eventHash = strings.Repeat("0", 64)
			projection, fold := buildLedgerEvidence(ctx, broken, true)
			if fold.cut == nil || fold.cut.seq != int64(position+1) || fold.cut.reason != ledgerCutChainBreak || fold.trustedRows != int64(min(position, len(events)-1)) {
				t.Fatalf("cut=%+v trusted=%d", fold.cut, fold.trustedRows)
			}
			if position == 0 {
				if fold.rev1 != nil || fold.cut.cycleDay != "" || projection.count != 0 {
					t.Fatalf("a break at the first row trusted rows: %+v", fold)
				}
				return
			}
			if fold.cut.cycleDay != portfolioCycleDate(broken[min(position, len(events)-1)-1].cycleID) || projection.count != int(fold.trustedRows) {
				t.Fatalf("cutoff day %s, projection entries %d", fold.cut.cycleDay, projection.count)
			}
		})
	}
}

// TestLedgerFoldAppendEqualsSinglePass: continuing published folds over
// random chunks equals one pass, and a published fold never changes while a
// later builder continues it (run with -race).
func TestLedgerFoldAppendEqualsSinglePass(t *testing.T) {
	_, rows := replayHistory(t)
	events := ledgerEvents(rows)
	want := ownerlessFold(foldEvents(events))
	rng := rand.New(rand.NewPCG(7, 11))
	for round := 0; round < 20; round++ {
		var published *ledgerFold
		var frozen []*ledgerFold
		var dumps []string
		position := 0
		var group sync.WaitGroup
		stop := make(chan struct{})
		for position < len(events) {
			next := min(len(events), position+1+rng.IntN(6))
			builder := newLedgerFoldBuilder(published, nextBuilderStamp())
			for index := position; index < next; index++ {
				payload, decoded := decodePortfolioLedgerPayload(&events[index])
				builder.add(&events[index], payload, decoded)
			}
			published = builder.publish()
			frozen = append(frozen, published)
			dumps = append(dumps, foldDump(published))
			group.Add(1)
			go func(fold *ledgerFold) {
				defer group.Done()
				for {
					select {
					case <-stop:
						return
					default:
						_ = ownerlessFold(fold)
					}
				}
			}(published)
			position = next
		}
		close(stop)
		group.Wait()
		if got := ownerlessFold(published); !reflect.DeepEqual(want, got) {
			t.Fatalf("round %d: appended fold differs from one pass\nwant %+v\n got %+v", round, want, got)
		}
		for index, fold := range frozen {
			if foldDump(fold) != dumps[index] {
				t.Fatalf("round %d: published fold %d changed after a later builder continued it", round, index)
			}
		}
	}
}

// foldDump renders a fold's values (not its pointers) deterministically.
func foldDump(fold *ledgerFold) string {
	var b strings.Builder
	deref := func(label string, value any) { fmt.Fprintf(&b, "%s=%+v\n", label, value) }
	if fold.cut != nil {
		deref("cut", *fold.cut)
	}
	if fold.rev1 != nil {
		deref("rev1", *fold.rev1)
	}
	if fold.latest != nil {
		raw, _ := json.Marshal(fold.latest.ledger)
		deref("latest", fmt.Sprintf("%d %d %s %s", fold.latest.seq, fold.latest.revision, fold.latest.createdAt, raw))
	}
	if fold.latestSnapshot != nil {
		raw, _ := json.Marshal(fold.latestSnapshot.account)
		deref("snapshot", fmt.Sprintf("%d %s", fold.latestSnapshot.seq, raw))
	}
	deref("counts", fmt.Sprint(fold.trustedRows, fold.maxCycleDay, fold.lastTrustedDay))
	dates := make([]string, 0, len(fold.days))
	for date := range fold.days {
		dates = append(dates, date)
	}
	slices.Sort(dates)
	for _, date := range dates {
		day := *fold.days[date]
		day.owner = 0
		deref("day "+date, day)
	}
	deref("markers", fold.markers)
	for key, meta := range fold.opens {
		deref(fmt.Sprintf("open %+v", key), meta)
	}
	raw, _ := json.Marshal(fold.trips)
	deref("trips", fmt.Sprintf("%d %s", len(fold.trips), raw))
	deref("actions", fold.actions)
	deref("ring", fmt.Sprint(fold.ring.entries, fold.ring.next, len(fold.ring.index)))
	return b.String()
}

// ownerlessFold is a fold without builder stamps, for comparison.
func ownerlessFold(fold *ledgerFold) ledgerFold {
	copied := *fold
	copied.days = map[string]*ledgerDay{}
	for date, day := range fold.days {
		value := *day
		value.owner = 0
		copied.days[date] = &value
	}
	copied.ring = fold.ring.clone()
	return copied
}

// TestFuzzLedgerHistoriesReplay: every row of the randomized production
// histories the equivalence tests use is trusted.
func TestFuzzLedgerHistoriesReplay(t *testing.T) {
	for seed := uint64(1); seed <= 200; seed++ {
		events, stats := fuzzLedgerHistory(t, seed)
		fold := foldEvents(events)
		if fold.cut != nil || fold.trustedRows != int64(stats.ledger) {
			t.Fatalf("seed %d: cut=%+v trusted=%d of %d", seed, fold.cut, fold.trustedRows, stats.ledger)
		}
	}
}
