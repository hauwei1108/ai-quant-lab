package dashboard

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"net/http"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// These tests hold the derived structures of a generation (evidence_ingest.go)
// to what the v1 projections computed from every row.

// TestDayViewsMatchV1Scans: latestCycleID, evidenceAsOf and executionFailure
// read folded aggregates instead of scanning every row; on random rows with
// ties in time and cycle id, equal instants in different zones, replays and
// rows of other dates, they equal the verbatim v1 scans.
func TestDayViewsMatchV1Scans(t *testing.T) {
	dates := []string{"2026-09-21", "2026-09-22", "2026-09-23"}
	zones := []*time.Location{taipei, time.UTC, time.FixedZone("", 8*60*60), time.FixedZone("east", 9*60*60)}
	stages := []string{"paper-day.capture-input", "input.capture.market_evidence", "input.capture.write", "paper-day.session", "paper-day.eod-safety", "agent.decision", "paper-portfolio.poll-risk", "broker.snapshot_read", "broker.final_reconcile", "order.intent", "risk.evaluate"}
	cycles := []string{"", "agent-paper-20260922", "agent-paper-20260921", "paper-day-20260922", "z-cycle"}
	for seed := uint64(1); seed <= 300; seed++ {
		rng := rand.New(rand.NewPCG(seed, 17))
		base := time.Date(2026, 9, 22, 9, 0, 0, 0, taipei)
		instant := func() time.Time {
			return base.Add(time.Duration(rng.IntN(6)-2) * 7 * time.Hour).In(zones[rng.IntN(len(zones))])
		}
		events := []runtimeEvent{}
		for index := 0; index < 3+rng.IntN(12); index++ {
			at := instant()
			if rng.IntN(10) == 0 {
				at = time.Time{}
			}
			eventType := []string{"paper.agent_session.state", "paper.portfolio_ledger", "schedule.heartbeat"}[rng.IntN(3)]
			events = append(events, runtimeEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("event-%d", index), eventType: eventType, cycleID: cycles[rng.IntN(len(cycles))], payload: `{"agent_paper_state_schema_version":1,"state":"agent_waiting_entry","details":{}}`, createdAt: at})
		}
		// Odd seeds give every Operation Log row its own instant, so v1's
		// map-order choice between equal failures cannot decide the
		// comparison; even seeds repeat instants and skip that comparison.
		distinct := seed%2 == 1
		operations := []operationEvent{}
		for index := 0; index < 2+rng.IntN(14); index++ {
			at := instant()
			if distinct {
				at = base.Add(time.Duration(index*37-200) * time.Minute).In(zones[rng.IntN(len(zones))])
			}
			tradingDate := dates[rng.IntN(len(dates))]
			if rng.IntN(8) == 0 {
				tradingDate = ""
			}
			details := map[string]any{}
			if rng.IntN(4) == 0 {
				details["phase"] = "intraday"
			}
			status := []string{"succeeded", "failed", "started"}[rng.IntN(3)]
			operations = append(operations, operationEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("op-%d", index), cycleID: cycles[rng.IntN(len(cycles))], tradingDate: tradingDate, stage: stages[rng.IntN(len(stages))], status: status, at: at, details: details})
		}
		snapshot := fullSnapshot(events, operations)
		snapshot.cycles = []cycleRow{{cycleID: "agent-paper-20260922", tradingDate: "2026-09-22", updatedAt: instant()}}
		reference := snapshot.source.(*referenceSource)
		for _, date := range dates {
			data, err := snapshot.detailForDate(date)
			if err != nil {
				t.Fatal(err)
			}
			v1 := v1DayData{tradingDate: date, cycles: data.cycles, runtimeEvents: reference.events, operationEvents: reference.dateOperations(date), agent: data.agent, decision: data.decision}
			if got, want := data.latestCycleID(), v1.latestCycleID(); got != want {
				t.Fatalf("seed %d %s: latestCycleID %q, v1 %q", seed, date, got, want)
			}
			if got, want := formatTimePointer(data.evidenceAsOf()), formatTimePointer(v1.evidenceAsOf()); got != want {
				t.Fatalf("seed %d %s: evidenceAsOf %s, v1 %s", seed, date, got, want)
			}
			if got, want := failureKey(data.executionFailure()), failureKey(v1.executionFailure()); distinct && got != want {
				t.Fatalf("seed %d %s: executionFailure %s, v1 %s", seed, date, got, want)
			}
		}
	}
}

func formatTimePointer(value *time.Time) string {
	if value == nil {
		return "nil"
	}
	return value.Format(time.RFC3339Nano)
}

func failureKey(event *operationEvent) string {
	if event == nil {
		return "nil"
	}
	return event.cycleID + "|" + event.stage + "|" + event.status + "|" + event.errorCode + "|" + event.at.Format(time.RFC3339Nano)
}

// TestIncrementalPortfolioProjectionMatchesSinglePass: continuing a
// projection over appended events, split at random points, equals one pass
// over every event, and the earlier projections are not changed by the later
// builders.
func TestIncrementalPortfolioProjectionMatchesSinglePass(t *testing.T) {
	ctx := context.Background()
	for seed := uint64(1); seed <= 200; seed++ {
		events, _ := fuzzLedgerHistory(t, seed)
		rng := rand.New(rand.NewPCG(seed, 3))
		cuts := []int{0, rng.IntN(len(events) + 1), rng.IntN(len(events) + 1), len(events)}
		if cuts[1] > cuts[2] {
			cuts[1], cuts[2] = cuts[2], cuts[1]
		}
		var projections []*portfolioProjection
		var frozen []portfolioProjection
		var previous *portfolioProjection
		for part := 0; part < 3; part++ {
			builder := newPortfolioProjectionBuilder(previous, nextBuilderStamp())
			for index := cuts[part]; index < cuts[part+1]; index++ {
				builder.add(&events[index])
			}
			previous = builder.projection()
			projections = append(projections, previous)
			frozen = append(frozen, ownerlessPortfolio(buildPortfolioProjection(ctx, events[:cuts[part+1]])))
		}
		for part, projection := range projections {
			if !reflect.DeepEqual(ownerlessPortfolio(projection), frozen[part]) {
				t.Fatalf("seed %d: the projection after %d events differs from one pass (cuts %v)", seed, cuts[part+1], cuts)
			}
			for _, date := range equivalenceQueryDates {
				state, day := projection.fold(date)
				wantState, wantDay := buildPortfolioProjection(ctx, events[:cuts[part+1]]).fold(date)
				if !reflect.DeepEqual(state, wantState) || !reflect.DeepEqual(day, wantDay) {
					t.Fatalf("seed %d part %d %s: fold differs from one pass", seed, part, date)
				}
			}
		}
	}
}

// TestInertOperationRowsDoNotAffectAgentData: the generation keeps only the
// Operation Log rows operationAffectsAgent selects; on random stages, states,
// statuses and detail keys, agent data from those rows equals agent data from
// every row.
func TestInertOperationRowsDoNotAffectAgentData(t *testing.T) {
	stages := []string{"agent.decision", "order.intent", "order.exit_intent", "entry.result", "broker.exit_reconcile", "agent_entry_reconciled", "agent_entry_fill_observed", "agent_exit_reconciled", "agent_entry_reduced_to_cash", "agent_end_of_day_safety_completed", "strategy.opening_observation", "x.opening_observation.y",
		"paper-portfolio.poll-risk", "broker.snapshot_read", "broker.order_state", "broker.submit", "risk.evaluate", "paper-day.session", "intraday_advice_observed", "premarket_decision_accepted", "unknown"}
	keys := []string{"position", "state", "side", "quantity", "client_order_id", "contract", "action", "phase", "strategy_id", "product", "entry_price_twd", "fill_price_twd", "reconciled", "as_of"}
	values := []any{"filled", "Buy", "sell", 1, 1.0, -1.0, "cash", "intraday", true, "TMF202610", 22950.0, "2026-09-22T09:00:00+08:00", "x"}
	kept := 0
	for seed := uint64(1); seed <= 400; seed++ {
		rng := rand.New(rand.NewPCG(seed, 29))
		base := time.Date(2026, 9, 22, 8, 40, 0, 0, taipei)
		operations := []operationEvent{}
		for index := 0; index < 1+rng.IntN(25); index++ {
			details := map[string]any{}
			for range rng.IntN(5) {
				details[keys[rng.IntN(len(keys))]] = values[rng.IntN(len(values))]
			}
			cycle := []string{"agent-paper-20260922", "", "other"}[rng.IntN(3)]
			operations = append(operations, operationEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("op-%d", index), cycleID: cycle, tradingDate: "2026-09-22", stage: stages[rng.IntN(len(stages))], status: []string{"succeeded", "failed", "started"}[rng.IntN(3)], at: base.Add(time.Duration(rng.IntN(8)) * time.Minute), details: details})
		}
		events := []runtimeEvent{}
		for index := 0; index < rng.IntN(6); index++ {
			state := stages[rng.IntN(len(stages))]
			payload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": state, "details": map[string]any{"side": "Buy", "position": 1, "state": "filled", "action": "enter"}})
			events = append(events, runtimeEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("state-%d", index), eventType: "paper.agent_session.state", cycleID: "agent-paper-20260922", payload: string(payload), createdAt: base.Add(time.Duration(rng.IntN(8)) * time.Minute)})
		}
		relevant := []operationEvent{}
		for index := range operations {
			if operationAffectsAgent(&operations[index]) {
				relevant = append(relevant, operations[index])
			}
		}
		kept += len(relevant)
		ctx := context.Background()
		want := extractAgentData(ctx, events, operations, "2026-09-22")
		got := extractAgentData(ctx, events, relevant, "2026-09-22")
		if !reflect.DeepEqual(want, got) {
			t.Fatalf("seed %d: agent data differs without the inert rows\nwant %+v\n got %+v", seed, want, got)
		}
	}
	if kept == 0 {
		t.Fatal("the generator produced no agent-relevant rows")
	}
}

// TestOperationsPagingMatchesStableSort: the operations page, which loads
// dates by their latest item, equals v1's full listing and stable sort on
// timelines that overlap across dates, with equal times and equal ids across
// dates, for every offset and limit, including an offset past the total.
func TestOperationsPagingMatchesStableSort(t *testing.T) {
	now := time.Date(2026, 9, 26, 14, 0, 0, 0, taipei)
	reader := &Reader{mode: ModePaper, now: func() time.Time { return now }}
	for seed := uint64(1); seed <= 60; seed++ {
		rng := rand.New(rand.NewPCG(seed, 41))
		base := time.Date(2026, 9, 20, 9, 0, 0, 0, taipei)
		operations := []operationEvent{}
		for index := 0; index < 5+rng.IntN(40); index++ {
			date := fmt.Sprintf("2026-09-%02d", 20+rng.IntN(5))
			// Times overlap across dates (a night session's rows precede the
			// previous date's last rows) and repeat.
			at := base.Add(time.Duration(rng.IntN(60)) * 2 * time.Hour)
			id := fmt.Sprintf("op-%d", rng.IntN(12))
			operations = append(operations, operationEvent{sequence: int64(index + 1), eventID: id, cycleID: "agent-paper-" + strings.ReplaceAll(date, "-", ""), tradingDate: date, stage: []string{"paper-portfolio.poll-risk", "paper-portfolio.open-daily", "broker.snapshot_read", "order.intent"}[rng.IntN(4)], status: "succeeded", at: at, details: map[string]any{}})
		}
		events := []runtimeEvent{}
		for index := 0; index < rng.IntN(20); index++ {
			date := fmt.Sprintf("202609%02d", 20+rng.IntN(5))
			payload := `{"portfolio_ledger_schema_version":1,"reason":"verified_account_snapshot","ledger":{"revision":1,"state":{"positions":[]}}}`
			events = append(events, runtimeEvent{sequence: int64(index + 1), eventID: fmt.Sprintf("op-%d", rng.IntN(12)), eventType: "paper.portfolio_ledger", cycleID: "agent-paper-" + date, payload: payload, createdAt: base.Add(time.Duration(rng.IntN(60)) * 2 * time.Hour)})
		}
		ctx := context.Background()
		for _, query := range []HistoryRequest{{Range: HistoryRangeAll}, {Range: HistoryRangeCustom, From: "2026-09-21", To: "2026-09-23"}} {
			total := len(fullSnapshotTimeline(events, operations, reader, query))
			for _, offset := range []int{0, 1, 3, total / 2, total - 1, total, total + 4} {
				for _, limit := range []int{1, 2, 5, 17, 500} {
					query.Offset, query.Limit = offset, limit
					got, err := reader.historicalOperations(ctx, fullSnapshot(events, operations), query)
					if err != nil {
						t.Fatal(err)
					}
					want, err := v1HistoricalOperations(reader, ctx, fullSnapshot(events, operations), query)
					if err != nil {
						t.Fatal(err)
					}
					gotJSON, _ := json.Marshal(got)
					wantJSON, _ := json.Marshal(want)
					if !bytes.Equal(gotJSON, wantJSON) {
						t.Fatalf("seed %d %+v: page differs\nwant %s\n got %s", seed, query, wantJSON, gotJSON)
					}
				}
			}
		}
	}
}

func fullSnapshotTimeline(events []runtimeEvent, operations []operationEvent, reader *Reader, query HistoryRequest) []HistoricalOperation {
	query.Offset, query.Limit = 0, 500
	response, _ := v1HistoricalOperations(reader, context.Background(), fullSnapshot(events, operations), query)
	if response.TotalRecords == nil {
		return nil
	}
	return make([]HistoricalOperation, *response.TotalRecords)
}

// TestDerivedAggregatesMatchReferenceAcrossAppends appends the cases the
// fixture rounds do not reach and compares every route with the reference:
// a broker report superseded by a later one for the same date, a cycle whose
// Operation Log rows span several dates with strategy ids (and a conflicting
// version), agent decisions recorded on another date, and rows without a
// trading date with timeline items.
func TestDerivedAggregatesMatchReferenceAcrossAppends(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	assertCacheMatchesUncached(t, "initial", store, handler, false)
	w := store.writer
	report := func(date string, gross float64, at time.Time) {
		w.agentState("agent-paper-"+strings.ReplaceAll(date, "-", ""), brokerProfitLossObservedState, map[string]any{"trading_date": date, "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred",
			"fills": []map[string]any{{"client_order_id": "a"}}, "records": []map[string]any{{"code": "TMF"}}, "round_trip": map[string]any{"gross_pnl_twd": gross, "fees_twd": 80.0, "tax_twd": 4.0, "net_pnl_twd": gross - 84}}, at)
	}
	report("2026-09-23", 300, equivalenceAt(23, 14, 0))
	// A strategy key of its own: v1 picks last_used_at by map order among
	// cycles that share a key (strategyUses), which no projection can match.
	w.operation("2026-09-23", "agent-paper-20260923", "agent.decision", "succeeded", equivalenceAt(23, 8, 26), map[string]any{"strategy_id": "tmf-agent-swing", "strategy_version": "1.0.0", "action": "enter", "side": "Buy"})
	w.event("paper.agent_decision", "agent-paper-20260923", map[string]any{"agent_decision_schema_version": 1, "decision": map[string]any{"decision": "enter", "strategy_id": "tmf-agent-swing", "strategy_version": "1.0.0"}}, equivalenceAt(23, 8, 27))
	store.flush()
	assertCacheMatchesUncached(t, "first report", store, handler, true)
	report("2026-09-23", 500, equivalenceAt(24, 7, 30))
	w.operation("2026-09-24", "agent-paper-20260923", "paper-portfolio.close-session", "succeeded", equivalenceAt(24, 5, 0), map[string]any{"strategy_id": "tmf-agent-swing"})
	w.operation("2026-09-25", "agent-paper-20260923", "order.intent", "succeeded", equivalenceAt(25, 9, 0), map[string]any{"strategy_id": "tmf-agent-swing", "strategy_version": "1.0.0", "side": "Buy", "quantity": 1})
	w.operation("2026-09-25", "agent-paper-20260925", "agent.decision", "succeeded", equivalenceAt(25, 8, 26), map[string]any{"strategy_id": "tmf-other", "strategy_version": "2.0.0"})
	w.operation("2026-09-26", "agent-paper-20260925", "agent.decision", "succeeded", equivalenceAt(26, 8, 26), map[string]any{"strategy_id": "tmf-other", "strategy_version": "2.1.0"})
	store.flush()
	store.rawOperation(t, "empty-date-entry", "paper", "", "entry.result", equivalenceAt(25, 9, 30).Format(time.RFC3339Nano), 0, `{"state":"filled","position":1}`)
	assertCacheMatchesUncached(t, "superseding report and multi-date cycle", store, handler, true)
	for _, revision := range []int{1, 2} {
		net := 230.0 * float64(revision)
		review := opsruntime.DailyResearchReview{SchemaVersion: 2, ReviewID: "daily-review-2026-09-23", TradingDate: "2026-09-23", DayTradingDate: "2026-09-23", NightTradingDate: "2026-09-23", ReleaseID: "tmf-portfolio-paper-2026-09-15", ProgramSHA256: strings.Repeat("9", 64), StrategyKeys: []string{"tmf-agent-swing@1.0.0"},
			Subjects: []opsruntime.PortfolioReviewSubject{
				{Kind: "day_session", Session: "day", ExchangeTradingDate: "2026-09-23", StrategyID: "tmf-agent-swing", StrategyVersion: "1.0.0", Action: "enter", Result: "closed", RealizedNetPNLTWD: &net, Checks: []opsruntime.DailyResearchCheckResult{{Code: "entry_matches_signal", Question: "Did the entry follow the rule?", Outcome: "passed", Observation: "yes"}}},
				{Kind: "night_session", Session: "night", ExchangeTradingDate: "2026-09-23", StrategyID: "tmf-night", StrategyVersion: "1.0.0", Action: "cash", Result: "cash", Checks: []opsruntime.DailyResearchCheckResult{}},
			},
			Questions: []opsruntime.DailyResearchQuestion{}, MissingEvidence: []string{}, Status: "complete", SourceFingerprint: strings.Repeat("8", 64), Revision: revision, ReviewedAt: equivalenceAt(23, 14, 10+revision)}
		w.event(dailyResearchReviewEventType, "agent-paper-20260923", map[string]any{"review": review}, equivalenceAt(23, 14, 10+revision))
	}
	store.flush()
	assertCacheMatchesUncached(t, "daily research reviews", store, handler, false)
	if cold := reader.cache.runtime.coldBuilds.Load(); cold != 1 {
		t.Fatalf("appends rebuilt the generation: %d", cold)
	}
}

// TestOnDemandDayLoadDetectsRewrite: a Portfolio ledger row or an Operation
// Log row changed underneath the triggers (with the schema change hidden from
// the probe) is found when a detailed day loads it: the request is
// unavailable, the generation is discarded, and the next request rebuilds
// and equals the reference.
func TestOnDemandDayLoadDetectsRewrite(t *testing.T) {
	for _, kind := range []string{"runtime", "operation log"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			handler := Handler(reader)
			serveEquivalence(t, handler, "/history/day?trading_date=2026-09-15")
			gen, ops := reader.cache.runtime.current.Load(), reader.cache.operations.current.Load()
			hideSchemaChanges(reader.cache, gen)
			hidden := ops.key
			reader.cache.hooks.operationProbe = func(probe *sourceProbe) {
				probe.schemaVersion, probe.triggers = hidden.schemaVersion, hidden.triggers
			}
			if kind == "runtime" {
				store.writable(t,
					`DROP TRIGGER runtime_events_no_update`,
					`UPDATE runtime_events SET payload_json=payload_json||' ' WHERE event_sequence=(SELECT MAX(event_sequence) FROM runtime_events WHERE cycle_id='agent-paper-20260915' AND event_type='paper.portfolio_ledger')`,
					`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
				)
			} else {
				execOperationLog(t, store.operationPath,
					`DROP TRIGGER operation_log_events_no_update`,
					`UPDATE operation_log_events SET status='failed' WHERE trading_date='2026-09-15' AND stage='paper-portfolio.poll-risk'`,
					`CREATE TRIGGER operation_log_events_no_update BEFORE UPDATE ON operation_log_events BEGIN SELECT RAISE(ABORT,'operation log events are append-only'); END`,
				)
			}
			if code, _ := serveRecorded(handler, "/history/bounds"); code != http.StatusOK {
				t.Fatalf("bounds %d", code)
			}
			if reader.cache.runtime.current.Load() != gen || reader.cache.operations.current.Load() != ops {
				t.Fatal("the probe saw the hidden edit; the test does not isolate the on-demand load")
			}
			code, body := serveRecorded(handler, "/history/day?trading_date=2026-09-15")
			if code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
				t.Fatalf("a rewritten row must make the detailed day unavailable: %d %s", code, body)
			}
			discarded := reader.cache.runtime.current.Load() == nil
			if kind != "runtime" {
				discarded = reader.cache.operations.current.Load() == nil
			}
			if !discarded {
				t.Fatal("the generation that differs from the store was kept")
			}
			if !strings.Contains(log.String(), "dashboard evidence cache rebuilt:") {
				t.Fatalf("the rebuild reason was not logged: %q", log.String())
			}
			reader.cache.hooks.runtimeProbe, reader.cache.hooks.operationProbe, reader.cache.hooks.tickRows = nil, nil, nil
			assertCacheMatchesUncached(t, "after the rewrite", store, handler, false)
		})
	}
}

func execOperationLog(t *testing.T, path string, statements ...string) {
	t.Helper()
	db, err := openTestWriter(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err = db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

// TestDayDetailCountMismatchRebuilds: rows the probe cannot see are found
// by the day load: a ledger row inserted into a sequence gap below the tail is
// not in the generation's index, and a ledger row moved to another cycle
// (with the schema change hidden) leaves its cycle one row short of the
// generation's count.
func TestDayDetailCountMismatchRebuilds(t *testing.T) {
	for _, kind := range []string{"gap insert", "moved row"} {
		t.Run(kind, func(t *testing.T) {
			store := historyEquivalenceStore(t, "full")
			var log bytes.Buffer
			reader := openEquivalenceReader(t, store, true)
			reader.cache.log = &log
			handler := Handler(reader)
			serveEquivalence(t, handler, "/history/bounds")
			want := "runtime ledger rows of agent-paper-20260922"
			if kind == "gap insert" {
				tail := reader.cache.runtime.current.Load().key.tail
				appendChained(t, store, tail.seq+5, tail.key, "after-gap")
				serveEquivalence(t, handler, "/history/bounds")
				payload := `{"portfolio_ledger_schema_version":1,"reason":"verified_account_snapshot","ledger":{"revision":7,"state":{"positions":[]}}}`
				store.writable(t, fmt.Sprintf(`INSERT INTO runtime_events(event_sequence,event_id,event_type,cycle_id,payload_json,previous_event_hash,event_hash,created_at) VALUES(%d,'gap-ledger','paper.portfolio_ledger','agent-paper-20260922','%s','x','y','2026-09-22T11:00:00+08:00')`, tail.seq+2, payload))
				want = fmt.Sprintf("runtime row changed at sequence %d", tail.seq+2)
			}
			gen := reader.cache.runtime.current.Load()
			hideSchemaChanges(reader.cache, gen)
			if kind == "gap insert" {
				hideRowCounts(reader.cache, 1, 0)
			}
			if kind == "moved row" {
				store.writable(t,
					`DROP TRIGGER runtime_events_no_update`,
					`UPDATE runtime_events SET cycle_id='agent-paper-20260930' WHERE event_sequence=(SELECT MAX(event_sequence) FROM runtime_events WHERE cycle_id='agent-paper-20260922' AND event_type='paper.portfolio_ledger')`,
					`CREATE TRIGGER runtime_events_no_update BEFORE UPDATE ON runtime_events BEGIN SELECT RAISE(ABORT, 'runtime_events are append-only'); END`,
				)
			}
			serveEquivalence(t, handler, "/history/bounds")
			if reader.cache.runtime.current.Load() != gen {
				t.Fatal("the probe saw the change; the test does not isolate the on-demand load")
			}
			if code, body := serveRecorded(handler, "/history/day?trading_date=2026-09-22"); code != http.StatusServiceUnavailable || !bytes.Contains(body, []byte("dashboard_unavailable")) {
				t.Fatalf("the changed day must be unavailable: %d %s", code, body)
			}
			if reader.cache.runtime.current.Load() != nil {
				t.Fatal("the generation was kept after the mismatch")
			}
			if !strings.Contains(log.String(), want) {
				t.Fatalf("the rebuild reason was not logged: %q", log.String())
			}
			reader.cache.hooks.runtimeProbe, reader.cache.hooks.operationProbe, reader.cache.hooks.tickRows = nil, nil, nil
			assertCacheMatchesUncached(t, "after the rebuild", store, handler, false)
			if _, body := serveRecorded(handler, "/history/bounds"); !bytes.Contains(body, []byte("history.runtime_evidence_integrity")) {
				t.Fatal("the change must break the chain")
			}
		})
	}
}

// TestOverBudgetFailsClosed: a generation over its budget is never published;
// the Evidence routes answer dashboard_unavailable, the journal names the
// part and its bytes, /healthz still reports the data source, no build starts
// again for the same file and schema however much time passes (it would only
// go over again), and after a schema change a build within budget serves the
// reference views. A day load over its budget fails that request only.
func TestOverBudgetFailsClosed(t *testing.T) {
	for _, part := range []string{"runtime", "operation log", "day detail", "runtime append"} {
		t.Run(part, func(t *testing.T) {
			if part == "runtime append" {
				overBudgetAppend(t)
				return
			}
			store := historyEquivalenceStore(t, "full")
			clock := newTestClock(store.now())
			store.now = clock.Now
			var log bytes.Buffer
			lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: store.runtimePath, OperationLogDBPath: store.operationPath, RepositoryRoot: store.root, Now: store.now}, time.Minute, &log)
			if err != nil {
				t.Fatal(err)
			}
			defer lazy.Close()
			cache := lazy.config.evidenceCache
			switch part {
			case "runtime":
				cache.runtimeBudget = 4 << 10
			case "operation log":
				cache.operationBudget = 2 << 10
			case "day detail":
				cache.dayDetailBudget = 1 << 10
			}
			handler := Handler(lazy)
			unavailable := []string{"/history/bounds", "/history/performance?range=all", "/today?trading_date=2026-09-22", "/history/day?trading_date=2026-09-15"}
			switch part {
			case "operation log":
				unavailable = []string{"/history/bounds", "/history/performance?range=all", "/history/day?trading_date=2026-09-15"}
			case "day detail":
				unavailable = []string{"/history/day?trading_date=2026-09-15", "/timeline?trading_date=2026-09-15", "/history/operations?range=all"}
			}
			for _, target := range unavailable {
				if code, body := serveRecorded(handler, target); code != http.StatusServiceUnavailable || strings.TrimSpace(string(body)) != `{"error":"dashboard_unavailable"}` {
					t.Fatalf("%s over budget: %d %s", target, code, body)
				}
			}
			if !strings.Contains(log.String(), "dashboard evidence cache over budget: "+part) {
				t.Fatalf("the journal does not name the part: %q", log.String())
			}
			if !lazy.DataSourceAvailable(context.Background()) {
				t.Fatal("an Evidence budget made /healthz report the data source unavailable")
			}
			if part == "day detail" {
				serveEquivalence(t, handler, "/history/bounds")
				return
			}
			if cache.runtime.current.Load() != nil && part == "runtime" || cache.operations.current.Load() != nil && part == "operation log" {
				t.Fatal("a generation over its budget was published")
			}
			waitWarm(t, lazy)
			builds := cache.runtime.coldBuilds.Load() + cache.operations.coldBuilds.Load()
			cache.runtimeBudget, cache.operationBudget = runtimeGenerationBudget, operationGenerationBudget
			clock.Advance(24 * time.Hour)
			if code, _ := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable {
				t.Fatalf("a build started again for the same file and schema: %d", code)
			}
			if again := cache.runtime.coldBuilds.Load() + cache.operations.coldBuilds.Load(); again != builds {
				t.Fatalf("a build started again for the same file and schema: %d / %d", again, builds)
			}
			if part == "runtime" {
				store.writable(t, `CREATE TABLE budget_schema_change(x)`)
			} else {
				execOperationLog(t, store.operationPath, `CREATE TABLE budget_schema_change(x)`)
			}
			assertCacheMatchesUncached(t, "after a schema change", store, handler, false)
		})
	}
}

// TestPublishedGenerationUnchangedByAppends: a request that obtained a
// generation keeps projecting the same views from it while later appends are
// folded into newer generations (copy-on-write), including its on-demand day
// loads, which read only up to its tails.
func TestPublishedGenerationUnchangedByAppends(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	reader := openEquivalenceReader(t, store, true)
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	gen, ops := reader.cache.runtime.current.Load(), reader.cache.operations.current.Load()
	views := func() []byte {
		ctx := context.Background()
		snapshot, err := reader.assembleSnapshot(ctx, generationSource{reader: reader, runtime: gen, operations: ops}, gen.chain.valid, gen.warnings(), mutableEvidence{}, true, ops.warned.list())
		if err != nil {
			t.Fatal(err)
		}
		var buffer bytes.Buffer
		for _, request := range []HistoryRequest{{Range: HistoryRangeAll}, {Range: HistoryRangeAll, Limit: 500}} {
			performance, err := reader.historicalPerformance(ctx, snapshot, request)
			if err != nil {
				t.Fatal(err)
			}
			operations, err := reader.historicalOperations(ctx, snapshot, request)
			if err != nil {
				t.Fatal(err)
			}
			_ = json.NewEncoder(&buffer).Encode(performance)
			_ = json.NewEncoder(&buffer).Encode(operations)
		}
		for _, date := range []string{"2026-09-15", "2026-09-21", "2026-09-22"} {
			day, err := reader.historicalDay(ctx, snapshot, date)
			if err != nil {
				t.Fatal(err)
			}
			_ = json.NewEncoder(&buffer).Encode(day)
		}
		return buffer.Bytes()
	}
	before := views()
	rng := rand.New(rand.NewPCG(9, 9))
	open := heldDayLanePosition(store.writer)
	for round := 0; round < 6; round++ {
		appendRound(t, store, rng, round, &open)
		serveEquivalence(t, handler, "/history/day?trading_date=2026-09-22")
		serveEquivalence(t, handler, "/history/performance?range=all")
	}
	if reader.cache.runtime.current.Load() == gen || reader.cache.operations.current.Load() == ops {
		t.Fatal("the appends were not folded into newer generations")
	}
	if reader.cache.runtime.current.Load().lineage != gen.lineage {
		t.Fatal("the appends rebuilt the generation instead of continuing it")
	}
	if after := views(); !bytes.Equal(before, after) {
		t.Fatal("a later append changed the views of an earlier generation")
	}
}

// overBudgetAppend: an append that takes a warm generation past its budget
// drops the generation (freeing its memory) instead of serving it stale.
func overBudgetAppend(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	gen := reader.cache.runtime.current.Load()
	reader.cache.runtimeBudget = gen.accounted + 64
	rng := rand.New(rand.NewPCG(4, 4))
	open := heldDayLanePosition(store.writer)
	appendRound(t, store, rng, 0, &open)
	if code, body := serveRecorded(handler, "/history/bounds"); code != http.StatusServiceUnavailable || strings.TrimSpace(string(body)) != `{"error":"dashboard_unavailable"}` {
		t.Fatalf("an append over budget: %d %s", code, body)
	}
	if reader.cache.runtime.current.Load() != nil {
		t.Fatal("the generation was kept after an append took it over its budget")
	}
	if !strings.Contains(log.String(), "dashboard evidence cache over budget: runtime") {
		t.Fatalf("the journal does not name the part: %q", log.String())
	}
}

// TestOperationRevalidationFindsARowUnderANewTradingDate: a row inserted into
// a sequence gap below the tail, under a trading date the generation has no
// group for, leaves every group's count and digest unchanged; the pass's
// closing row count finds it.
func TestOperationRevalidationFindsARowUnderANewTradingDate(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	reader.cache.revalidationOperationRows = 1 << 30
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	tail := reader.cache.operations.current.Load().key.tail
	insert := func(sequence int64, id, tradingDate string) {
		execOperationLog(t, store.operationPath, fmt.Sprintf(`INSERT INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES(%d,'%s','paper','%s','agent-paper-20260922','runtime','paper-portfolio.poll-risk','succeeded',NULL,'2026-09-22T09:30:00+08:00',0,0,'{}')`, sequence, id, tradingDate))
	}
	insert(tail.seq+5, "after-gap", "2026-09-22")
	serveEquivalence(t, handler, "/history/bounds")
	gen := reader.cache.operations.current.Load()
	if gen.key.tail.seq != tail.seq+5 {
		t.Fatalf("the append was not taken: %+v", gen.key.tail)
	}
	// The tick's row count of every mode would find the insert first
	// (TestOperationLogChangesUnderTheTriggersAreFound); hide it so the
	// pass's closing count of the mode does.
	hideRowCounts(reader.cache, 0, 1)
	insert(tail.seq+2, "in-gap", "2026-10-01")
	serveEquivalence(t, handler, "/history/bounds")
	if reader.cache.operations.current.Load() != gen {
		t.Fatal("the probe saw the gap insert; the test does not isolate revalidation")
	}
	for attempt := 0; reader.cache.operations.current.Load() == gen; attempt++ {
		if attempt > 4 {
			t.Fatal("revalidation did not find the inserted row")
		}
		clock.Advance(time.Minute)
		serveEquivalence(t, handler, "/history/bounds")
		waitRevalidation(t, reader.cache)
	}
	if !strings.Contains(log.String(), "operation log has") {
		t.Fatalf("revalidation reason not logged: %q", log.String())
	}
	reader.cache.hooks.runtimeProbe, reader.cache.hooks.operationProbe, reader.cache.hooks.tickRows = nil, nil, nil
	assertCacheMatchesUncached(t, "after the gap insert", store, handler, false)
}

// TestOperationRevalidationFindsAnEditedRow: an Operation Log row edited
// underneath the triggers (with the schema change hidden from the probe) keeps
// every count; revalidation finds it by its group's chained digest.
func TestOperationRevalidationFindsAnEditedRow(t *testing.T) {
	store := historyEquivalenceStore(t, "full")
	clock := newTestClock(store.now())
	store.now = clock.Now
	var log bytes.Buffer
	reader := openEquivalenceReader(t, store, true)
	reader.cache.log = &log
	reader.cache.revalidationOperationRows = 1 << 30
	handler := Handler(reader)
	serveEquivalence(t, handler, "/history/bounds")
	gen := reader.cache.operations.current.Load()
	hidden := gen.key
	reader.cache.hooks.operationProbe = func(probe *sourceProbe) {
		probe.schemaVersion, probe.triggers = hidden.schemaVersion, hidden.triggers
	}
	execOperationLog(t, store.operationPath,
		`DROP TRIGGER operation_log_events_no_update`,
		`UPDATE operation_log_events SET error_code='edited' WHERE trading_date='2026-09-18' AND stage='paper-portfolio.close-day'`,
		`CREATE TRIGGER operation_log_events_no_update BEFORE UPDATE ON operation_log_events BEGIN SELECT RAISE(ABORT,'operation log events are append-only'); END`,
	)
	serveEquivalence(t, handler, "/history/bounds")
	if reader.cache.operations.current.Load() != gen {
		t.Fatal("the probe saw the edit; the test does not isolate revalidation")
	}
	for attempt := 0; reader.cache.operations.current.Load() == gen; attempt++ {
		if attempt > 4 {
			t.Fatal("revalidation did not find the edited row")
		}
		clock.Advance(time.Minute)
		serveEquivalence(t, handler, "/history/bounds")
		waitRevalidation(t, reader.cache)
	}
	if !strings.Contains(log.String(), `operation log rows of trading date "2026-09-18" changed`) {
		t.Fatalf("revalidation reason not logged: %q", log.String())
	}
	reader.cache.hooks.operationProbe = nil
	assertCacheMatchesUncached(t, "after the edit", store, handler, false)
}
