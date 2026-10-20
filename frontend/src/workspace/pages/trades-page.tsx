import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, HistoricalTradeTable, LoadingBlock, Panel } from "../../components";
import { formatNumber } from "../../format";
import type { HistoricalTrade, HistoryRange } from "../../types";
import { PageFrame, SelectRange } from "../page-primitives";
import { useTradesData } from "../use-dashboard-data";

export function TradesPage({ refreshNonce, onSelect }: { refreshNonce: number; onSelect: (trade: HistoricalTrade) => void }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [strategy, setStrategy] = useState("");
  const [appliedRange, setAppliedRange] = useState<HistoryRange>("all");
  const [appliedStrategy, setAppliedStrategy] = useState("");
  const state = useTradesData(appliedRange, appliedStrategy, refreshNonce);
  const data = state.data;
  return (
    <PageFrame page="trades" eyebrow="Trade ledger" title="交易紀錄" description="完整交易與部分觀察分開標示；點擊一列查看細節。" state={state}
      actions={<div className="filter-row">
        <label htmlFor="trades-range">期間<SelectRange id="trades-range" value={range} setValue={setRange} /></label>
        <label htmlFor="trades-strategy">策略
          <input id="trades-strategy" type="search" placeholder="全部策略" value={strategy} onChange={(event) => setStrategy(event.target.value)} />
        </label>
        <button className="button button-primary" type="button" onClick={() => { setAppliedRange(range); setAppliedStrategy(strategy); }}>套用</button>
      </div>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel>
            <div className="table-summary">
              <span>{data.total_records === null ? "—" : `${formatNumber(data.total_records)} 筆觀察`}</span>
              <span className="muted">完整 {formatNumber(data.verified_trades)} · 部分 {formatNumber(data.partial_records)}</span>
            </div>
            <HistoricalTradeTable trades={data.trades} onSelect={onSelect} />
          </Panel>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
