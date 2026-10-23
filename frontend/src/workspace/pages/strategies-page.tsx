import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, Facts, LoadingBlock, Panel, PnlTag, StatusBadge } from "../../components";
import { formatMoney, formatNumber, formatPercent, formatSignedNumber, formatTime, humanize, pnlClass, strategyName } from "../../format";
import type { HistoricalStrategiesResponse, HistoryRange, ResearchTrial, StrategyPerformance, StrategyProfile } from "../../types";
import { historyStatus, PageFrame, PageReadError, SelectRange } from "../page-primitives";
import { useStrategiesData } from "../use-dashboard-data";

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

// The deployed library first, then versions that only Paper records or only research
// summaries know about, so no record is left without a row to select.
function strategyEntries(data: HistoricalStrategiesResponse): StrategyEntry[] {
  const entries = new Map<string, StrategyEntry>();
  const entry = (id: string, version: string | null, tag: string) => {
    const key = id + "@" + (version ?? "");
    if (!entries.has(key)) entries.set(key, { key, id, version, tag, trials: [] });
    return entries.get(key)!;
  };
  for (const profile of data.library) entry(profile.id, profile.version, humanize(profile.stage)).profile = profile;
  for (const performance of data.strategies) entry(performance.strategy_id, performance.strategy_version, "不在目前部署版本").performance = performance;
  if (data.research.status !== "integrity_failed") for (const trial of data.research.trials) entry(trial.strategy_id, trial.strategy_version, "只有研究紀錄").trials.push(trial);
  return [...entries.values()];
}

// FreqUI's left selector column. Left 3 columns: the strategies (the selected one is
// the teal row, aria-current) with their stage tags. Right 9 columns: its rules (5) and its Paper
// performance (4), then its recorded backtests (9).
export function StrategiesPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const state = useStrategiesData(range, refreshNonce);
  const data = state.data;
  const entries = data ? strategyEntries(data) : [];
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
                <span className="strategy-row-meta">{item.version ?? "版本未知"}{item.profile ? ` · ${item.profile.product} · ${humanize(item.profile.session)}` : ""}</span>
                <StatusBadge>{item.tag}</StatusBadge>
              </button>
            </li>
          ))}
        </ul> : <EmptyBlock message="目前部署版本沒有可讀取的策略定義，也沒有 Paper 或研究紀錄" />}
        {(data.unknown_strategy_records ?? 0) > 0 && <p className="panel-pad tab-note">{formatNumber(data.unknown_strategy_records)} 筆 Paper 紀錄缺少策略身分，不歸入任何策略。</p>}
      </Panel>
      {selected && <div className="strategy-main span-9">
        <RulesPanel entry={selected} />
        <PaperPanel entry={selected} />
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

function PaperPanel({ entry }: { entry: StrategyEntry }) {
  const performance = entry.performance;
  const traded = (performance?.verified_trades ?? 0) > 0;
  return (
    <Panel title="Paper 績效" height={7} pad section="strategy-paper" className="strategy-paper"
      info="Paper 使用實際模擬紀錄；回測使用歷史樣本與成本假設。商品、期間與成本不同時，請分開比較。AI 是否增加價值：以固定規則為對照，先記錄 AI 建議再比較相同條件下的結果；成對收益、成本與樣本未齊前，不宣稱 AI 勝出。">
      {!performance ? <p className="panel-line"><strong>這段期間沒有這個策略的 Paper 紀錄</strong><span>淨損益與勝率是 —，不是 0。</span></p> : (
        <Facts rows={[
          { name: "Paper 淨損益", value: <PnlTag value={performance.net_realized_pnl_twd} />, note: "已實現 − 費用" },
          { name: "完整交易", value: performance.verified_trades === null ? "—" : formatNumber(performance.verified_trades) + " 筆", note: formatNumber(performance.partial_records) + " 筆部分紀錄另列" },
          { name: "勝率", value: traded ? formatPercent(performance.win_rate) : "—" },
          { name: "Profit Factor", value: traded ? formatNumber(performance.profit_factor) : "—" },
          { name: "最大已實現回撤", value: formatMoney(performance.max_realized_drawdown_twd, false) },
          { name: "使用次數", value: performance.usage_count === null ? "—" : formatNumber(performance.usage_count) + " 次", note: "最近 " + formatTime(performance.last_used_at) },
        ]} />
      )}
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
