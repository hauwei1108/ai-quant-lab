import { useEffect, useMemo, useState, type ReactNode } from "react";
import { afterFirstUnknown, countedTrades, dayKind, histogramBins, pnlBuckets, type BucketContext, type BucketStatus, type Period, type PnlBucket, type TradeSelection } from "../../charts/aggregate";
import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { ModelEquityChart } from "../../charts/model-equity-chart";
import { hasKnownCumulative } from "../../charts/options/cumulative-pnl";
import { bucketSpanText, bucketStatusText, bucketTitle, periodWord, recordedDays } from "../../charts/options/pnl-trend";
import { scatterTrades } from "../../charts/options/trade-scatter";
import { PnlDistributionChart } from "../../charts/pnl-distribution-chart";
import { PnlTrendChart } from "../../charts/pnl-trend-chart";
import { TradeScatterChart } from "../../charts/trade-scatter-chart";
import { CodeLabel, DataStatusNotice, EmptyBlock, Facts, HistoricalTradeTable, LoadingBlock, Pager, Panel, PnlTag, StatusBadge, usePage, type Fact } from "../../components";
import { dayEvidenceLabel, dayEvidenceNote, formatEventTime, formatMoney, formatNumber, formatPercent, formatPercentValue, formatShortDate, formatWeekday, pnlClass } from "../../format";
import { routeHash } from "../../router";
import type { HistoricalPerformanceResponse, HistoricalTradesResponse, HistoryRange, PerformancePoint, PortfolioEquityResponse } from "../../types";
import { historyStatus, PageFrame, PageReadError, RangeControls, useIsPhone } from "../page-primitives";
import { usePerformanceData } from "../use-dashboard-data";

// Trades a page and period rows shown before "顯示全部": phones show fewer, so the
// charts are not pushed to the bottom of a long page.
const tradesPerPage = { wide: 10, phone: 5 };
const phoneRows = 7;
const periods: Period[] = ["day", "week", "month"];

// FreqUI's Dashboard for the Paper record. Toolbar: the period and its day counts by
// class. Left 8 columns: the summary as "name: value" rows (model equity first), the
// trades (paged at the bottom right), the trade scatter and the period table. Right 4
// columns: the day/week/month P&L bars, the cumulative step line, the model equity
// (stretched so both columns end together) and the P&L distribution. Under 980px the
// columns dissolve into one ordered list, with half-width chart pairs from 640px
// (styles.css). Only the performance read gates the page; the trades and the equity
// degrade to their own panels' failure lines.
export function PerformancePage({ today, refreshNonce }: { today: string; refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [from, setFrom] = useState(today);
  const [to, setTo] = useState(today);
  // One choice drives the P&L bars and the period table; switching reads nothing.
  const [period, setPeriod] = useState<Period>("day");
  // The custom range starts on today once the server has confirmed it.
  useEffect(() => {
    if (!today) return;
    setFrom((value) => value || today);
    setTo((value) => value || today);
  }, [today]);
  const state = usePerformanceData(range, from, to, refreshNonce);
  const data = state.data;
  const performance = data?.performance ?? null;
  const trades = data?.trades ?? null;
  const selection = useMemo(() => (performance && trades ? countedTrades(trades, performance) : null), [performance, trades]);
  const scope = performance ? performance.requested_from + ".." + performance.requested_to : "";
  return <PageFrame page="performance" title="交易績效" state={state} status={historyStatus(performance)}
    toolbar={<>
      <div className="toolbar-group">
        <RangeControls range={range} setRange={setRange} includeCustom />
        {range === "custom" && <div className="custom-range"><label>從 <input id="performance-from" type="date" value={from} onChange={event => setFrom(event.target.value)} /></label><label>到 <input id="performance-to" type="date" value={to} onChange={event => setTo(event.target.value)} /></label></div>}
      </div>
      {performance && <DayCounts performance={performance} />}
    </>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <PageReadError message={state.error} /> : data && performance ? <div className="grid">
      <DataStatusNotice status={performance.data_status} message={performance.data_message} missingDates={performance.missing_dates} />
      <div className="page-column span-8">
        <SummaryPanel performance={performance} equity={data.equity} today={today} />
        <ClosedTradesPanel trades={trades} scope={scope} />
        <TradeScatterPanel trades={trades} performance={performance} selection={selection} />
        <PeriodPanel performance={performance} period={period} today={today} />
      </div>
      <div className="page-column span-4">
        <PnlTrendPanel performance={performance} period={period} setPeriod={setPeriod} />
        <Panel title="累計淨損益" height={6} flush section="cumulative" info="累計已實現淨損益 = 已實現損益 − 已知費用，逐日累加。持倉中時，點線從最近可靠的累計值接到「現在」，加上券商回報的未實現損益；未實現不是已實現，也不計入左側摘要。">
          {hasKnownCumulative(performance.daily)
            ? <CumulativePnlChart points={performance.daily} unrealized={performance.metrics.current_unrealized_pnl_twd} />
            : <p className="chart-empty">尚未有足夠資料繪製成果曲線；無紀錄日期不補成零</p>}
        </Panel>
        <EquityPanel equity={data.equity} />
        <DistributionPanel trades={trades} performance={performance} selection={selection} />
      </div>
    </div> : <EmptyBlock />}
  </PageFrame>;
}

const bucketContext = (performance: HistoricalPerformanceResponse): BucketContext => ({
  firstUnknown: performance.metrics.first_unknown_trading_date, from: performance.requested_from, to: performance.requested_to,
});

// The period and its trading days by class (Owner day rules); only 已確認 is shown at 0.
function DayCounts({ performance }: { performance: HistoricalPerformanceResponse }) {
  const kinds = performance.daily.map(dayKind);
  const count = (kind: ReturnType<typeof dayKind>) => kinds.filter((value) => value === kind).length;
  const phrases = [["已確認", count("known"), true], ["未知", count("unknown"), false], ["帳本前", count("pre_ledger"), false]] as const;
  return <span className="toolbar-note" data-testid="performance-counts">
    {/* Each phrase stays on one line; the lines break only at the spaces between them. */}
    <span className="nowrap">{performance.requested_from || "—"} — {performance.requested_to || "—"}</span>
    {phrases.filter(([, value, always]) => always || value > 0).map(([name, value]) => <span key={name}>{" "}<span className="nowrap">· {name} {value} 日</span></span>)}
  </span>;
}

// The four model-equity facts (/api/portfolio/equity), first so return and drawdown are
// always in view. "Current" holds only for a window ending on the current cycle day
// (the server's end_status is relative to the window end, F18 of the design).
function equityFacts(equity: PortfolioEquityResponse | null, today: string): Fact[] {
  if (!equity) return ["模型權益（期末）", "區間模型報酬", "本區間最大回撤", "目前回撤"].map((name) => ({ name, value: "—", note: "模型權益讀取失敗" }));
  const { summary } = equity;
  const at = formatEventTime(summary.end_at);
  const afterNow = equity.unknown_fields.includes("equity.end_after_now");
  const endNote = {
    current: "截至 " + at,
    last_session_mark: "上個時段收盤 " + at,
    stale: "最後觀測 " + at + "，之後漏觀測，不是目前權益",
    unknown: afterNow ? "最後一筆帳戶快照 " + at + " 晚於目前時間" : "期末權益未知",
  }[summary.end_status];
  // The return runs from the window's first observation to its last: one observation is
  // no change at all, so its 0 proves nothing and is withheld.
  const single = summary.observation_count < 2 || (summary.start_at !== null && summary.start_at === summary.end_at);
  const change = single ? null : summary.change_twd;
  const span = (summary.start_at ? "自 " + formatEventTime(summary.start_at) + " " : "") + "至 " + at;
  const lowerBound = summary.max_drawdown_status === "lower_bound" ? "至少 " : "";
  const drawdownKnown = summary.max_drawdown_status !== "unknown" && summary.max_drawdown_twd !== null;
  const current = summary.end_status === "current";
  const currentName = current && equity.window.to !== today ? "期末回撤（截至 " + at + "）" : "目前回撤";
  return [
    { name: "模型權益（期末）", value: summary.end_status === "unknown" ? "—" : formatMoney(summary.end_equity_twd, false), note: endNote },
    { name: "區間模型報酬", value: change === null ? "—" : <><PnlTag value={change} /> <span className={pnlClass(change)}>{formatPercentValue(summary.return_pct, true)}</span></>,
      note: afterNow ? "期末帳戶快照晚於目前時間" : single && summary.change_twd !== null ? "區間內只有一筆觀測" : summary.end_at ? span : undefined },
    { name: "本區間最大回撤", value: drawdownKnown ? lowerBound + formatMoney(summary.max_drawdown_twd, false) + " · " + formatPercentValue(summary.max_drawdown_pct) : "—",
      note: drawdownKnown ? "高點自帳本開始起算 · 自本區間高點起算 " + lowerBound + formatMoney(summary.window_max_drawdown_twd, false)
        + (lowerBound ? "；有 " + summary.missed_gap_count + " 段漏觀測，實際可能更深" : "") : undefined },
    { name: currentName, key: "current-drawdown", value: current ? formatMoney(summary.current_drawdown_twd, false) : "—", note: current ? undefined : endNote },
  ];
}

function SummaryPanel({ performance, equity, today }: { performance: HistoricalPerformanceResponse; equity: PortfolioEquityResponse | null; today: string }) {
  const { metrics, observations } = performance;
  // Ratios over zero complete trades would be invented, so they stay —.
  const hasTrades = (metrics.verified_trades ?? 0) > 0;
  const whenTraded = (text: ReactNode) => (hasTrades ? text : "—");
  // The realized figures stop before the first unknown trading day (Owner day rules).
  const knownPrefix = metrics.first_unknown_trading_date ? "至 " + (metrics.known_through_trading_date ?? "—") + "（之後有無法確認的交易日）" : null;
  return (
    <Panel title="績效摘要" height={8} section="performance-summary"
      info="已實現數字只用已保存且可驗證的 Paper 紀錄，算到第一個無法確認的交易日之前；部分紀錄另列。模型權益以 320,000 TWD 模型資金計算，不含入出金；本區間最大回撤只看區間內的點，高點從帳本開始起算，區間前更深的回撤不在內。已實現回撤只看已實現損益，不是帳戶回撤。這些數字不代表策略已證明有效。">
      <Facts className="facts-table facts-columns" rows={[
        ...equityFacts(equity, today),
        { name: "區間淨損益", value: <PnlTag value={metrics.net_realized_pnl_twd} />, note: knownPrefix ?? "已實現損益 − 已知費用" },
        { name: "完整交易", value: metrics.verified_trades === null ? "—" : formatNumber(metrics.verified_trades) + " 筆", note: knownPrefix ?? formatNumber(metrics.partial_records) + " 筆部分紀錄另列" },
        { name: "勝率", value: whenTraded(formatPercent(metrics.win_rate)), note: "以扣費後的交易結果計算" },
        { name: "Profit Factor", value: whenTraded(formatNumber(metrics.profit_factor)), note: "淨獲利總額 / 淨虧損總額" },
        { name: "平均淨獲利／虧損", value: whenTraded(<><PnlTag value={metrics.average_win_twd} /> <PnlTag value={metrics.average_loss_twd} /></>) },
        { name: "交易費用", value: formatMoney(metrics.fees_twd, false) },
        { name: "最大已實現回撤", value: formatMoney(metrics.max_realized_drawdown_twd, false), note: "只計已實現損益，不是帳戶回撤" },
        { name: "觀察日", metric: "observations", value: `${observations.completed_days} 已完成日盤 · ${observations.cash_days} 完整空手日 · ${observations.failed_days} 執行失敗日`,
          note: `損益可計算 ${observations.known_pnl_days} 日 / 有紀錄 ${observations.observed_days} 日` },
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

// Why the trade charts have nothing to draw, in order; null when they have counted trades.
// The trades come newest first, so a capped read drops the oldest rows, the very ones
// the known prefix counts: without a counted row among them nothing is said of the period.
export function tradeChartEmpty(trades: HistoricalTradesResponse | null, performance: HistoricalPerformanceResponse, selection: TradeSelection | null, what: string): string | null {
  if (!trades || !selection) return "交易紀錄讀取失敗：" + what + "未知";
  if (performance.metrics.known_through_trading_date === null && trades.trades.length > 0) return "第一個交易日未確認：" + what + "未知";
  if (!selection.counted.length && selection.capped) return "只載入最近 " + formatNumber(selection.loaded) + " 筆，其中沒有可計入的交易；較早的交易未載入，" + what + "未知";
  if (!selection.counted.length) return "這段期間沒有可計入的完整交易";
  return null;
}

// The counted trades and every row left out, the same for the distribution and the scatter.
function selectionNote(selection: TradeSelection): string {
  const { excluded } = selection;
  const parts = ([
    ["未平倉", excluded.open],
    ["部分紀錄", excluded.partial + excluded.no_net],
    ["非模型帳本", excluded.not_portfolio],
    ["交易日未確認", excluded.day_not_known],
    ["第一個未知日（" + (selection.firstUnknown ?? "—") + "）之後", excluded.after_first_unknown],
  ] as const).filter(([, count]) => count > 0).map(([name, count]) => name + " " + formatNumber(count));
  return ["計入 " + formatNumber(selection.counted.length) + " 筆", ...(parts.length ? ["排除：" + parts.join(" · ")] : []),
    ...(selection.capped ? ["只用最近 " + formatNumber(selection.loaded) + " 筆，共 " + formatNumber(selection.total) + " 筆（部分）"] : [])].join("；");
}

function TradeScatterPanel({ trades, performance, selection }: { trades: HistoricalTradesResponse | null; performance: HistoricalPerformanceResponse; selection: TradeSelection | null }) {
  const { placed, noExit, noDirection } = scatterTrades(selection?.counted ?? []);
  // Counted trades that all lack an exit time or a direction leave nothing to place.
  const empty = tradeChartEmpty(trades, performance, selection, "逐筆損益") ?? (placed.length ? null : "計入的交易都沒有出場時間或方向，不畫散點");
  return (
    <Panel title="逐筆淨損益" height={6} flush section="trade-scatter"
      info="每點一筆交易：橫軸是出場成交時間，縱軸是扣費後淨損益。點的顏色是紅賺綠賠；圓點是多單、菱形是空單。模型帳本不保存進場成交時間，所以只用出場時間。">
      {empty ? <p className="chart-empty">{empty}</p> : <TradeScatterChart trades={selection!.counted} />}
      {selection && <p className="chart-note" data-testid="scatter-note">{selectionNote(selection)}；符號 ● 多單 ◆ 空單
        {noExit > 0 && "；沒有出場時間 " + noExit + " 筆未畫"}{noDirection > 0 && "；方向未確認 " + noDirection + " 筆未畫"}</p>}
    </Panel>
  );
}

function DistributionPanel({ trades, performance, selection }: { trades: HistoricalTradesResponse | null; performance: HistoricalPerformanceResponse; selection: TradeSelection | null }) {
  const empty = tradeChartEmpty(trades, performance, selection, "分布");
  const bins = useMemo(() => histogramBins((selection?.counted ?? []).map((trade) => trade.net_pnl_twd!)), [selection]);
  return (
    <Panel title="損益分布" height={6} flush section="distribution"
      info="只計模型帳本已平倉、紀錄完整、出場交易日已確認、且在第一個無法確認的交易日之前的交易，和左側摘要的完整交易相同。每格寬度是固定的整數 TWD，0 是格界，所以每格只有獲利或只有虧損；淨損益剛好 0 的另成「= 0」一格。">
      {empty ? <p className="chart-empty">{empty}</p> : <PnlDistributionChart bins={bins} />}
      {selection && <p className="chart-note" data-testid="distribution-note">{selectionNote(selection)}</p>}
    </Panel>
  );
}

const periodNotes: Record<Period, string> = { day: "每日淨損益", week: "每週（週一至週五）淨損益", month: "每月淨損益" };

// 日｜週｜月 inside the chart frame, as in FreqUI; the choice also switches the period table.
function PnlTrendPanel({ performance, period, setPeriod }: { performance: HistoricalPerformanceResponse; period: Period; setPeriod: (period: Period) => void }) {
  const context = bucketContext(performance);
  const drawn = pnlBuckets(performance.daily, period, context).some((bucket) => bucket.netPnlTwd !== null);
  return (
    <Panel title="損益走勢" height={6} flush section="pnl-trend"
      info="長條是每個交易日／週／月的扣費後淨損益（紅賺綠賠，附正負號）；灰點是完整交易筆數。只要一個期間含無法確認的交易日，整個期間標「未知」、不畫長條。期間含進行中的今天、帳本開始前的日子、第一個無法確認日之後的日子、尚未到的日子，或只有一部分落在所選區間內時，長條只加總已確認的日子，畫成淡色虛框並標「部分」。週六日與休市日不在橫軸上；夜盤歸到下一個交易日。">
      <div className="chart-toolbar period-switch">
        <div className="button-group button-group-small" role="group" aria-label="彙總期間">
          {periods.map((value) => <button type="button" key={value} aria-pressed={period === value} onClick={() => setPeriod(value)}>{periodWord[value]}</button>)}
        </div>
        <span className="chart-toolbar-note">{periodNotes[period]}</span>
      </div>
      {drawn
        ? <PnlTrendChart points={performance.daily} period={period} context={context} />
        : <p className="chart-empty">這段期間沒有可靠的損益，不畫長條</p>}
    </Panel>
  );
}

// The model account's equity and drawdown; anything without observations is one line, never a flat line.
function EquityPanel({ equity }: { equity: PortfolioEquityResponse | null }) {
  return (
    <Panel title="模型權益與回撤" height={8} flush section="equity" className="panel-stretch"
      info="以 320,000 TWD 模型資金計算的權益：持倉時用帳戶快照，空手時用帳本已實現損益。漏觀測的時段斷線、不補線；回撤從帳本開始以來的最高點起算，下方綠色面積是回撤。伺服器降採樣保留每段的高低點，不平均。不含入出金。">
      {equity === null ? <p className="chart-empty">模型權益讀取失敗：帳戶報酬與回撤未知，不是 0</p>
        : equity.data_status === "unavailable" ? <p className="chart-empty">{unavailableEquity(equity.unknown_fields)}</p>
        : equity.data_status === "unknown" && equity.unknown_fields.includes("portfolio.ledger_integrity") && equity.points.length === 0
          ? <p className="chart-empty">帳本完整性未通過驗證：模型權益未知</p>
        : equity.data_status === "unknown" || !equity.points.some((point) => point.kind === "observation") ? <p className="chart-empty">這段期間沒有可驗證的權益觀測</p>
        : <>
          <ModelEquityChart equity={equity} />
          <EquityNote equity={equity} />
        </>}
    </Panel>
  );
}

const unavailableLines: Record<string, string> = {
  "equity.mode_has_no_portfolio_ledger": "Live 沒有模型帳戶權益",
  "equity.portfolio_ledger_unavailable": "沒有可用的模型帳本",
  "equity.equity_capacity_exceeded": "權益序列超過伺服器記憶體上限，暫不顯示",
  "equity.equity_value_out_of_range": "權益值超出可驗證範圍，暫不顯示",
};
// The summary's own unknowns (portfolio_equity.go equitySummaryUnknown) say nothing about the cause.
const summaryTokens = new Set(["equity.end_equity_twd", "equity.current_drawdown_twd", "equity.scheduled_unobserved_seconds"]);

function unavailableEquity(fields: string[]): ReactNode {
  const known = fields.find((field) => field in unavailableLines);
  if (known) return unavailableLines[known];
  return <>模型權益無法讀取：<CodeLabel code={fields.find((field) => !summaryTokens.has(field)) ?? null} /></>;
}

function EquityNote({ equity }: { equity: PortfolioEquityResponse }) {
  const { window, summary, downsampling, unknown_fields: unknown } = equity;
  const facts = [
    window.ledger_start_trading_date && "帳本自 " + window.ledger_start_trading_date + " 起，之前不列入",
    summary.missed_gap_count > 0 && "漏觀測 " + summary.missed_gap_count + " 段（斷線）",
    unknown.includes("equity.pre_ledger_days_excluded") && "排除帳本前的日子",
    unknown.includes("equity.non_portfolio_activity") && "含其他程式交易日",
    unknown.includes("equity.end_after_now") && "最後一筆帳戶快照晚於目前時間",
    downsampling.applied && (downsampling.status === "daily_fallback" ? "長區間改為每日高低點" : "伺服器降採樣 " + downsampling.returned_points + "/" + downsampling.source_points + " 點"),
  ].filter((fact): fact is string => typeof fact === "string" && fact !== "");
  return facts.length ? <p className="chart-note" data-testid="equity-note">{facts.join(" · ")}</p> : null;
}

const dayTone = (day: PerformancePoint, firstUnknown: string | null) => {
  const kind = dayKind(day);
  return kind === "unknown" ? "negative" : kind === "known" && !afterFirstUnknown(day, firstUnknown) ? "positive" : "warning";
};
const bucketTone = (status: BucketStatus) => (status === "complete" ? "positive" : status === "unknown" ? "negative" : "warning");
const captions: Record<Period, string> = { day: "每日明細", week: "每週明細（週一至週五）", month: "每月明細" };

// The period table follows the 日｜週｜月 choice, newest first: one row per recorded day,
// or per bucket. A date without a record is not a row (the evidence line counts those);
// an unknown P&L is — (a day) or 未知 (a bucket), never 0.
function PeriodPanel({ performance, period, today }: { performance: HistoricalPerformanceResponse; period: Period; today: string }) {
  const firstUnknown = performance.metrics.first_unknown_trading_date;
  const days = period === "day" ? [...recordedDays(performance.daily)].reverse() : [];
  const buckets = period === "day" ? [] : pnlBuckets(performance.daily, period, bucketContext(performance)).reverse();
  const total = period === "day" ? days.length : buckets.length;
  const [expanded, setExpanded] = useState(false);
  const shown = useIsPhone() && !expanded ? phoneRows : total;
  return (
    <Panel title="期間明細" height={8} flush section="periods" className="panel-stretch"
      action={<span className="panel-note">{period === "day" ? "有紀錄日 " + total : total + " 個期間"}</span>}>
      {total === 0 ? <EmptyBlock message="這段期間沒有有紀錄的交易日" /> : <>
        <table className="data-table keep-table">
          <caption className="sr-only">{captions[period]}</caption>
          <thead><tr><th>{period === "day" ? "日期" : "期間"}</th><th>淨損益</th><th>筆數</th><th>狀態</th></tr></thead>
          <tbody>
            {period === "day"
              ? days.slice(0, shown).map(day => (
                <tr key={day.trading_date}>
                  <td data-label="日期"><a className="text-link nowrap" href={routeHash(day.trading_date === today ? { name: "home" } : { name: "day", date: day.trading_date })}>{formatShortDate(day.trading_date)} {formatWeekday(day.trading_date)}</a></td>
                  <td data-label="淨損益"><PnlTag value={day.net_realized_pnl_twd} /></td>
                  <td data-label="筆數">{day.verified_trades === null ? "—" : `${formatNumber(day.verified_trades)} 筆`}{day.partial_records ? ` · 部分 ${formatNumber(day.partial_records)}` : ""}</td>
                  <td data-label="狀態"><StatusBadge tone={dayTone(day, firstUnknown)} title={dayEvidenceNote(day, firstUnknown) ?? undefined}>{dayEvidenceLabel(day, firstUnknown)}</StatusBadge></td>
                </tr>
              ))
              : buckets.slice(0, shown).map(bucket => <BucketRow key={bucket.key} bucket={bucket} />)}
          </tbody>
        </table>
        {shown < total && <p className="table-footnote">
          <button type="button" className="text-link" onClick={() => setExpanded(true)}>顯示全部 {total} {period === "day" ? "日" : "個期間"} ↓</button>
        </p>}
      </>}
    </Panel>
  );
}

function BucketRow({ bucket }: { bucket: PnlBucket }) {
  return (
    <tr>
      <td data-label="期間">{bucketTitle(bucket)}{bucket.partialReasons.includes("window_edge") && <span className="period-note">區間只含 {bucketSpanText(bucket)}</span>}</td>
      <td data-label="淨損益">{bucket.status === "unknown" ? <span className="pnl-tag pnl-flat">未知</span> : <PnlTag value={bucket.netPnlTwd} />}</td>
      <td data-label="筆數">{bucket.verifiedTrades === null ? "—" : formatNumber(bucket.verifiedTrades) + " 筆"}</td>
      <td data-label="狀態"><StatusBadge tone={bucketTone(bucket.status)}>{bucketStatusText(bucket)}</StatusBadge></td>
    </tr>
  );
}
