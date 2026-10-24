package dashboard

import (
	"context"
	"database/sql"
	"reflect"
	"testing"
	"time"
)

func TestProjectionMetadataPreservesTradingDatesAndPNLEvidence(t *testing.T) {
	at := time.Date(2026, 9, 24, 7, 25, 0, 0, taipei)
	report := string(encodeJSONWithoutHTML(map[string]any{
		"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed",
		"details": map[string]any{"trading_date": "2026-09-23", "ledger_available": true, "fills": []any{}, "records": []any{}, "source_operation": "list_profit_loss_and_list_trades", "simulation": true, "production_accessed": false, "read_only": true, "strategy_attribution": "not_inferred"},
	}))
	cases := []runtimeEvent{
		{eventType: "paper.agent_session.state", payload: report, createdAt: at},
		{eventType: "paper.agent_session.state", payload: "{invalid", createdAt: at},
		{eventType: "paper.agent_session.state", payload: "{}", createdAt: at},
		{eventType: "paper.daily_selection.requested", payload: `{"trading_date":"2026-09-23"}`, createdAt: at},
		{eventType: "paper.agent_session.day_result", payload: `{"result":{"trading_date":"2026-09-23"}}`, createdAt: at},
		{eventType: "paper.portfolio_ledger", cycleID: "agent-paper-20260923", payload: "{}", createdAt: at},
		{},
	}
	for index, original := range cases {
		prepared := original
		prepared.projection = prepareEventProjection(original)
		if !reflect.DeepEqual(runtimeEventDates(prepared), runtimeEventDates(original)) || dailySelectionEventDate(prepared) != dailySelectionEventDate(original) {
			t.Fatalf("event %d changed logical trading date", index)
		}
		for _, date := range []string{"2026-09-23", "2026-09-24", ""} {
			if runtimeEventBelongsToDate(prepared, date) != runtimeEventBelongsToDate(original, date) {
				t.Fatalf("event %d changed membership for %s", index, date)
			}
		}
		before, beforeOK := brokerProfitLossFromEvent(original)
		after, afterOK := brokerProfitLossFromEvent(prepared)
		if beforeOK != afterOK || !reflect.DeepEqual(before, after) {
			t.Fatalf("event %d changed P&L evidence", index)
		}
	}
}

func TestProjectionCacheDoesNotHideNewEvidenceOrBrokenIntegrity(t *testing.T) {
	path := newCanonicalRuntimeDB(t)
	insertRuntimeAuditRecords(t, path, validAuditRecords(t))
	reader, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: path})
	if err != nil {
		t.Fatal(err)
	}
	defer reader.Close()
	all := HistoryRequest{Range: HistoryRangeAll}
	first, err := reader.HistoricalPerformance(context.Background(), all)
	if err != nil || valueOrEmpty(first.AvailableTo) == "2026-09-24" {
		t.Fatalf("first=%+v err=%v", first.HistoryMeta, err)
	}
	insertRuntimeEvent(t, path, runtimeEvent{eventID: "new-observation", eventType: "paper.agent_session.state", payload: "{}", createdAt: time.Date(2026, 9, 24, 9, 0, 0, 0, taipei)})
	next, err := reader.HistoricalPerformance(context.Background(), all)
	if err != nil || valueOrEmpty(next.AvailableTo) != "2026-09-24" || valueOrEmpty(next.AvailableFrom) != valueOrEmpty(first.AvailableFrom) {
		t.Fatalf("new request reused a stale projection: %+v %v", next.HistoryMeta, err)
	}
	// Append an invalid chain record only in this synthetic database.
	writer, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer writer.Close()
	if _, err = writer.Exec("INSERT INTO runtime_events(event_id,event_type,payload_json,event_hash,created_at) VALUES(?,?,?,?,?)", "invalid-chain", "test.invalid", "{}", "invalid", "2026-09-24T10:00:00+08:00"); err != nil {
		t.Fatal(err)
	}
	writer.Close()
	broken, err := reader.HistoricalPerformance(context.Background(), all)
	if err != nil {
		t.Fatal(err)
	}
	found := false
	for _, field := range broken.UnknownFields {
		found = found || field == "history.runtime_evidence_integrity"
	}
	if !found {
		t.Fatal("cached projections hid a broken source hash chain")
	}
}
