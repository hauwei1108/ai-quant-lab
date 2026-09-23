import fixture from "../contract/dashboard-read-model-v1.json";
import type { HistoricalDayResponse, HistoricalPerformanceResponse, HistoricalTradesResponse, HistoricalStrategiesResponse, HistoricalOperationsResponse } from "../src/types";

export const scenarios = ["incomplete", "cash", "completed", "error"] as const;
export type Scenario = typeof scenarios[number];
type Dataset = {
  historical_day: HistoricalDayResponse;
  historical_performance: HistoricalPerformanceResponse;
  historical_trades: HistoricalTradesResponse;
  historical_strategies: HistoricalStrategiesResponse;
  historical_operations: HistoricalOperationsResponse;
};

// One existing synthetic contract fixture; no account, database, or network reader.
export function scenarioData(scenario: Scenario): Dataset {
  const data = structuredClone(fixture) as Dataset;
  const day = data.historical_day;
  const performance = data.historical_performance;
  data.historical_trades = { ...day.trades, range: "all" };
  if (scenario === "incomplete" || scenario === "error") {
    day.today.status = "incomplete";
    day.today.execution.message = "合成情境：交易尚未完成，損益仍未知";
    return data;
  }
  const cash = scenario === "cash";
  const gross = cash ? 0 : 2400;
  const fees = cash ? 0 : 80;
  const net = gross - fees;
  const flat = { ...day.position.position, contracts: 0, direction: null, unrealized_pnl_twd: 0, verified: true };
  day.data_status = "complete";
  day.data_message = "合成情境：資料完整";
  day.unknown_fields = [];
  day.today.status = cash ? "cash" : "completed";
  day.today.execution.message = cash ? "合成情境：策略空手，日盤流程已完成" : "合成情境：交易、平倉與對帳已完成";
  if (day.today.selection && cash) {
    day.today.selection.proposal_action = "cash";
    day.today.selection.candidate_strategy_id = null;
    day.today.selection.candidate_strategy_version = null;
    day.today.selection.regime = null;
    day.today.selection.rationale = "合成情境：目前市場狀態沒有符合硬條件的策略。";
  }
  if (day.today.decision) { day.today.decision.action = cash ? "cash" : "enter"; day.today.decision.side = cash ? "" : "Buy"; }
  day.today.position = flat;
  day.position.position = flat;
  day.today.system_status = { status: "normal", reasons: [] };
  day.system_status.status = "normal";
  day.system_status.reasons = [];
  Object.assign(day.pnl, { today_realized_pnl_twd: gross, today_fees_twd: fees, today_net_pnl_twd: net,
    cumulative_realized_pnl_twd: gross, cumulative_fees_twd: fees, cumulative_pnl_twd: net, current_unrealized_pnl_twd: 0,
    evidence_status: "observed", evidence_message: cash ? "券商模擬帳本已確認本日沒有成交，已實現損益為 NT$0" : "已由券商模擬成交與費稅報告核對本日損益",
    source: "broker_profit_loss_report", unknown_fields: [] });
  Object.assign(day.session, { state: "flat", position: flat, today_realized_pnl_twd: gross, today_fees_twd: fees,
    next_expected_action: "session_complete", holding_since: null, distance_to_stop_points: null, unknown_fields: [] });
  day.session.risk.position_contracts = 0;
  day.session.risk.stop_active = false;
  day.session.orders = [];
  day.session.price_series = [];
  const trades = cash ? [] : [{ ...day.trades.trades[0], contract: "TMF202609", entry_price_twd: 45000,
    exit_at: "2026-08-26T13:43:00+08:00", exit_price_twd: 45240, realized_pnl_twd: gross, fee_twd: fees,
    net_pnl_twd: net, result: "profit", completeness: "complete" as const, verified: true, unknown_fields: [] }];
  Object.assign(day.trades, { trades, total_records: trades.length, verified_trades: trades.length, partial_records: 0, data_status: "complete", unknown_fields: [] });
  data.historical_trades = { ...day.trades, range: "all" };
  Object.assign(performance.metrics, { realized_pnl_twd: gross, fees_twd: fees, net_realized_pnl_twd: net,
    cumulative_realized_pnl_twd: gross, cumulative_fees_twd: fees, cumulative_net_realized_pnl_twd: net,
    current_unrealized_pnl_twd: 0, total_trades: trades.length, verified_trades: trades.length, partial_records: 0,
    winning_trades: trades.length, losing_trades: 0, flat_trades: 0, win_rate: cash ? null : 1,
    average_win_twd: cash ? null : net });
  performance.observations = { observed_days: 1, completed_days: 1, failed_days: 0, cash_days: cash ? 1 : 0, known_pnl_days: 1 };
  performance.daily = [{ trading_date: day.trading_date, data_status: "complete", realized_pnl_twd: gross,
    fees_twd: fees, net_realized_pnl_twd: net, cumulative_net_realized_pnl_twd: net, verified_trades: trades.length, partial_records: 0 }];
  return data;
}
