import fixture from "./dashboard-read-model-v2.json";
import { assertDashboardContractFixture } from "../src/contract";
import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
} from "../src/types";

assertDashboardContractFixture(fixture);

const day: HistoricalDayResponse = fixture.historical_day;
const performance: HistoricalPerformanceResponse =
  fixture.historical_performance;
const trades: HistoricalTradesResponse = fixture.historical_trades;
const strategies: HistoricalStrategiesResponse = fixture.historical_strategies;
const operations: HistoricalOperationsResponse = fixture.historical_operations;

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
    operations.range,
);
