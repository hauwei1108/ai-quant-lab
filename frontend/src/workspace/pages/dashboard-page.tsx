import { useMemo, useState } from "react";
import { strategyDailySeries, strategyKey } from "../../charts/aggregate";
import type { StrategyLine } from "../../charts/options/strategy-pnl";
import { seriesColorCount, useSeriesColors } from "../../charts/palette";
import { StrategyCumulativeChart, StrategyDailyChart } from "../../charts/strategy-pnl-chart";
import { DataStatusNotice, EmptyBlock, LoadingBlock, Panel, PnlTag, StatusBadge } from "../../components";
import { formatDate, formatMoney, formatNumber, formatPercent, formatShortDate, humanize, sideName, strategyName } from "../../format";
import { routeHash } from "../../router";
import type { HistoryRange, PortfolioLot } from "../../types";
import { historyStatus, PageFrame, PageReadError, SelectRange } from "../page-primitives";
import { useBotsData, type BotsData } from "../use-dashboard-data";
import { useRuntimeStatus } from "../runtime-status";
import { SessionJudgments } from "../session-judgments";
import { paperView, strategyEntries, strategyFigures, type PaperView } from "./strategies-page";

// FreqUI's Dashboard for several bots: each Paper strategy is one bot. Top: the bot
// comparison table (one row per strategy, the account's own row last). Below: the
// cumulative and daily net per strategy, and the open lots. The figures are the
// strategies page's (Owner day rules), so a strategy here and there always agree.

interface Bot {
  key: string;
  id: string;
  version: string | null;
  stage: string | null;
  /** In the active Paper program; null when the program is not known. */
  running: boolean | null;
  colorIndex: number;
}

// The Paper strategies. With the active program known: the strategies it runs, then any
// other strategy with a counted trade in the range (its P&L is in the account total).
// Without it: the deployed library and every strategy with a Paper record, in the
// strategies page's order. Research-only versions are never bots.
function botsOf(data: BotsData, view: PaperView | null): Bot[] {
  const program = data.strategies.paper_program;
  const running = new Set(program?.map(item => strategyKey(item.id, item.version)) ?? []);
  const entries = strategyEntries(data.strategies, view)
    .filter(entry => program ? running.has(entry.key) || view?.stats.has(entry.key) : entry.profile || entry.performance || view?.stats.has(entry.key));
  if (program) entries.sort((a, b) => Number(running.has(b.key)) - Number(running.has(a.key)));
  return entries.map((entry, index) => ({ key: entry.key, id: entry.id, version: entry.version, stage: entry.profile?.stage ?? null, running: program ? running.has(entry.key) : null, colorIndex: index % seriesColorCount }));
}

type Holding = { kind: "unknown" } | { kind: "not_read" } | { kind: "flat" } | { kind: "open"; lots: PortfolioLot[] };

// A strategy's lots in the book now. Only a trusted, readable book proves 空手.
function holdingOf(positions: BotsData["positions"], bot: Bot): Holding {
  if (positions === "not_read") return { kind: "not_read" };
  if (!positions || positions.positions === null || (positions.status !== "holding" && positions.status !== "flat")) return { kind: "unknown" };
  const lots = positions.positions.filter(lot => lot.strategy_id === bot.id && (bot.version === null || lot.strategy_version === bot.version));
  return lots.length ? { kind: "open", lots } : { kind: "flat" };
}

const signedContracts = (lots: PortfolioLot[]) => lots.reduce((sum, lot) => sum + (lot.side === "long" ? lot.contracts : -lot.contracts), 0);

function HoldingCell({ holding }: { holding: Holding }) {
  if (holding.kind === "not_read") return <>—</>;
  if (holding.kind === "unknown") return <strong>UNKNOWN</strong>;
  if (holding.kind === "flat") return <>空手</>;
  return <>{holding.lots.map(lot => <span key={lot.position_id} className="bot-lot">{sideName(lot.side)} {formatNumber(lot.contracts)} 口 @ {formatNumber(lot.entry_price_twd)}</span>)}</>;
}

function unrealizedOf(holding: Holding): number | null {
  if (holding.kind === "flat") return 0;
  if (holding.kind !== "open") return null;
  return holding.lots.some(lot => lot.unrealized_pnl_twd === null) ? null : holding.lots.reduce((sum, lot) => sum + lot.unrealized_pnl_twd!, 0);
}

// The account holds only the strategies' net: two opposite lots are 0 contracts at the broker.
function accountHolding(positions: BotsData["positions"]): string {
  if (positions === "not_read") return "—";
  if (!positions || positions.positions === null || (positions.status !== "holding" && positions.status !== "flat")) return "UNKNOWN";
  const net = signedContracts(positions.positions);
  return net === 0 ? (positions.positions.length ? "淨 0 口（互抵）" : "空手") : `淨${net > 0 ? "多" : "空"} ${formatNumber(Math.abs(net))} 口`;
}

function accountUnrealized(positions: BotsData["positions"]): number | null {
  if (positions === "not_read" || !positions) return null;
  return positions.account.unrealized_pnl_twd;
}

const wonLost = (wins: number | null, losses: number | null) => (wins === null || losses === null ? "" : `（${formatNumber(wins)} 勝 / ${formatNumber(losses)} 負）`);

export function DashboardPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const state = useBotsData(range, refreshNonce);
  const runtime = useRuntimeStatus();
  const data = state.data;
  const view = useMemo(() => (data ? paperView(data) : null), [data]);
  const bots = useMemo(() => (data ? botsOf(data, view) : []), [data, view]);
  // FreqUI's bot checkboxes: which strategies the charts draw (all at first).
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const colors = useSeriesColors();
  const metrics = data?.performance?.metrics ?? null;
  const strategies = data?.strategies ?? null;

  const daily = useMemo(() => (view && data?.performance ? strategyDailySeries(view.selection, data.performance, bots.map(bot => bot.key)) : null), [view, data, bots]);
  const lines: StrategyLine[] = useMemo(() => (daily ? daily.series.flatMap(series => {
    const bot = bots.find(item => item.key === series.key)!;
    return hidden.has(bot.key) ? [] : [{ series, name: strategyName(bot.id), color: colors[bot.colorIndex] }];
  }) : []), [daily, bots, hidden, colors]);
  const toggle = (key: string) => setHidden(current => {
    const next = new Set(current);
    if (next.has(key)) next.delete(key); else next.add(key);
    return next;
  });

  const chartEmpty = !view || !data?.performance ? "績效讀取失敗：各策略損益未知，不是 0。"
    : !daily || daily.days.length === 0 ? "還沒有已確認的交易日，各策略損益尚無可畫的資料。"
    : lines.length === 0 ? "沒有勾選任何策略。" : null;
  const prefixNote = metrics?.first_unknown_trading_date
    ? `只畫到 ${formatShortDate(metrics.known_through_trading_date)}；${formatShortDate(metrics.first_unknown_trading_date)} 起的交易日無法確認，不畫成 0。`
    : "只畫已確認的交易日；沒有交易的已確認日為 0。";

  return <PageFrame page="dashboard" title="儀表板" state={state} status={historyStatus(strategies)}
    toolbar={<label className="inline-filter" htmlFor="dashboard-range">Paper 期間 <SelectRange id="dashboard-range" value={range} setValue={setRange} /></label>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <PageReadError message={state.error} /> : data && strategies ? <div className="grid">
      <DataStatusNotice status={strategies.data_status} message={"Paper 紀錄：" + strategies.data_message} missingDates={strategies.missing_dates} />
      {data.sessions && <Panel title="日盤／夜盤判斷" section="bot-sessions"
        info="目前交易日每一盤的策略判斷：進場或空手，以及原因。夜盤屬於下一個交易日，例如星期五晚上的夜盤算在下週一。">
        <div className="panel-pad"><SessionJudgments sessions={data.sessions} current={runtime.data?.clock.session} /></div>
      </Panel>}
      <Panel title="策略比較" flush section="bot-comparison"
        info="一個策略就像 FreqUI 的一個 bot：各自 1 口、各自停損與記帳。帳戶只持有各策略部位的淨值，例如一個做多、一個做空時帳戶是 0 口。損益依 Owner 的績效日規則，只計已平倉、紀錄完整、出場日已確認的交易，與策略頁、績效頁一致。勾選決定下方圖表畫哪些策略。">
        {bots.length === 0 ? <EmptyBlock message="目前部署版本沒有策略，也沒有 Paper 紀錄" /> : <div className="table-scroll">
          <table className="data-table bot-table" aria-label="策略比較">
            <thead><tr><th>圖表</th><th>策略</th><th>階段</th><th>目前持倉</th><th>未實現</th><th>已實現淨損益</th><th>交易數</th><th>勝率</th><th>Profit Factor</th><th>最大回撤</th><th>最近出場</th></tr></thead>
            <tbody>
              {bots.map(bot => {
                const figures = view ? strategyFigures(view, bot.key) : null;
                const holding = holdingOf(data.positions, bot);
                return <tr key={bot.key}>
                  <td data-label="圖表"><input type="checkbox" checked={!hidden.has(bot.key)} onChange={() => toggle(bot.key)} aria-label={"在圖表顯示 " + strategyName(bot.id)} /></td>
                  <td data-label="策略" className="bot-name"><span className={"series-swatch series-" + (bot.colorIndex + 1)} aria-hidden="true" /><a className="bot-link" href={routeHash({ name: "trades", strategy: bot.id })} title="這個策略的交易紀錄">{strategyName(bot.id)}</a><span className="bot-version"> · {bot.version ?? "版本未知"}</span></td>
                  <td data-label="階段">{bot.running === false ? <StatusBadge>已不在 Paper</StatusBadge> : bot.running ? <StatusBadge tone="positive">Paper 執行中</StatusBadge> : bot.stage ? <StatusBadge>{humanize(bot.stage)}</StatusBadge> : <StatusBadge>不在目前部署版本</StatusBadge>}</td>
                  <td data-label="目前持倉"><HoldingCell holding={holding} /></td>
                  <td data-label="未實現">{holding.kind === "not_read" ? "—" : <PnlTag value={unrealizedOf(holding)} />}</td>
                  <td data-label="已實現淨損益"><PnlTag value={figures?.netPnlTwd ?? null} />{figures?.partial ? <span className="bot-note">部分</span> : null}</td>
                  <td data-label="交易數">{figures?.trades === null || !figures ? "—" : formatNumber(figures.trades)}{figures ? wonLost(figures.wins, figures.losses) : ""}</td>
                  <td data-label="勝率">{figures?.trades ? formatPercent(figures.winRate) : "—"}</td>
                  <td data-label="Profit Factor">{formatNumber(figures?.profitFactor ?? null)}</td>
                  <td data-label="最大回撤">{formatMoney(figures?.maxRealizedDrawdownTwd ?? null, false)}</td>
                  <td data-label="最近出場">{formatDate(figures?.lastExitDate ?? null)}</td>
                </tr>;
              })}
            </tbody>
            <tfoot>
              <tr className="bot-total">
                <td className="bot-empty" />
                <th scope="row" className="bot-name">帳戶合計</th>
                <td className="bot-empty" />
                <td data-label="目前持倉">{accountHolding(data.positions)}</td>
                <td data-label="未實現">{data.positions === "not_read" ? "—" : <PnlTag value={accountUnrealized(data.positions)} />}</td>
                <td data-label="已實現淨損益"><PnlTag value={metrics?.net_realized_pnl_twd ?? null} /></td>
                <td data-label="交易數">{formatNumber(metrics?.verified_trades ?? null)}{metrics ? wonLost(metrics.winning_trades, metrics.losing_trades) : ""}</td>
                <td data-label="勝率">{metrics?.verified_trades ? formatPercent(metrics.win_rate) : "—"}</td>
                <td data-label="Profit Factor">{formatNumber(metrics?.profit_factor ?? null)}</td>
                <td data-label="最大回撤">{formatMoney(metrics?.max_realized_drawdown_twd ?? null, false)}</td>
                <td className="bot-empty" />
              </tr>
            </tfoot>
          </table>
        </div>}
        {(strategies.unknown_strategy_records ?? 0) > 0 && <p className="panel-pad tab-note">{formatNumber(strategies.unknown_strategy_records)} 筆 Paper 紀錄缺少策略身分，只計入帳戶合計。</p>}
      </Panel>
      <Panel title="累計淨損益（各策略）" span={6} height={7} flush section="bot-cumulative"
        info="每條線是一個策略自己的累計已實現淨損益（虛擬 1 口），粗線是帳戶合計（各策略相加）。帳戶實際成交因互抵而少付的費用另見績效頁。">
        {chartEmpty ? <p className="chart-empty">{chartEmpty}</p> : <StrategyCumulativeChart days={daily!.days} lines={lines} />}
        {!chartEmpty && <p className="chart-note">{prefixNote}</p>}
      </Panel>
      <Panel title="每日淨損益（各策略）" span={6} height={7} flush section="bot-daily"
        info="每天一根長條，依策略分色堆疊；同一天的各段加起來就是帳戶當天的已實現淨損益。">
        {chartEmpty ? <p className="chart-empty">{chartEmpty}</p> : <StrategyDailyChart days={daily!.days} lines={lines} />}
        {!chartEmpty && <p className="chart-note">{prefixNote}</p>}
      </Panel>
    </div> : <EmptyBlock />}
  </PageFrame>;
}
