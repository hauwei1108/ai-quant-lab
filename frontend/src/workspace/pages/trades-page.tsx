import {
  DataStatusNotice,
  EmptyBlock,
  ErrorBlock,
  HistoricalTradeTable,
  LoadingBlock,
  Panel,
} from "../../components";
import { formatNumber } from "../../format";
import type {
  HistoricalTrade,
  HistoricalTradesResponse,
  HistoryRange,
} from "../../types";
import type { AsyncState, Tab } from "../types";
import { SelectRange, TabPanel } from "../page-primitives";

export function TradesPanel({
  active,
  state,
  range,
  setRange,
  strategy,
  setStrategy,
  onApply,
  onSelect,
}: {
  active: boolean;
  state: AsyncState<HistoricalTradesResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  strategy: string;
  setStrategy: (value: string) => void;
  onApply: () => void;
  onSelect: (trade: HistoricalTrade) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-trades" tab="trades" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Trade ledger</div>
          <h2>交易紀錄</h2>
          <p className="page-description">
            完整交易與部分觀察分開標示；點擊一列查看細節。
          </p>
        </div>
        <div className="filter-row">
          <label htmlFor="trades-range">
            期間
            <SelectRange id="trades-range" value={range} setValue={setRange} />
          </label>
          <label htmlFor="trades-strategy">
            策略
            <input
              id="trades-strategy"
              type="search"
              placeholder="全部策略"
              value={strategy}
              onChange={(event) => setStrategy(event.target.value)}
            />
          </label>
          <button
            className="button button-primary"
            type="button"
            onClick={onApply}
          >
            套用
          </button>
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
            <div className="table-summary">
              <span>
                {data.total_records === null
                  ? "—"
                  : `${formatNumber(data.total_records)} 筆觀察`}
              </span>
              <span className="muted">
                完整 {formatNumber(data.verified_trades)} · 部分{" "}
                {formatNumber(data.partial_records)}
              </span>
            </div>
            <HistoricalTradeTable trades={data.trades} onSelect={onSelect} />
          </Panel>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}
