import { useState } from "react";
import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { DataStatusNotice, EmptyBlock, ErrorBlock, LoadingBlock, MetricTile, Panel, PanelHeading } from "../../components";
import { formatMoney, formatNumber, formatPercent } from "../../format";
import type { HistoryRange } from "../../types";
import { PageFrame, RangeControls } from "../page-primitives";
import { usePerformanceData } from "../use-dashboard-data";

export function PerformancePage({ today, refreshNonce }: { today: string; refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  const state = usePerformanceData(range, from, to, refreshNonce);
  const data = state.data;
  const metrics = data?.metrics;
  const hasTrades = (metrics?.verified_trades ?? 0) > 0;
  const hasCurve = data?.daily.some(point => point.cumulative_net_realized_pnl_twd !== null);
  return <PageFrame page="performance" eyebrow="02 / PERFORMANCE" title="交易績效" description="觀察扣費後的成果、回撤與樣本量。" state={state}
    actions={<RangeControls range={range} setRange={setRange} includeCustom />}>
    {range === "custom" && <div className="custom-range"><label>從 <input id="performance-from" type="date" value={from} onChange={event => setFrom(event.target.value)} /></label><label>到 <input id="performance-to" type="date" value={to} onChange={event => setTo(event.target.value)} /></label></div>}
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <div className="grid">
      <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
      <MetricTile label="區間淨損益" value={formatMoney(metrics?.net_realized_pnl_twd)} detail="已實現損益 − 已知費用" pnl={metrics?.net_realized_pnl_twd} />
      <MetricTile label="完整交易" value={formatNumber(metrics?.verified_trades)} detail={formatNumber(metrics?.partial_records) + " 筆部分紀錄另列"} />
      <MetricTile label="交易費用" value={formatMoney(metrics?.fees_twd, false)} detail="只使用已保存的費用" />
      <MetricTile label="最大已實現回撤" value={formatMoney(metrics?.max_realized_drawdown_twd, false)} detail="已實現淨損益曲線的回撤" />
      <Panel className="performance-hero"><PanelHeading eyebrow="REALIZED P&L" title="累計已實現淨損益" action={<span className="panel-note">{data.requested_from || "—"} — {data.requested_to || "—"}</span>} />
        {hasCurve ? <CumulativePnlChart points={data.daily} /> : <div className="evidence-empty"><strong>尚未有足夠資料繪製成果曲線</strong><span>先累積完整交易與費用紀錄；無紀錄日期不補成零。</span></div>}
      </Panel>
      {hasTrades && <>
        <MetricTile label="勝率" value={formatPercent(metrics?.win_rate)} detail="以扣費後的交易結果計算" />
        <MetricTile label="Profit Factor" value={formatNumber(metrics?.profit_factor)} detail="淨獲利總額 / 淨虧損總額" />
        <MetricTile label="平均淨獲利" value={formatMoney(metrics?.average_win_twd)} pnl={metrics?.average_win_twd} />
        <MetricTile label="平均淨虧損" value={formatMoney(metrics?.average_loss_twd)} pnl={metrics?.average_loss_twd} />
      </>}
      <Panel><PanelHeading title="Paper 觀察進度" />
        <div className="observation-strip"><span><strong>{data.observations.completed_days}</strong> 已完成日盤</span><span><strong>{data.observations.cash_days}</strong> 完整空手日</span><span><strong>{data.observations.failed_days}</strong> 執行失敗日</span><span><strong>{data.observations.known_pnl_days}</strong> 損益可計算日</span></div>
        <p className="data-footnote">上述只代表已保存的紀錄，不等同策略已證明有效。帳戶權益、入出金與初始資金尚未接入，因此不顯示帳戶報酬率或帳戶回撤。</p>
      </Panel>
    </div> : <EmptyBlock />}
  </PageFrame>;
}
