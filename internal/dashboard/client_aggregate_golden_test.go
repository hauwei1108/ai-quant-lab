package dashboard

import (
	"bytes"
	"encoding/json"
	"os"
	"reflect"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// clientAggregateGolden is the Go-served performance and trades the frontend
// aggregation (frontend/src/charts/aggregate.ts) reconciles with the server's
// metrics in frontend/tests/aggregate.spec.ts. It is regenerated only with
// AIQL_DASHBOARD_UPDATE_CLIENT_GOLDEN=1.
const clientAggregateGolden = "../../frontend/tests/fixtures/go-history.json"

// strategyTrip writes a day-lane round trip of strategy on a September
// trading day, opened at openHour and closed at closeHour.
func (f *ledgerFixture) strategyTrip(day int, strategy string, side multidaypaper.Side, entry, exit float64, openHour, closeHour int) {
	date := septemberAt(day, 0, 0).Format(time.DateOnly)
	rows, position := f.w.ledger.open(fixtureCycle(date), lotSpec{lane: multidaypaper.DayLane, side: side, strategy: strategy, entry: entry}, septemberAt(day, openHour, 0))
	f.w.rows(rows...)
	f.w.close(date, position, exit, septemberAt(day, closeHour, 0))
}

// TestClientAggregationGolden serves /history/performance and /history/trades
// for a ledger of two strategies: a legacy trade before the ledger, a closed
// day with a win of each and a flat trip, an idle-flat day, a closed day with
// a loss, a day_not_closed day with a closed trip on it, known days after it
// and an open lot on the current day.
func TestClientAggregationGolden(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.agentState("agent-paper-20260910", "agent_entry_reconciled", map[string]any{"client_order_id": "legacy-entry", "state": "filled", "side": "Buy"}, septemberAt(10, 9, 0))
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.strategyTrip(14, "tmf-golden-alpha", multidaypaper.Long, 23000, 23050, 9, 10)
	f.strategyTrip(14, "tmf-golden-beta", multidaypaper.Short, 23100, 23080, 11, 12)
	f.w.completed("2026-09-14", septemberAt(14, 13, 46))
	// 09-15: no rows (idle_flat).
	f.strategyTrip(16, "tmf-golden-alpha", multidaypaper.Long, 23000, 23016, 9, 10)
	f.strategyTrip(16, "tmf-golden-beta", multidaypaper.Long, 23000, 22980, 11, 12)
	f.w.completed("2026-09-16", septemberAt(16, 13, 46))
	// 09-17: a closed trip, then an open intent still pending at the end of the day (day_not_closed).
	f.strategyTrip(17, "tmf-golden-alpha", multidaypaper.Long, 23000, 22990, 9, 10)
	f.w.rows(f.w.ledger.intentOpen(fixtureCycle("2026-09-17"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, strategy: "tmf-golden-beta", entry: 23000}, septemberAt(17, 13, 30))...)
	f.w.rows(f.w.ledger.cancel(fixtureCycle("2026-09-18"), septemberAt(18, 8, 50), false))
	// 09-18 and 09-21: closed after the cascade started.
	f.strategyTrip(18, "tmf-golden-beta", multidaypaper.Long, 23000, 23100, 9, 10)
	f.w.completed("2026-09-18", septemberAt(18, 13, 46))
	f.strategyTrip(21, "tmf-golden-alpha", multidaypaper.Short, 23000, 22950, 9, 10)
	f.w.completed("2026-09-21", septemberAt(21, 13, 46))
	// 09-22: the current cycle day, with an open lot.
	rows, _ := f.w.ledger.open(fixtureCycle("2026-09-22"), lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, strategy: "tmf-golden-alpha", entry: 23000}, septemberAt(22, 9, 0))
	f.w.rows(rows...)
	handler := Handler(f.reader(septemberAt(22, 10, 0), ModePaper))

	got := map[string]any{}
	for key, target := range map[string]string{"performance": "/history/performance?range=all", "trades": "/history/trades?range=all&limit=500"} {
		var value any
		if err := json.Unmarshal(serveEquivalence(t, handler, target), &value); err != nil {
			t.Fatal(err)
		}
		got[key] = value
	}
	metrics := got["performance"].(map[string]any)["metrics"].(map[string]any)
	if metrics["first_unknown_trading_date"] != "2026-09-17" || metrics["known_through_trading_date"] != "2026-09-16" {
		t.Fatalf("the fixture must cascade from 09-17: %v", metrics)
	}
	if os.Getenv("AIQL_DASHBOARD_UPDATE_CLIENT_GOLDEN") == "1" {
		var buffer bytes.Buffer
		encoder := json.NewEncoder(&buffer)
		encoder.SetIndent("", "  ")
		encoder.SetEscapeHTML(false)
		if err := encoder.Encode(got); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(clientAggregateGolden, buffer.Bytes(), 0o644); err != nil {
			t.Fatal(err)
		}
		return
	}
	raw, err := os.ReadFile(clientAggregateGolden)
	if err != nil {
		t.Fatal(err)
	}
	var want map[string]any
	if err := json.Unmarshal(raw, &want); err != nil {
		t.Fatal(err)
	}
	for _, key := range []string{"performance", "trades"} {
		if !reflect.DeepEqual(want[key], got[key]) {
			wantJSON, _ := json.Marshal(want[key])
			gotJSON, _ := json.Marshal(got[key])
			t.Fatalf("%s differs from %s; regenerate it with AIQL_DASHBOARD_UPDATE_CLIENT_GOLDEN=1\nwant %s\n got %s", key, clientAggregateGolden, wantJSON, gotJSON)
		}
	}
	if len(want) != len(got) {
		t.Fatalf("%s has keys %v", clientAggregateGolden, want)
	}
}
