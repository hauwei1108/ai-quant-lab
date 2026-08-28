import {
  DataStatusNotice,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  Panel,
} from "../../components";
import {
  formatMoney,
  formatNumber,
  formatPercent,
  formatTime,
  pnlTone,
} from "../../format";
import type {
  HistoricalStrategiesResponse,
  HistoryRange,
  StrategyPerformance,
} from "../../types";
import type { AsyncState, Tab } from "../types";
import { SelectRange, TabPanel } from "../page-primitives";

export function StrategiesPanel({
  active,
  state,
  range,
  setRange,
}: {
  active: boolean;
  state: AsyncState<HistoricalStrategiesResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-strategies" tab="strategies" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Strategy pool</div>
          <h2>策略表現</h2>
          <p className="page-description">
            只列出有保存使用紀錄的策略；沒有結果不代表表現為零。
          </p>
        </div>
        <div className="filter-row single-filter">
          <label htmlFor="strategies-range">
            期間
            <SelectRange
              id="strategies-range"
              value={range}
              setValue={setRange}
            />
          </label>
        </div>
      </div>
      {state.loading && !data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : data ? (
        <>
          <DataStatusNotice
            status={data.data_status}
            message={data.data_message}
            missingDates={data.missing_dates}
          />
          <Panel>
            {data.strategies.length > 0 ? (
              <StrategyTable strategies={data.strategies} />
            ) : (
              <EmptyBlock message="目前沒有可比較的策略使用資料" />
            )}
          </Panel>
          {data.unknown_strategy_records !== null &&
            data.unknown_strategy_records > 0 && (
              <div className="callout callout-muted">
                有 {data.unknown_strategy_records}{" "}
                筆交易沒有可靠的策略身分，因此沒有放進策略比較。
              </div>
            )}
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function StrategyTable({ strategies }: { strategies: StrategyPerformance[] }) {
  return (
    <div className="table-wrap">
      <table className="data-table strategies-table" aria-label="策略表現">
        <thead>
          <tr>
            <th>策略</th>
            <th>使用次數</th>
            <th>完整交易</th>
            <th>損益</th>
            <th>勝率</th>
            <th>回撤</th>
            <th>最近使用</th>
          </tr>
        </thead>
        <tbody>
          {strategies.map((strategy) => (
            <tr
              key={`${strategy.strategy_id}-${strategy.strategy_version ?? "unknown"}`}
            >
              <td>
                <strong>{strategy.strategy_id || "未確認"}</strong>
                {strategy.strategy_version && (
                  <span className="table-subline">
                    {strategy.strategy_version}
                  </span>
                )}
              </td>
              <td>{formatNumber(strategy.usage_count)}</td>
              <td>
                {formatNumber(strategy.verified_trades)}
                <span className="table-subline">
                  部分 {formatNumber(strategy.partial_records)}
                </span>
              </td>
              <td className={`pnl-${pnlTone(strategy.net_realized_pnl_twd)}`}>
                {formatMoney(strategy.net_realized_pnl_twd)}
              </td>
              <td>{formatPercent(strategy.win_rate)}</td>
              <td>{formatMoney(strategy.max_realized_drawdown_twd, false)}</td>
              <td>{formatTime(strategy.last_used_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
