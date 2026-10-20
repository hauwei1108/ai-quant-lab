import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, LoadingBlock, OperationTable, Panel } from "../../components";
import { formatNumber } from "../../format";
import type { HistoryRange } from "../../types";
import { PageFrame, SelectRange } from "../page-primitives";
import { useLogsData } from "../use-dashboard-data";

// Logs reads the existing /history/operations data; there is no separate log API yet.
export function LogsPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const state = useLogsData(range, refreshNonce);
  const data = state.data;
  return (
    <PageFrame page="logs" eyebrow="Logs · technical drill-down" title="執行日誌" description="這裡才顯示技術事件與錯誤代碼；首頁只保留白話狀態。" state={state}
      actions={<div className="filter-row single-filter">
        <label htmlFor="logs-range">期間<SelectRange id="logs-range" value={range} setValue={setRange} /></label>
      </div>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel>
            <div className="table-summary">
              <span>{data.total_records === null ? "—" : `${formatNumber(data.total_records)} 個流程事件`}</span>
              <span className="muted">技術錯誤只在此處展開</span>
            </div>
            <OperationTable events={data.events} />
          </Panel>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
