import { useEffect, useState } from "react";
import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { hasKnownCumulative } from "../../charts/options/cumulative-pnl";
import { recordedDays } from "../../charts/options/pnl-trend";
import { PnlTrendChart } from "../../charts/pnl-trend-chart";
import { DataStatusNotice, EmptyBlock, ErrorBlock, Facts, HistoricalTradeTable, LoadingBlock, Pager, Panel, PhasePanel, PnlTag, StatusBadge, usePage } from "../../components";
import { dataStatusLabel, formatMoney, formatNumber, formatPercent, formatShortDate, formatWeekday } from "../../format";
import { routeHash } from "../../router";
import type { HistoricalPerformanceResponse, HistoricalTradesResponse, HistoryRange, PerformancePoint } from "../../types";
import { historyStatus, PageFrame, RangeControls, useIsPhone } from "../page-primitives";
import { usePerformanceData } from "../use-dashboard-data";

// Trades a page and per-day rows shown before "顯示全部": phones show fewer, so the
// charts are not pushed to the bottom of a long page.
const tradesPerPage = { wide: 10, phone: 5 };
const phoneDayRows = 7;

// FreqUI's Dashboard for the Paper record. Toolbar: the period and its day counts.
// Left 8 columns: the summary as "name: value" rows, the trades (paged at the bottom
// right) and the per-day table. Right 4 columns: the P&L trend and the cumulative
// step line, then the two panels whose widgets arrive in Phase 2b. Phones put the summary and
// the two charts first (styles.css orders the panels).
export function PerformancePage({ today, refreshNonce }: { today: string; refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  // The custom range starts on today once the server has confirmed it.
  useEffect(() => {
    if (!today) return;
    setFrom((value) => value || today);
    setTo((value) => value || today);
  }, [today]);
  const state = usePerformanceData(range, from, to, refreshNonce);
  const data = state.data;
  const performance = data?.performance ?? null;
  const days = performance ? recordedDays(performance.daily) : [];
  const scope = performance ? performance.requested_from + ".." + performance.requested_to : "";
  return <PageFrame page="performance" title="交易績效" state={state} status={historyStatus(performance)}
    toolbar={<>
      <div className="toolbar-group">
        <RangeControls range={range} setRange={setRange} includeCustom />
        {range === "custom" && <div className="custom-range"><label>從 <input id="performance-from" type="date" value={from} onChange={event => setFrom(event.target.value)} /></label><label>到 <input id="performance-to" type="date" value={to} onChange={event => setTo(event.target.value)} /></label></div>}
      </div>
      {performance && <span className="toolbar-note" data-testid="performance-counts">
        {/* Each phrase stays on one line; the lines break only at the spaces between them. */}
        <span className="nowrap">{performance.requested_from || "—"} — {performance.requested_to || "—"}</span>
        {" "}<span className="nowrap">· 有紀錄日 {performance.observations.observed_days}</span>
        {" "}<span className="nowrap">· 部分資料 {days.filter(day => day.data_status === "partial").length} 日</span>
      </span>}
    </>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data && performance ? <div className="grid">
      <DataStatusNotice status={performance.data_status} message={performance.data_message} missingDates={performance.missing_dates} />
      <div className="page-column span-8">
        <SummaryPanel performance={performance} />
        <ClosedTradesPanel trades={data.trades} scope={scope} />
        <PeriodPanel days={days} today={today} />
      </div>
      <div className="page-column span-4">
        <Panel title="損益走勢" height={6} flush section="pnl-trend" info="每個有紀錄日的扣費後淨損益（線）與完整交易筆數（灰色長條）。沒有紀錄的日曆日不在橫軸上；有紀錄但損益不可靠的日子是斷點，不畫成 0。">
          <PeriodSwitch />
          {days.some(day => day.net_realized_pnl_twd !== null)
            ? <PnlTrendChart points={performance.daily} />
            : <p className="chart-empty">這段期間沒有可靠的每日損益，不畫線</p>}
        </Panel>
        <Panel title="累計淨損益" height={6} flush section="cumulative" info="累計已實現淨損益 = 已實現損益 − 已知費用，逐日累加。持倉中時，點線從最近可靠的累計值接到「現在」，加上券商回報的未實現損益；未實現不是已實現，也不計入左側摘要。">
          {hasKnownCumulative(performance.daily)
            ? <CumulativePnlChart points={performance.daily} unrealized={performance.metrics.current_unrealized_pnl_twd} />
            : <p className="chart-empty">尚未有足夠資料繪製成果曲線；無紀錄日期不補成零</p>}
        </Panel>
        <PhasePanel title="模型權益與回撤" height={6} section="equity"
          reason="以 200,000 TWD 模型資金計算的權益與回撤：/api/portfolio/equity 已提供資料，圖表要到 Phase 2b；在那之前帳戶報酬率與回撤是 —，不用已實現損益代替。" />
        <PhasePanel title="損益分布" height={6} section="distribution"
          reason="逐筆損益分布：往返交易資料已提供，圖表要到 Phase 2b；在那之前不從部分紀錄估算。" />
      </div>
    </div> : <EmptyBlock />}
  </PageFrame>;
}

// 日｜週｜月 inside the chart frame, as in FreqUI. Only recorded days exist today, so
// 日 is a label of what is shown (not a toggle) and 週, 月 are disabled.
function PeriodSwitch() {
  return (
    <div className="chart-toolbar period-switch">
      <div className="button-group button-group-small" role="group" aria-label="彙總期間">
        <span className="button-group-current" aria-current="true">日</span>
        <button type="button" disabled title="週彙總要到 Phase 2b">週</button>
        <button type="button" disabled title="月彙總要到 Phase 2b">月</button>
      </div>
      <span className="chart-toolbar-note">有紀錄日 · 週、月要到 Phase 2b</span>
    </div>
  );
}

function SummaryPanel({ performance }: { performance: HistoricalPerformanceResponse }) {
  const { metrics, observations } = performance;
  // Ratios over zero complete trades would be invented, so they stay —.
  const hasTrades = (metrics.verified_trades ?? 0) > 0;
  const whenTraded = (text: string) => (hasTrades ? text : "—");
  return (
    <Panel title="績效摘要" height={6} section="performance-summary"
      info="只使用已保存且可驗證的 Paper 紀錄；部分紀錄另列，不納入勝率與平均。這些數字只代表已保存的紀錄，不等同策略已證明有效。帳戶權益、入出金與初始資金尚未接入，因此帳戶報酬率與帳戶回撤是 —。">
      <Facts className="facts-table facts-columns" rows={[
        { name: "區間淨損益", value: <PnlTag value={metrics.net_realized_pnl_twd} />, note: "已實現損益 − 已知費用" },
        { name: "完整交易", value: metrics.verified_trades === null ? "—" : formatNumber(metrics.verified_trades) + " 筆", note: formatNumber(metrics.partial_records) + " 筆部分紀錄另列" },
        { name: "勝率", value: whenTraded(formatPercent(metrics.win_rate)), note: "以扣費後的交易結果計算" },
        { name: "Profit Factor", value: whenTraded(formatNumber(metrics.profit_factor)), note: "淨獲利總額 / 淨虧損總額" },
        { name: "平均淨獲利", value: hasTrades ? <PnlTag value={metrics.average_win_twd} /> : "—" },
        { name: "平均淨虧損", value: hasTrades ? <PnlTag value={metrics.average_loss_twd} /> : "—" },
        { name: "交易費用", value: formatMoney(metrics.fees_twd, false) },
        { name: "最大已實現回撤", value: formatMoney(metrics.max_realized_drawdown_twd, false), note: "只計已實現損益，不是帳戶回撤" },
        { name: "觀察日", metric: "observations", value: `${observations.completed_days} 已完成日盤 · ${observations.cash_days} 完整空手日 · ${observations.failed_days} 執行失敗日`,
          note: `損益可計算 ${observations.known_pnl_days} 日 / 有紀錄 ${observations.observed_days} 日` },
        { name: "帳戶報酬率／回撤", value: "—", note: "模型權益已提供，Phase 2b 顯示" },
      ]} />
    </Panel>
  );
}

// The period's trades; a record without an exit says so and is not called closed.
function ClosedTradesPanel({ trades, scope }: { trades: HistoricalTradesResponse | null; scope: string }) {
  const rows = trades?.trades ?? [];
  const pageSize = useIsPhone() ? tradesPerPage.phone : tradesPerPage.wide;
  const [page, setPage] = usePage(rows.length, pageSize, scope + "|" + pageSize);
  const capped = trades && trades.total_records !== null && trades.total_records > rows.length;
  return (
    <Panel title="交易紀錄" height={10} flush section="closed-trades"
      action={<a className="text-link" href={routeHash({ name: "trades" })}>全部 →</a>}>
      {!trades ? <p className="panel-line"><strong>交易紀錄讀取失敗</strong><span>請重新整理；不顯示成沒有交易。</span></p> : <>
        <div className="table-scroll"><HistoricalTradeTable trades={rows.slice(page * pageSize, (page + 1) * pageSize)} /></div>
        <div className="table-footer">
          {capped && <span className="table-footnote-text">只列出最近 {rows.length} 筆，共 {formatNumber(trades.total_records)} 筆</span>}
          <Pager label="交易紀錄分頁" page={page} pageSize={pageSize} total={rows.length} onPage={setPage} />
        </div>
      </>}
    </Panel>
  );
}

// The per-day table: one row per recorded day, newest first. A date without a record
// is not a row (the evidence line counts those), and an unknown P&L is —, never 0.
function PeriodPanel({ days, today }: { days: PerformancePoint[]; today: string }) {
  const rows = [...days].reverse();
  const [expanded, setExpanded] = useState(false);
  const shown = useIsPhone() && !expanded ? rows.slice(0, phoneDayRows) : rows;
  return (
    <Panel title="逐日明細" height={8} flush section="periods" className="panel-stretch"
      action={<span className="panel-note">有紀錄日 {rows.length}</span>}>
      {rows.length === 0 ? <EmptyBlock message="這段期間沒有有紀錄的交易日" /> : <>
        <table className="data-table keep-table" aria-label="逐日明細">
          <thead><tr><th>日期</th><th>淨損益</th><th>筆數</th><th>資料狀態</th></tr></thead>
          <tbody>
            {shown.map(day => (
              <tr key={day.trading_date}>
                <td data-label="日期"><a className="text-link" href={routeHash(day.trading_date === today ? { name: "home" } : { name: "day", date: day.trading_date })}>{formatShortDate(day.trading_date)} {formatWeekday(day.trading_date)}</a></td>
                <td data-label="淨損益"><PnlTag value={day.net_realized_pnl_twd} /></td>
                <td data-label="筆數">{day.verified_trades === null ? "—" : `${formatNumber(day.verified_trades)} 筆`}{day.partial_records ? ` · 部分 ${formatNumber(day.partial_records)}` : ""}</td>
                <td data-label="資料狀態"><StatusBadge tone={day.data_status === "complete" ? "positive" : "warning"}>{dataStatusLabel(day.data_status)}</StatusBadge></td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length < rows.length && <p className="table-footnote">
          <button type="button" className="text-link" onClick={() => setExpanded(true)}>顯示全部 {rows.length} 日 ↓</button>
        </p>}
      </>}
    </Panel>
  );
}
