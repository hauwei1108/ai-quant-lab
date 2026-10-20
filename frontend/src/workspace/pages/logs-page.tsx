import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, LoadingBlock, OperationTable, Panel } from "../../components";
import { formatNumber } from "../../format";
import type { HistoryRange } from "../../types";
import { historyStatus, PageFrame, SelectRange } from "../page-primitives";
import { useLogsData } from "../use-dashboard-data";

// Logs reads the existing /history/operations data; there is no separate log API yet.
export function LogsPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const state = useLogsData(range, refreshNonce);
  const data = state.data;
  return (
    <PageFrame page="logs" title="執行日誌" state={state} status={historyStatus(data)}
      toolbar={<>
        <div className="filter-row single-filter">
          <label htmlFor="logs-range">期間<SelectRange id="logs-range" value={range} setValue={setRange} /></label>
        </div>
        {data && <span className="toolbar-note">{data.total_records === null ? "—" : `${formatNumber(data.total_records)} 個流程事件`}</span>}
      </>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel title="流程事件" height={12} info="技術事件與錯誤代碼只在這裡展開；首頁只保留白話狀態。資料只有開始、成功、失敗、略過四種狀態。">
            <OperationTable events={data.events} />
          </Panel>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
