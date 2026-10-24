import { useState } from "react";
import { countedTrades, strategyKey, strategyStats, uncountedResults, type StrategyStats, type TradeExclusion, type TradeSelection } from "../../charts/aggregate";
import { DataStatusNotice, EmptyBlock, ErrorBlock, Facts, LoadingBlock, Panel, PnlTag, StatusBadge, type Fact } from "../../components";
import { formatDate, formatMoney, formatNumber, formatPercent, formatSignedNumber, formatTime, humanize, pnlClass, strategyName } from "../../format";
import { routeHash } from "../../router";
import type { HistoricalStrategiesResponse, HistoryRange, ResearchTrial, StrategyPerformance, StrategyProfile } from "../../types";
import { historyStatus, PageFrame, PageReadError, SelectRange } from "../page-primitives";
import { useStrategiesData, type StrategiesData } from "../use-dashboard-data";

// One row of the strategy list: a strategy version from the deployed library, the
// Paper records or the research ledger, whichever have it.
interface StrategyEntry {
  key: string;
  id: string;
  version: string | null;
  tag: string;
  profile?: StrategyProfile;
  performance?: StrategyPerformance;
  trials: ResearchTrial[];
}

/** The per-strategy Paper figures of the counted trades (Owner day rules); null when the performance or the trades read failed. */
export interface PaperView {
  selection: TradeSelection;
  stats: Map<string, StrategyStats>;
}

export function paperView(data: StrategiesData): PaperView | null {
  if (!data.performance || !data.trades) return null;
  const selection = countedTrades(data.trades, data.performance);
  return { selection, stats: strategyStats(selection, data.performance) };
}

const noExclusions = (): Record<TradeExclusion, number> => ({ not_portfolio: 0, open: 0, partial: 0, no_net: 0, day_not_known: 0, after_first_unknown: 0 });

/**
 * A strategy's figures. Without a counted row its 0 筆 and 淨 0 are proven only when the
 * known prefix exists, the selection is not capped and it has no closed trip the figures
 * miss (uncountedResults: also one exiting on the first unknown day or an unproven day);
 * otherwise every count and amount is null ("—").
 */
export function strategyFigures(view: PaperView, strategy: string): StrategyStats {
  const stats = view.stats.get(strategy);
  if (stats && stats.trades !== null && stats.trades > 0) return stats;
  const excluded = stats?.excluded ?? noExclusions();
  const zero = view.selection.knownThrough !== null && !view.selection.capped && uncountedResults(excluded) === 0 ? 0 : null;
  return { key: strategy, trades: zero, wins: zero, losses: zero, flats: zero, netPnlTwd: zero, winRate: null, profitFactor: null, averageWinTwd: null, averageLossTwd: null,
    maxRealizedDrawdownTwd: zero, lastExitDate: null, partial: stats?.partial ?? view.selection.capped, excluded };
}

// The deployed library first, then versions that only Paper records or only research
// summaries know about, so no record is left without a row to select. A trade of a
// version neither names still gets its row, so every counted trade is under one.
export function strategyEntries(data: HistoricalStrategiesResponse, view: PaperView | null): StrategyEntry[] {
  const entries = new Map<string, StrategyEntry>();
  const entry = (id: string, version: string | null, tag: string) => {
    const key = strategyKey(id, version);
    if (!entries.has(key)) entries.set(key, { key, id, version, tag, trials: [] });
    return entries.get(key)!;
  };
  for (const profile of data.library) entry(profile.id, profile.version, humanize(profile.stage)).profile = profile;
  for (const performance of data.strategies) entry(performance.strategy_id, performance.strategy_version, "不在目前部署版本").performance = performance;
  for (const trade of view ? [...view.selection.counted, ...view.selection.excludedTrades.map(item => item.trade)] : []) {
    if (trade.strategy_id !== null) entry(trade.strategy_id, trade.strategy_version, "不在目前部署版本");
  }
  if (data.research.status !== "integrity_failed") for (const trial of data.research.trials) entry(trial.strategy_id, trial.strategy_version, "只有研究紀錄").trials.push(trial);
  return [...entries.values()];
}

// The list row's Paper figures: net and count, 部分 when the selection is capped or the
// strategy has a closed trip the figures miss, and only "淨 —" when a read failed.
function PaperMeta({ view, strategy }: { view: PaperView | null; strategy: string }) {
  if (!view) return <> · 淨 —</>;
  const figures = strategyFigures(view, strategy);
  return <> · 淨 <span className={pnlClass(figures.netPnlTwd)}>{formatMoney(figures.netPnlTwd)}</span> · {figures.trades === null ? "—" : formatNumber(figures.trades)} 筆{figures.partial ? " · 部分" : ""}</>;
}

// FreqUI's left selector column. Left 3 columns: the strategies (the selected one is
// the teal row, aria-current) with their stage tags and Paper figures. Right 9 columns:
// its rules (5) and its Paper performance (4), then its recorded backtests (9).
export function StrategiesPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const state = useStrategiesData(range, refreshNonce);
  const data = state.data?.strategies ?? null;
  const view = state.data ? paperView(state.data) : null;
  const entries = data ? strategyEntries(data, view) : [];
  const selected = entries.find(item => item.key === selectedKey) ?? entries[0] ?? null;
  return <PageFrame page="strategies" title="策略研究" state={state} status={historyStatus(data)}
    toolbar={<label className="inline-filter" htmlFor="strategies-range">Paper 期間 <SelectRange id="strategies-range" value={range} setValue={setRange} /></label>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <PageReadError message={state.error} /> : data ? <div className="grid">
      <DataStatusNotice status={data.data_status} message={"Paper 紀錄：" + data.data_message} missingDates={data.missing_dates} />
      <Panel title="策略" span={3} flush section="strategy-list" className="column-fill">
        {entries.length ? <ul className="select-list" aria-label="策略清單">
          {entries.map(item => (
            <li key={item.key}>
              <button type="button" className={"select-row strategy-row" + (item === selected ? " is-selected" : "")} aria-current={item === selected ? "true" : undefined} onClick={() => setSelectedKey(item.key)}>
                <span className="strategy-row-name">{strategyName(item.id)}</span>
                <span className="strategy-row-meta">{item.version ?? "版本未知"}{item.profile ? ` · ${item.profile.product} · ${humanize(item.profile.session)}` : ""}<PaperMeta view={view} strategy={item.key} /></span>
                <StatusBadge>{item.tag}</StatusBadge>
              </button>
            </li>
          ))}
        </ul> : <EmptyBlock message="目前部署版本沒有可讀取的策略定義，也沒有 Paper 或研究紀錄" />}
        {(data.unknown_strategy_records ?? 0) > 0 && <p className="panel-pad tab-note">{formatNumber(data.unknown_strategy_records)} 筆 Paper 紀錄缺少策略身分，不歸入任何策略。</p>}
      </Panel>
      {selected && <div className="strategy-main span-9">
        <RulesPanel entry={selected} />
        <PaperPanel entry={selected} view={view} />
        <ResearchPanel entry={selected} data={data} />
      </div>}
    </div> : <EmptyBlock />}
  </PageFrame>;
}

function RulesPanel({ entry }: { entry: StrategyEntry }) {
  const profile = entry.profile;
  if (!profile) return (
    <Panel title={"規則 · " + strategyName(entry.id)} height={7} section="strategy-rules" className="strategy-rules">
      <p className="panel-line"><strong>目前部署版本沒有這個策略的規則定義</strong><span>{entry.tag}：只能看到它的 Paper 或研究紀錄。</span></p>
    </Panel>
  );
  // The research strategy in plain words; the original text stays one click away.
  const known = profile.id === "tmf-foreign-options-agreement-only" && profile.version === "0.1.0";
  return (
    <Panel title={"規則 · " + strategyName(profile.id)} height={7} pad section="strategy-rules" className="strategy-rules">
      <p className="strategy-meta">{profile.product} · {humanize(profile.session)} · {profile.version} · {humanize(profile.stage)}</p>
      <Facts className="strategy-facts" rows={[
        { name: "假設", value: known ? "觀察前一交易日外資期貨部位與變化，並要求選擇權方向一致，測試它是否有助於隔日日盤交易。" : profile.hypothesis },
        { name: "進場", value: known ? "通過開盤跳空檢查後，依固定規則進場，最多一口。" : profile.entry },
        { name: "退出", value: known ? "觸及凍結停損條件，或在日盤結束前平倉。" : profile.exit },
        { name: "研究成本假設", value: profile.round_trip_cost_points === null ? "—" : `每次往返 ${formatNumber(profile.round_trip_cost_points)} 點`, note: "實際交易費用另列" },
      ]} />
      <details className="source-detail"><summary>原始假設與資料限制</summary><p>{profile.hypothesis}</p><p>{profile.signal}</p><p>{profile.evidence_note || "尚無額外研究限制說明"}</p><code>{profile.id}@{profile.version}</code></details>
    </Panel>
  );
}

// The rows left out of the selected strategy's figures, each by the first rule it
// fails; old Paper and other-program records are their own fact.
function excludedLine(view: PaperView, figures: StrategyStats): string {
  const { excluded } = figures;
  const { firstUnknown, capped, loaded } = view.selection;
  return "不計入：部分紀錄 " + formatNumber(excluded.partial + excluded.no_net) + " · 未平倉 " + formatNumber(excluded.open) + " · 交易日未確認 " + formatNumber(excluded.day_not_known)
    + " · 第一個未知日" + (firstUnknown ? "（" + firstUnknown + "）" : "") + "之後 " + formatNumber(excluded.after_first_unknown)
    + (capped ? " · 只用最近 " + formatNumber(loaded) + " 筆（部分）" : "");
}

// Why a strategy's count is "—": no proven first day, a capped selection, or the
// closed trips its figures miss, by the rule each failed.
function missingCountNote({ selection }: PaperView, { excluded }: StrategyStats): string {
  if (selection.knownThrough === null) return "第一個交易日未確認";
  if (selection.capped) return "只用最近 " + formatNumber(selection.loaded) + " 筆（部分）";
  const missed = [
    ...(excluded.partial + excluded.no_net > 0 ? ["部分紀錄"] : []),
    ...(excluded.day_not_known > 0 ? ["交易日未確認"] : []),
    ...(excluded.after_first_unknown > 0 ? ["第一個未知日之後"] : []),
  ];
  return missed.join("、") + "的交易不計入";
}

// The figures come from the counted trades (the performance page's known prefix); the
// usage count is the server's row. The server row's own net, ratios and drawdown mix
// sources and bases, so they are not shown.
function PaperPanel({ entry, view }: { entry: StrategyEntry; view: PaperView | null }) {
  const performance = entry.performance;
  const usage: Fact[] = performance ? [{ name: "使用次數", value: performance.usage_count === null ? "—" : formatNumber(performance.usage_count) + " 次", note: "最近使用 " + formatTime(performance.last_used_at) }] : [];
  const figures = view ? strategyFigures(view, entry.key) : null;
  return (
    <Panel title="Paper 績效" height={7} pad section="strategy-paper" className="strategy-paper"
      info="依 Owner 的績效日規則：只計模型帳本已平倉、紀錄完整、出場交易日已確認、且在第一個無法確認日之前的交易，與「交易績效」頁的區間合計一致。舊 Paper 與其他程式的紀錄仍列在這裡的筆數與交易紀錄，但不計入績效。回測是點數，不與 TWD 合併。">
      {!view || !figures ? <>
        <p className="panel-line"><strong>績效讀取失敗</strong><span>淨損益與勝率未知，不是 0。</span></p>
        {usage.length > 0 && <Facts rows={usage} />}
      </> : !performance && !view.stats.has(entry.key) ? (
        <p className="panel-line"><strong>這段期間沒有這個策略的 Paper 紀錄</strong><span>{figures.trades === 0 ? "已確認的交易日內 0 筆，淨損益 0 TWD。" : "淨損益與勝率是 —，不是 0。"}</span></p>
      ) : <>
        <Facts rows={[
          { name: "淨損益", value: <PnlTag value={figures.netPnlTwd} />, note: "已實現 − 費用" },
          { name: "完整交易", value: (figures.trades === null ? "—" : formatNumber(figures.trades)) + " 筆", note: figures.trades === null ? missingCountNote(view, figures) : figures.partial ? "部分" : undefined },
          { name: "勝率", value: figures.trades ? formatPercent(figures.winRate) : "—" },
          { name: "Profit Factor", value: formatNumber(figures.profitFactor), note: figures.profitFactor === null && figures.trades ? "沒有虧損交易" : undefined },
          { name: "平均淨獲利", value: <span className={pnlClass(figures.averageWinTwd)}>{formatMoney(figures.averageWinTwd)}</span> },
          { name: "平均淨虧損", value: <span className={pnlClass(figures.averageLossTwd)}>{formatMoney(figures.averageLossTwd)}</span> },
          { name: "最大已實現回撤（依已確認交易日）", value: formatMoney(figures.maxRealizedDrawdownTwd, false) },
          { name: "最近出場日", value: formatDate(figures.lastExitDate) },
          ...usage,
          { name: "舊 Paper／其他程式紀錄（不計入績效）", value: <>{formatNumber(figures.excluded.not_portfolio)} 筆 <a className="text-link" href={routeHash({ name: "trades" })}>交易紀錄 →</a></> },
        ]} />
        <p className="tab-note" data-testid="strategy-excluded">{excludedLine(view, figures)}</p>
      </>}
    </Panel>
  );
}

function ResearchPanel({ entry, data }: { entry: StrategyEntry; data: HistoricalStrategiesResponse }) {
  const research = data.research;
  return (
    <Panel title="回測紀錄" height={6} flush section="research" className="strategy-research"
      action={<span className="panel-note">此版本 {entry.trials.length} 筆 · 全部 {formatNumber(research.total_records)} 筆摘要（最多顯示最近 200 筆）</span>}
      info="回測使用歷史樣本與成本假設；Paper 使用實際模擬紀錄。商品、期間與成本不同時，請分開比較。">
      {research.status === "integrity_failed" ? <ErrorBlock message="研究摘要校驗失敗，結果暫不顯示；Paper 資料仍可查看" /> :
        !entry.trials.length ? <p className="panel-line"><strong>這個策略版本沒有已記錄回測</strong><span>舊回測不會因為清除明細，就被當作從未做過；目前歷史涵蓋尚未完整。</span></p> :
        <table className="data-table research-table" aria-label="回測紀錄">
          <thead><tr><th>資料</th><th>樣本期間</th><th>單側成本</th><th>往返數</th><th>回測損益</th><th>記錄時間</th></tr></thead>
          <tbody>
            {entry.trials.map(trial => <tr key={trial.run_id}>
              <td data-label="資料">{trial.data_product ?? "未確認"}</td>
              <td data-label="樣本期間">{trial.sample.start} — {trial.sample.end}</td>
              <td data-label="單側成本">{trial.cost_points_per_side === null ? "—" : formatNumber(trial.cost_points_per_side) + " 點"}</td>
              <td data-label="往返數">{formatNumber(trial.round_trips)}</td>
              <td data-label="回測損益" className={trial.integrity_failure ? "text-bad" : pnlClass(trial.net_pnl_points)}>{trial.integrity_failure ? "驗證未通過" : trial.net_pnl_points === null ? "—" : formatSignedNumber(trial.net_pnl_points) + " 點"}</td>
              <td data-label="記錄時間">{formatTime(trial.created_at)}</td>
            </tr>)}
          </tbody>
        </table>}
    </Panel>
  );
}
