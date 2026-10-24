package dashboard

import (
	"context"
	"encoding/json"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// TestPortfolioProjectionUsesExchangeCycleDateAndKeepsNetPNL: a night lot
// opened on Friday 15:01 for Monday's cycle and closed on Saturday 04:50 is
// Monday's P&L. The rows come from the production writer, whose fills carry
// no Risk copy: side and contract come from the ledger lot.
func TestPortfolioProjectionUsesExchangeCycleDateAndKeepsNetPNL(t *testing.T) {
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	opened := time.Date(2026, 9, 18, 15, 1, 0, 0, zone)
	closed := time.Date(2026, 9, 19, 4, 50, 0, 0, zone)
	w := newLedgerWriter(t)
	cycle := fixtureCycle("2026-09-21")
	rows := []ledgerRow{w.initial(cycle, time.Date(2026, 9, 18, 14, 0, 0, 0, zone))}
	openRows, lot := w.open(cycle, lotSpec{lane: multidaypaper.DayLane, side: multidaypaper.Long, entry: 45_000, strategy: "night"}, opened)
	rows = append(rows, openRows...)
	rows = append(rows, w.close(cycle, lot, 45_100, closed, "session_end")...)
	rows = append(rows, w.completed(cycle, "2026-09-21", time.Date(2026, 9, 21, 13, 46, 0, 0, zone)))
	events := ledgerEvents(rows)
	next := int64(len(events) + 1)
	agent := extractAgentData(context.Background(), events, nil, "2026-09-21")
	data := withDayEvidence(dashboardData{tradingDate: "2026-09-21", runtimeChainValid: true, agent: agent}, events, nil)
	data.position = data.choosePosition()
	pnl := data.pnl()
	if len(agent.trades) != 2 || agent.trades[0].Effect != "entry" || valueOrEmpty(agent.trades[0].Side) != "Buy" || valueOrEmpty(agent.trades[0].Contract) != "TMF202610" || agent.trades[1].Effect != "exit" || agent.trades[1].RealizedPNLTWD == nil || *agent.trades[1].RealizedPNLTWD != 1000 || agent.trades[1].FeeTWD == nil || *agent.trades[1].FeeTWD != 160 {
		t.Fatalf("trades=%+v", agent.trades)
	}
	if data.position.contracts != 0 || !data.position.verified || pnl.todayNet == nil || *pnl.todayNet != 840 || pnl.cumulative == nil || *pnl.cumulative != 840 || pnl.currentUnrealized == nil || *pnl.currentUnrealized != 0 || pnl.evidenceStatus != "observed" || pnl.source != "portfolio_ledger" {
		t.Fatalf("position=%+v pnl=%+v", data.position, pnl)
	}
	legacyDetails := map[string]any{"trading_date": "2026-09-21", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []any{}, "records": []any{}, "round_trip": nil}
	legacyPayload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed", "details": legacyDetails})
	mixed := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: next, eventType: "paper.agent_session.state", payload: string(legacyPayload), createdAt: closed})
	mixedData := withDayEvidence(dashboardData{tradingDate: "2026-09-21", runtimeChainValid: true, agent: extractAgentData(context.Background(), mixed, nil, "2026-09-21")}, mixed, nil)
	mixedData.position = mixedData.choosePosition()
	mixedPNL := mixedData.pnl()
	if mixedPNL.source != "portfolio_ledger" || mixedPNL.evidenceStatus != "observed" || mixedPNL.todayNet == nil || *mixedPNL.todayNet != 840 {
		t.Fatalf("legacy broker metadata obscured Portfolio evidence: %+v", mixedPNL)
	}
	older := withDayEvidence(dashboardData{tradingDate: "2026-09-22", runtimeChainValid: true, agent: extractAgentData(context.Background(), events, nil, "2026-09-22")}, events, nil)
	older.position = older.choosePosition()
	olderPNL := older.pnl()
	if olderPNL.todayRealized != nil || olderPNL.todayFees != nil || olderPNL.todayNet != nil || olderPNL.evidenceStatus != "unavailable" || olderPNL.source != "portfolio_ledger" {
		t.Fatalf("prior Portfolio result became a new day's PnL: %+v", olderPNL)
	}
	legacyNextDetails := map[string]any{"trading_date": "2026-09-22", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []any{}, "records": []any{}, "round_trip": nil}
	legacyNextPayload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed", "details": legacyNextDetails})
	legacyNextEvents := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: next, eventType: "paper.agent_session.state", payload: string(legacyNextPayload), createdAt: time.Date(2026, 9, 22, 13, 45, 0, 0, zone)})
	legacyNext := withDayEvidence(dashboardData{tradingDate: "2026-09-22", runtimeChainValid: true, agent: extractAgentData(context.Background(), legacyNextEvents, nil, "2026-09-22")}, legacyNextEvents, nil)
	legacyNext.position = legacyNext.choosePosition()
	legacyNextPNL := legacyNext.pnl()
	if legacyNextPNL.source != "broker_profit_loss_report" || legacyNextPNL.evidenceStatus != "observed" || legacyNextPNL.todayRealized == nil || *legacyNextPNL.todayRealized != 0 {
		t.Fatalf("prior Portfolio history hid current legacy broker evidence: %+v", legacyNextPNL)
	}
	partialDetails := map[string]any{"trading_date": "2026-09-22", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []map[string]any{{"client_order_id": "agent-paper-20260922-entry"}}, "records": []any{}, "round_trip": nil}
	partialPayload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed", "details": partialDetails})
	partialEvents := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: next, eventType: "paper.agent_session.state", payload: string(partialPayload), createdAt: time.Date(2026, 9, 22, 13, 45, 0, 0, zone)})
	partialDay := withDayEvidence(dashboardData{tradingDate: "2026-09-22", runtimeChainValid: true, agent: extractAgentData(context.Background(), partialEvents, nil, "2026-09-22")}, partialEvents, nil)
	partialDay.position = partialDay.choosePosition()
	partialPNL := partialDay.pnl()
	if partialPNL.source != "broker_profit_loss_report" || partialPNL.evidenceStatus != "partial" || partialPNL.todayRealized != nil {
		t.Fatalf("prior Portfolio history hid partial legacy broker evidence: %+v", partialPNL)
	}
}
