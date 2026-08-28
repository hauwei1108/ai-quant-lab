import {
  DataStatusNotice,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  OperationTable,
  Panel,
} from "../../components";
import { formatNumber } from "../../format";
import type { HistoricalOperationsResponse, HistoryRange } from "../../types";
import type { AsyncState, Tab } from "../types";
import { SelectRange, TabPanel } from "../page-primitives";

export function OperationsPanel({
  active,
  state,
  range,
  setRange,
}: {
  active: boolean;
  state: AsyncState<HistoricalOperationsResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-operations" tab="operations" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Operations · technical drill-down</div>
          <h2>執行流程</h2>
          <p className="page-description">
            這裡才顯示技術事件與錯誤代碼；首頁只保留白話狀態。
          </p>
        </div>
        <div className="filter-row single-filter">
          <label htmlFor="operations-range">
            期間
            <SelectRange
              id="operations-range"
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
            <div className="table-summary">
              <span>
                {data.total_records === null
                  ? "—"
                  : `${formatNumber(data.total_records)} 個流程事件`}
              </span>
              <span className="muted">技術錯誤只在此處展開</span>
            </div>
            <OperationTable events={data.events} />
          </Panel>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}
