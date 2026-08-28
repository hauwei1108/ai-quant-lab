import {
  DataStatusNotice,
  EmptyBlock,
  ErrorBlock,
  LoadingBlock,
  MetricTile,
  Panel,
  PanelHeading,
  PerformanceChart,
} from "../../components";
import {
  formatMoney,
  formatNumber,
  formatPercent,
  pnlTone,
} from "../../format";
import type { HistoricalPerformanceResponse, HistoryRange } from "../../types";
import type { AsyncState, Tab } from "../types";
import { RangeControls, rangeQueryLabel, TabPanel } from "../page-primitives";

export function PerformancePanel({
  active,
  state,
  range,
  setRange,
  from,
  to,
  setFrom,
  setTo,
}: {
  active: boolean;
  state: AsyncState<HistoricalPerformanceResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  from: string;
  to: string;
  setFrom: (value: string) => void;
  setTo: (value: string) => void;
}) {
  const metrics = state.data?.metrics;
  return (
    <TabPanel id="panel-performance" tab="performance" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Performance · evidenced realized line</div>
          <h2>長期績效</h2>
          <p className="page-description">
            只統計已完成且驗證的交易；帳戶權益曲線尚未有正式資料契約。
          </p>
        </div>
        <RangeControls range={range} setRange={setRange} includeCustom />
      </div>
      {range === "custom" && (
        <div className="custom-range">
          <label htmlFor="performance-from">
            從{" "}
            <input
              id="performance-from"
              type="date"
              value={from}
              onChange={(event) => setFrom(event.target.value)}
            />
          </label>
          <label htmlFor="performance-to">
            到{" "}
            <input
              id="performance-to"
              type="date"
              value={to}
              onChange={(event) => setTo(event.target.value)}
            />
          </label>
        </div>
      )}
      {state.loading && !state.data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : state.data ? (
        <>
          <DataStatusNotice
            status={state.data.data_status}
            message={state.data.data_message}
            missingDates={state.data.missing_dates}
          />
          <section className="metrics-grid" aria-label="績效指標">
            <MetricTile
              label="區間淨損益"
              value={formatMoney(metrics?.net_realized_pnl_twd)}
              detail="已實現 − 費用"
              tone={pnlTone(metrics?.net_realized_pnl_twd)}
            />
            <MetricTile
              label="勝率"
              value={formatPercent(metrics?.win_rate)}
              detail="只算完整交易"
            />
            <MetricTile
              label="交易數"
              value={formatNumber(metrics?.total_trades)}
              detail={`${formatNumber(metrics?.partial_records)} 筆部分資料`}
            />
            <MetricTile
              label="Profit Factor"
              value={formatNumber(metrics?.profit_factor)}
              detail="有虧損紀錄才可計算"
            />
            <MetricTile
              label="平均獲利"
              value={formatMoney(metrics?.average_win_twd)}
              detail="每筆完整獲利"
              tone="positive"
            />
            <MetricTile
              label="平均虧損"
              value={formatMoney(metrics?.average_loss_twd)}
              detail="每筆完整虧損"
              tone="negative"
            />
            <MetricTile
              label="目前已實現回撤"
              value={formatMoney(metrics?.realized_drawdown_twd, false)}
              detail="只代表 realized P&L 線"
            />
            <MetricTile
              label="最大已實現回撤"
              value={formatMoney(metrics?.max_realized_drawdown_twd, false)}
              detail="帳戶回撤尚未提供"
            />
          </section>
          <Panel className="chart-panel">
            <PanelHeading
              eyebrow="Daily points"
              title="累計已實現淨損益"
              action={
                <span className="panel-note">
                  {rangeQueryLabel(state.data.range)} ·{" "}
                  {state.data.requested_from || "—"} 至{" "}
                  {state.data.requested_to || "—"}
                </span>
              }
            />
            <PerformanceChart points={state.data.daily} />
          </Panel>
          {state.data.missing_dates.length > 0 && (
            <div className="callout callout-muted">
              這段期間有 {state.data.missing_dates.length}{" "}
              天沒有保存資料；圖表不會把它們補成 0。
            </div>
          )}
          <div className="two-column-notes">
            <Panel className="slim-panel">
              <h3>目前可回答</h3>
              <ul className="plain-list">
                <li>已驗證交易的 realized P&amp;L</li>
                <li>費用、勝率與交易結果</li>
                <li>已保存 realized 線的回撤</li>
              </ul>
            </Panel>
            <Panel className="slim-panel">
              <h3>目前不能假設</h3>
              <ul className="plain-list">
                <li>帳戶資產／現金與百分比報酬</li>
                <li>正式 Equity Curve、Sharpe</li>
                <li>沒有證據的日期為 0</li>
              </ul>
            </Panel>
          </div>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}
