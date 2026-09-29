package dashboard

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

type dashboardContractFixture struct {
	SchemaVersion         int             `json:"schema_version"`
	HistoricalDay         json.RawMessage `json:"historical_day"`
	HistoricalPerformance json.RawMessage `json:"historical_performance"`
	HistoricalTrades      json.RawMessage `json:"historical_trades"`
	HistoricalStrategies  json.RawMessage `json:"historical_strategies"`
	HistoricalOperations  json.RawMessage `json:"historical_operations"`
}

func TestDashboardReadModelContractFixture(t *testing.T) {
	path := filepath.Join("..", "..", "frontend", "contract", "dashboard-read-model-v1.json")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var fixture dashboardContractFixture
	if err = json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	if fixture.SchemaVersion != SchemaVersion {
		t.Fatalf("fixture schema=%d want=%d", fixture.SchemaVersion, SchemaVersion)
	}

	var day HistoricalDayResponse
	var performance HistoricalPerformanceResponse
	var trades HistoricalTradesResponse
	var strategies HistoricalStrategiesResponse
	var operations HistoricalOperationsResponse
	for _, value := range []any{&day, &performance, &trades, &strategies, &operations} {
		var payload json.RawMessage
		switch typed := value.(type) {
		case *HistoricalDayResponse:
			payload = fixture.HistoricalDay
		case *HistoricalPerformanceResponse:
			payload = fixture.HistoricalPerformance
		case *HistoricalTradesResponse:
			payload = fixture.HistoricalTrades
		case *HistoricalStrategiesResponse:
			payload = fixture.HistoricalStrategies
		case *HistoricalOperationsResponse:
			payload = fixture.HistoricalOperations
		default:
			t.Fatalf("unexpected contract receiver %T", typed)
		}
		if err = json.Unmarshal(payload, value); err != nil {
			t.Fatalf("contract unmarshal %T: %v", value, err)
		}
	}

	if day.Mode != ModePaper || day.Today.Position.StopPriceTWD != nil || day.Trades.PartialRecords == nil || *day.Trades.PartialRecords != 1 {
		t.Fatalf("day contract=%+v", day)
	}
	if day.Today.Selection == nil || day.Today.Selection.SelectorVersion == nil || *day.Today.Selection.SelectorVersion != "2.0.0" || day.PNL.EvidenceStatus != "partial" {
		t.Fatalf("selection or P&L evidence contract=%+v %+v", day.Today.Selection, day.PNL)
	}
	if performance.Metrics.NetRealizedPNLTWD != nil {
		t.Fatalf("fixture must preserve unavailable realized P&L")
	}
	if trades.TotalRecords == nil || strategies.UnknownStrategyRecords == nil || operations.TotalRecords == nil {
		t.Fatalf("history counts lost null-or-number contract")
	}

	assertJSONKeys(t, marshalContract(t, day), "historical_day", "schema_version", "mode", "trading_date", "unknown_fields", "data_status", "data_message", "today", "position", "pnl", "trades", "timeline", "system_status", "session", "review", "latest_review")
	assertJSONKeys(t, marshalContract(t, day.Today), "historical_day.today", "selection", "decision", "execution")
	assertJSONKeys(t, marshalContract(t, day.PNL), "historical_day.pnl", "today_realized_pnl_twd", "today_fees_twd", "evidence_status", "evidence_message", "source")
	assertJSONKeys(t, marshalContract(t, performance), "historical_performance", "schema_version", "mode", "range", "data_status", "unknown_fields", "metrics", "daily")
	assertJSONKeys(t, marshalContract(t, trades), "historical_trades", "schema_version", "mode", "range", "data_status", "unknown_fields", "trades", "total_records", "verified_trades", "partial_records")
	assertJSONKeys(t, marshalContract(t, strategies), "historical_strategies", "schema_version", "mode", "range", "data_status", "unknown_fields", "strategies", "unknown_strategy_records")
	assertJSONKeys(t, marshalContract(t, operations), "historical_operations", "schema_version", "mode", "range", "data_status", "unknown_fields", "events", "total_records")
}

func marshalContract(t *testing.T, value any) []byte {
	t.Helper()
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}

func assertJSONKeys(t *testing.T, raw []byte, location string, keys ...string) {
	t.Helper()
	var value map[string]json.RawMessage
	if err := json.Unmarshal(raw, &value); err != nil {
		t.Fatal(err)
	}
	for _, key := range keys {
		if _, ok := value[key]; !ok {
			t.Fatalf("%s lost JSON key %q", location, key)
		}
	}
}
