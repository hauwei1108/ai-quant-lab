package dashboard

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestPortfolioProjectionUsesExchangeCycleDateAndKeepsNetPNL(t *testing.T) {
	zone := time.FixedZone("Asia/Taipei", 8*60*60)
	opened := time.Date(2026, 9, 18, 15, 1, 0, 0, zone)
	closed := time.Date(2026, 9, 19, 4, 50, 0, 0, zone)
	position := multidaypaper.FilledPosition{
		Risk:        multidaypaper.Position{PositionID: "night-20260921-day", Lane: multidaypaper.DayLane, StrategyID: "night", StrategyVersion: "1.0.0", ContractID: "TMF202610", Side: multidaypaper.Long, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: opened, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7},
		OwnerTaskID: "night-task", EntryCycleID: "agent-paper-20260921", EntryOrderID: "agent-paper-20260921-entry", FillEvidenceSHA: strings.Repeat("a", 64), RuleSHA: strings.Repeat("b", 64), EntryPricePoints: 45_000, StopPricePoints: 44_616, CostsTWD: 160,
	}
	before := multidaypaper.AccountSnapshot{SnapshotID: "before", CapturedAt: opened, VerifiedEquityTWD: 200_000, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	afterOpen := multidaypaper.AccountSnapshot{SnapshotID: "open", CapturedAt: opened, VerifiedEquityTWD: 199_840, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{"TMF202610": 1}}
	afterClose := multidaypaper.AccountSnapshot{SnapshotID: "close", CapturedAt: closed, VerifiedEquityTWD: 200_840, EquityVerified: true, Reconciled: true, NetByContract: map[string]int{}}
	opening := multidaypaper.OpenRequest{PositionID: position.Risk.PositionID, Lane: position.Risk.Lane, StrategyID: position.Risk.StrategyID, StrategyVersion: position.Risk.StrategyVersion, ContractID: position.Risk.ContractID, Side: position.Risk.Side, Contracts: 1, PlannedLossTWD: 4000, OpenedAt: opened, MaximumHoldingDays: 1, EntryRegime: "Bull", RegimePolicy: multidaypaper.IgnoreRegimeAfterEntry, RegimeConfidenceThreshold: .7}
	close := multidaypaper.CloseConfirmation{Lane: multidaypaper.DayLane, PositionID: position.Risk.PositionID, EntryOrderID: position.EntryOrderID, CloseOrderID: "agent-paper-20260921-exit", FillEvidenceSHA: strings.Repeat("c", 64), FilledQuantity: 1, FilledAt: closed, ExitPricePoints: 45_100, Reason: "session_end", After: afterClose}
	openLedger := opsruntime.PortfolioLedger{Revision: 2, State: multidaypaper.Ledger{Positions: []multidaypaper.FilledPosition{position}, AccountHighWaterTWD: 200_000}}
	closedLedger := opsruntime.PortfolioLedger{Revision: 3, State: multidaypaper.Ledger{RealizedPNLTWD: 840, AccountHighWaterTWD: 200_840}}
	events := []runtimeEvent{
		portfolioDashboardEvent(t, 1, opened, "confirmed_open", openLedger, opsruntime.PortfolioLedgerUpdate{CycleID: "agent-paper-20260921", Open: &opsruntime.PortfolioOpenConfirmation{Before: before, Request: opening, After: afterOpen, Fill: position}}),
		portfolioDashboardEvent(t, 2, closed, "confirmed_close", closedLedger, opsruntime.PortfolioLedgerUpdate{CycleID: "agent-paper-20260921", Close: &close}),
		portfolioDashboardEvent(t, 3, time.Date(2026, 9, 21, 13, 45, 0, 0, zone), "completed_trading_date", opsruntime.PortfolioLedger{Revision: 4, State: closedLedger.State}, opsruntime.PortfolioLedgerUpdate{CycleID: "agent-paper-20260921", TradingDate: "2026-09-21"}),
	}
	agent := extractAgentData(context.Background(), events, nil, "2026-09-21")
	data := withDayEvidence(dashboardData{tradingDate: "2026-09-21", runtimeChainValid: true, agent: agent}, events, nil)
	data.position = data.choosePosition()
	pnl := data.pnl()
	if len(agent.trades) != 2 || agent.trades[0].Effect != "entry" || agent.trades[1].Effect != "exit" || agent.trades[1].RealizedPNLTWD == nil || *agent.trades[1].RealizedPNLTWD != 1000 || agent.trades[1].FeeTWD == nil || *agent.trades[1].FeeTWD != 160 {
		t.Fatalf("trades=%+v", agent.trades)
	}
	if data.position.contracts != 0 || !data.position.verified || pnl.todayNet == nil || *pnl.todayNet != 840 || pnl.cumulative == nil || *pnl.cumulative != 840 || pnl.currentUnrealized == nil || *pnl.currentUnrealized != 0 || pnl.evidenceStatus != "observed" || pnl.source != "portfolio_ledger" {
		t.Fatalf("position=%+v pnl=%+v", data.position, pnl)
	}
	legacyDetails := map[string]any{"trading_date": "2026-09-21", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []any{}, "records": []any{}, "round_trip": nil}
	legacyPayload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed", "details": legacyDetails})
	mixed := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: 4, eventType: "paper.agent_session.state", payload: string(legacyPayload), createdAt: closed})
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
	legacyNextEvents := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: 4, eventType: "paper.agent_session.state", payload: string(legacyNextPayload), createdAt: time.Date(2026, 9, 22, 13, 45, 0, 0, zone)})
	legacyNext := withDayEvidence(dashboardData{tradingDate: "2026-09-22", runtimeChainValid: true, agent: extractAgentData(context.Background(), legacyNextEvents, nil, "2026-09-22")}, legacyNextEvents, nil)
	legacyNext.position = legacyNext.choosePosition()
	legacyNextPNL := legacyNext.pnl()
	if legacyNextPNL.source != "broker_profit_loss_report" || legacyNextPNL.evidenceStatus != "observed" || legacyNextPNL.todayRealized == nil || *legacyNextPNL.todayRealized != 0 {
		t.Fatalf("prior Portfolio history hid current legacy broker evidence: %+v", legacyNextPNL)
	}
	partialDetails := map[string]any{"trading_date": "2026-09-22", "ledger_available": true, "ambiguous_cycle_tags": false, "simulation": true, "production_accessed": false, "read_only": true, "source_operation": "list_profit_loss_and_list_trades", "strategy_attribution": "not_inferred", "fills": []map[string]any{{"client_order_id": "agent-paper-20260922-entry"}}, "records": []any{}, "round_trip": nil}
	partialPayload, _ := json.Marshal(map[string]any{"agent_paper_state_schema_version": 1, "state": "broker_profit_loss_observed", "details": partialDetails})
	partialEvents := append(append([]runtimeEvent{}, events...), runtimeEvent{sequence: 4, eventType: "paper.agent_session.state", payload: string(partialPayload), createdAt: time.Date(2026, 9, 22, 13, 45, 0, 0, zone)})
	partialDay := withDayEvidence(dashboardData{tradingDate: "2026-09-22", runtimeChainValid: true, agent: extractAgentData(context.Background(), partialEvents, nil, "2026-09-22")}, partialEvents, nil)
	partialDay.position = partialDay.choosePosition()
	partialPNL := partialDay.pnl()
	if partialPNL.source != "broker_profit_loss_report" || partialPNL.evidenceStatus != "partial" || partialPNL.todayRealized != nil {
		t.Fatalf("prior Portfolio history hid partial legacy broker evidence: %+v", partialPNL)
	}
}

func portfolioDashboardEvent(t *testing.T, sequence int64, at time.Time, reason string, ledger opsruntime.PortfolioLedger, transition opsruntime.PortfolioLedgerUpdate) runtimeEvent {
	t.Helper()
	raw, err := json.Marshal(map[string]any{"portfolio_ledger_schema_version": 1, "ledger": ledger, "reason": reason, "source_sha256": strings.Repeat("d", 64), "transition": transition})
	if err != nil {
		t.Fatal(err)
	}
	return runtimeEvent{sequence: sequence, eventID: "portfolio-" + reason, eventType: "paper.portfolio_ledger", cycleID: "agent-paper-20260921", payload: string(raw), createdAt: at}
}
