import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, HistoricalTradeTable, LoadingBlock, Panel } from "../../components";
import { formatNumber } from "../../format";
import type { HistoricalTrade, HistoryRange } from "../../types";
import { historyStatus, PageFrame, SelectRange } from "../page-primitives";
import { useTradesData } from "../use-dashboard-data";

export function TradesPage({ refreshNonce, onSelect, selectedTradeId }: { refreshNonce: number; onSelect: (trade: HistoricalTrade) => void; selectedTradeId: string | null }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [strategy, setStrategy] = useState("");
  const [appliedRange, setAppliedRange] = useState<HistoryRange>("all");
  const [appliedStrategy, setAppliedStrategy] = useState("");
  const state = useTradesData(appliedRange, appliedStrategy, refreshNonce);
  const data = state.data;
  return (
    <PageFrame page="trades" title="交易紀錄" state={state} status={historyStatus(data)}
      toolbar={<>
        <div className="filter-row">
          <label htmlFor="trades-range">期間<SelectRange id="trades-range" value={range} setValue={setRange} /></label>
          <label htmlFor="trades-strategy">策略
            <input id="trades-strategy" type="search" placeholder="全部策略" value={strategy} onChange={(event) => setStrategy(event.target.value)} />
          </label>
          <button className="button button-primary" type="button" onClick={() => { setAppliedRange(range); setAppliedStrategy(strategy); }}>套用</button>
        </div>
        {data && <span className="toolbar-note">{data.total_records === null ? "—" : `${formatNumber(data.total_records)} 筆觀察`} · 完整 {formatNumber(data.verified_trades)} · 部分 {formatNumber(data.partial_records)}</span>}
      </>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel title="已平倉交易" height={12} info="完整交易與部分觀察分開標示；點一列查看明細。部分紀錄缺少完整成交證據，不納入績效統計。">
            <HistoricalTradeTable trades={data.trades} onSelect={onSelect} selectedId={selectedTradeId} />
          </Panel>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
