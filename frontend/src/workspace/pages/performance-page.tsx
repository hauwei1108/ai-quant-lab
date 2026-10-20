import { useState } from "react";
import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { DataStatusNotice, EmptyBlock, ErrorBlock, Facts, LoadingBlock, Panel, PnlTag } from "../../components";
import { formatMoney, formatNumber, formatPercent } from "../../format";
import type { HistoryRange } from "../../types";
import { historyStatus, PageFrame, RangeControls } from "../page-primitives";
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
  // Ratios over zero complete trades would be invented, so they stay —.
  const whenTraded = (text: string) => (hasTrades ? text : "—");
  return <PageFrame page="performance" title="交易績效" state={state} status={historyStatus(data)}
    toolbar={<>
      <RangeControls range={range} setRange={setRange} includeCustom />
      {range === "custom" && <div className="custom-range"><label>從 <input id="performance-from" type="date" value={from} onChange={event => setFrom(event.target.value)} /></label><label>到 <input id="performance-to" type="date" value={to} onChange={event => setTo(event.target.value)} /></label></div>}
      {data && <span className="toolbar-note">{data.requested_from || "—"} — {data.requested_to || "—"} · 有紀錄日 {data.observations.observed_days} · 部分紀錄 {formatNumber(metrics?.partial_records)}</span>}
    </>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <div className="grid">
      <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
      <Panel title="績效摘要" span={4} height={8} section="performance-summary" info="只使用已保存且可驗證的 Paper 紀錄；部分紀錄另列，不納入勝率與平均。">
        <Facts className="facts-table" rows={[
          { name: "區間淨損益", value: <PnlTag value={metrics?.net_realized_pnl_twd} />, note: "已實現損益 − 已知費用" },
          { name: "完整交易", value: formatNumber(metrics?.verified_trades), note: formatNumber(metrics?.partial_records) + " 筆部分紀錄另列" },
          { name: "交易費用", value: formatMoney(metrics?.fees_twd, false) },
          { name: "最大已實現回撤", value: formatMoney(metrics?.max_realized_drawdown_twd, false) },
          { name: "勝率", value: whenTraded(formatPercent(metrics?.win_rate)), note: "以扣費後的交易結果計算" },
          { name: "Profit Factor", value: whenTraded(formatNumber(metrics?.profit_factor)), note: "淨獲利總額 / 淨虧損總額" },
          { name: "平均淨獲利", value: hasTrades ? <PnlTag value={metrics?.average_win_twd} /> : "—" },
          { name: "平均淨虧損", value: hasTrades ? <PnlTag value={metrics?.average_loss_twd} /> : "—" },
        ]} />
      </Panel>
      <Panel title="累計已實現淨損益" span={8} height={8} flush className="performance-hero"
        action={<span className="panel-note">{data.requested_from || "—"} — {data.requested_to || "—"}</span>}>
        {hasCurve ? <CumulativePnlChart points={data.daily} /> : <div className="evidence-empty"><strong>尚未有足夠資料繪製成果曲線</strong><span>先累積完整交易與費用紀錄；無紀錄日期不補成零。</span></div>}
      </Panel>
      <Panel title="Paper 觀察進度" height={3} pad info="上述只代表已保存的紀錄，不等同策略已證明有效。帳戶權益、入出金與初始資金尚未接入，因此不顯示帳戶報酬率或帳戶回撤。">
        <p className="observation-strip"><span><strong>{data.observations.completed_days}</strong> 已完成日盤</span><span><strong>{data.observations.cash_days}</strong> 完整空手日</span><span><strong>{data.observations.failed_days}</strong> 執行失敗日</span><span><strong>{data.observations.known_pnl_days}</strong> 損益可計算日</span></p>
        <p className="panel-note">帳戶報酬率與帳戶回撤：— （需要 Phase 2a 的模型權益）</p>
      </Panel>
    </div> : <EmptyBlock />}
  </PageFrame>;
}
