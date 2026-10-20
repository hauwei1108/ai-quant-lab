import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, Facts, LoadingBlock, Panel, PnlTag, StatusBadge } from "../../components";
import { formatNumber, formatPercent, formatSignedNumber, formatTime, humanize, pnlClass, strategyName } from "../../format";
import type { HistoryRange, StrategyProfile, StrategyPerformance, ResearchTrial } from "../../types";
import { historyStatus, PageFrame, SelectRange } from "../page-primitives";
import { useStrategiesData } from "../use-dashboard-data";

export function StrategiesPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const state = useStrategiesData(range, refreshNonce);
  const data = state.data;
  return <PageFrame page="strategies" title="策略研究" state={state} status={historyStatus(data)}
    toolbar={<label className="inline-filter" htmlFor="strategies-range">Paper 期間 <SelectRange id="strategies-range" value={range} setValue={setRange} /></label>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <div className="grid">
      <DataStatusNotice status={data.data_status} message={"Paper 紀錄：" + data.data_message} missingDates={data.missing_dates} />
      {data.library.map(profile => <StrategyCard key={profile.id + profile.version} profile={profile} single={data.library.length === 1}
        performance={data.strategies.find(item => item.strategy_id === profile.id && item.strategy_version === profile.version)}
        trial={data.research.trials.find(item => item.strategy_id === profile.id && item.strategy_version === profile.version)} />)}
      {!data.library.length && <EmptyBlock message="目前部署版本沒有可讀取的策略定義" />}
      <Panel title="已記錄回測" height={8} className="research-ledger"
        action={<span className="panel-note">{formatNumber(data.research.total_records)} 筆摘要 · 最多顯示最近 200 筆</span>}
        info="回測使用歷史樣本與成本假設；Paper 使用實際模擬紀錄。商品、期間與成本不同時，請分開比較。">
        {data.research.status === "integrity_failed" ? <ErrorBlock message="研究摘要校驗失敗，結果暫不顯示；Paper 資料仍可查看" /> :
          !data.research.trials.length ? <div className="compact-empty">尚無可讀取的研究摘要。舊回測不會因為清除明細，就被當作從未做過；目前歷史涵蓋尚未完整。</div> :
          <table className="data-table research-table"><thead><tr><th>策略／版本</th><th>資料與樣本</th><th>單側成本</th><th>往返數</th><th>回測損益</th><th>記錄時間</th></tr></thead><tbody>
            {data.research.trials.map(trial => <tr key={trial.run_id}><td data-label="策略／版本">{strategyName(trial.strategy_id)}<span className="table-subline">{trial.strategy_version}</span></td>
              <td data-label="資料與樣本">{trial.data_product ?? "未確認"}<span className="table-subline">{trial.sample.start} — {trial.sample.end}</span></td>
              <td data-label="單側成本">{formatNumber(trial.cost_points_per_side)} 點</td><td data-label="往返數">{formatNumber(trial.round_trips)}</td>
              <td data-label="回測損益" className={trial.integrity_failure ? "text-bad" : pnlClass(trial.net_pnl_points)}>{trial.integrity_failure ? "驗證未通過" : formatSignedNumber(trial.net_pnl_points) + " 點"}</td>
              <td data-label="記錄時間">{formatTime(trial.created_at)}</td></tr>)}
          </tbody></table>}
      </Panel>
      <Panel title="AI 是否增加價值" height={3} pad className="research-question"><p>以固定規則為對照，先記錄 AI 建議，再比較相同條件下的結果。目前先呈現已記錄的建議與資料；成對收益、成本與樣本未齊前，不宣稱 AI 勝出。</p></Panel>
    </div> : <EmptyBlock />}
  </PageFrame>;
}

function StrategyCard({ profile, performance, trial, single }: { profile: StrategyProfile; performance?: StrategyPerformance; trial?: ResearchTrial; single: boolean }) {
  const known = profile.id === "tmf-foreign-options-agreement-only" && profile.version === "0.1.0";
  return <Panel title={strategyName(profile.id)} span={single ? 12 : 6} height={8} pad className="strategy-card"
    action={<StatusBadge>{humanize(profile.stage)}</StatusBadge>}>
    <p className="strategy-meta">{profile.product} · {humanize(profile.session)} · {profile.version}</p>
    <p className="strategy-hypothesis">{known ? "觀察前一交易日外資期貨部位與變化，並要求選擇權方向一致，測試它是否有助於隔日日盤交易。" : profile.hypothesis}</p>
    <Facts rows={[
      { name: "最近已記錄回測", value: trial && !trial.integrity_failure ? <span className={pnlClass(trial.net_pnl_points)}>{formatSignedNumber(trial.net_pnl_points)} 點</span> : "尚無可用結果",
        note: trial ? `${trial.sample.start} — ${trial.sample.end} · ${trial.data_product ?? "商品未確認"} · 每側成本 ${formatNumber(trial.cost_points_per_side)} 點 · ${formatNumber(trial.round_trips)} 次往返` : "等待研究摘要接入" },
      { name: "Paper 淨損益", value: <PnlTag value={performance?.net_realized_pnl_twd} />, note: `${formatNumber(performance?.verified_trades)} 筆完整交易 · 勝率 ${formatPercent(performance?.win_rate)}` },
      { name: "進場", value: known ? "通過開盤跳空檢查後，依固定規則進場，最多一口。" : profile.entry },
      { name: "退出", value: known ? "觸及凍結停損條件，或在日盤結束前平倉。" : profile.exit },
      { name: "研究成本假設", value: `每次往返 ${formatNumber(profile.round_trip_cost_points)} 點`, note: "實際交易費用另列" },
    ]} className="strategy-facts" />
    <details className="source-detail"><summary>原始假設與資料限制</summary><p>{profile.hypothesis}</p><p>{profile.signal}</p><p>{profile.evidence_note || "尚無額外研究限制說明"}</p><code>{profile.id}@{profile.version}</code></details>
  </Panel>;
}
