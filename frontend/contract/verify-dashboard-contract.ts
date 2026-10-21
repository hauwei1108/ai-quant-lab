import fixture from "./dashboard-read-model-v2.json";
import { assertDashboardContractFixture } from "../src/contract";
import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  LogsResponse,
  PortfolioEquityResponse,
  PortfolioPositionsResponse,
  StatusResponse,
} from "../src/types";

assertDashboardContractFixture(fixture);

const day: HistoricalDayResponse = fixture.historical_day;
const performance: HistoricalPerformanceResponse =
  fixture.historical_performance;
const trades: HistoricalTradesResponse = fixture.historical_trades;
const strategies: HistoricalStrategiesResponse = fixture.historical_strategies;
const operations: HistoricalOperationsResponse = fixture.historical_operations;
const positions: PortfolioPositionsResponse = fixture.portfolio_positions;
// The pending order and the last verified state are null in the main example; these
// cases give the type checker their fields.
const positionCases: PortfolioPositionsResponse[] = fixture.portfolio_positions_cases;
if (!positionCases.some((value) => value.pending_order !== null) || !positionCases.some((value) => value.last_verified_state !== null))
  throw new Error("the positions cases must show a pending order and a last verified state");
const equity: PortfolioEquityResponse = fixture.portfolio_equity;
const status: StatusResponse = fixture.status;
const logs: LogsResponse = fixture.logs;

console.log(
  "dashboard contract v" +
    fixture.schema_version +
    ": " +
    day.mode +
    " " +
    performance.range +
    " " +
    trades.range +
    " " +
    strategies.range +
    " " +
    operations.range +
    " positions " +
    positions.status +
    " equity " +
    equity.points.length +
    " points, status " +
    status.clock.current_trading_date +
    ", logs " +
    logs.rows.length +
    " rows",
);
