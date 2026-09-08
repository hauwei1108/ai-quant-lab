import { DataStatusNotice, EmptyBlock, ErrorBlock, LoadingBlock, Panel, PanelHeading, StatusBadge } from "../../components";
import { formatMoney, formatNumber, formatPercent, formatTime, humanize, strategyName, pnlTone } from "../../format";
import type { HistoricalStrategiesResponse, HistoryRange, StrategyProfile, StrategyPerformance, ResearchTrial } from "../../types";
import type { AsyncState } from "../types";
import { SelectRange, TabPanel } from "../page-primitives";

export function StrategiesPanel({ active, state, range, setRange }: {
  active: boolean; state: AsyncState<HistoricalStrategiesResponse>; range: HistoryRange; setRange: (range: HistoryRange) => void;
}) {
  const data = state.data;
  return <TabPanel id="panel-strategies" tab="strategies" active={active}>
    <div className="page-heading"><div><div className="eyebrow">04 / STRATEGY RESEARCH</div><h2>策略研究</h2><p className="page-description">先理解規則，再對照回測與實際執行的結果。</p></div>
      <label className="inline-filter">Paper 期間 <SelectRange id="strategies-range" value={range} setValue={setRange} /></label>
    </div>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <>
      <DataStatusNotice status={data.data_status} message={"Paper 紀錄：" + data.data_message} missingDates={data.missing_dates} />
      <div className="strategy-library">
        {data.library.map(profile => <StrategyCard key={profile.id + profile.version} profile={profile}
          performance={data.strategies.find(item => item.strategy_id === profile.id && item.strategy_version === profile.version)}
          trial={data.research.trials.find(item => item.strategy_id === profile.id && item.strategy_version === profile.version)} />)}
      </div>
      {!data.library.length && <EmptyBlock message="目前部署版本沒有可讀取的策略定義" />}
      <Panel className="research-ledger"><PanelHeading eyebrow="RESEARCH HISTORY" title="已記錄回測" action={<span className="panel-note">{formatNumber(data.research.total_records)} 筆摘要 · 最多顯示最近 200 筆</span>} />
        {data.research.status === "integrity_failed" ? <ErrorBlock message="研究摘要校驗失敗，結果暫不顯示；Paper 資料仍可查看" /> :
          !data.research.trials.length ? <div className="compact-empty">尚無可讀取的研究摘要。舊回測不會因為清除明細，就被當作從未做過；目前歷史涵蓋尚未完整。</div> :
          <div className="table-wrap"><table className="data-table"><thead><tr><th>策略／版本</th><th>資料與樣本</th><th>單側成本</th><th>往返數</th><th>回測損益</th><th>記錄時間</th></tr></thead><tbody>
            {data.research.trials.map(trial => <tr key={trial.run_id}><td>{strategyName(trial.strategy_id)}<span className="table-subline">{trial.strategy_version}</span></td>
              <td>{trial.data_product ?? "未確認"}<span className="table-subline">{trial.sample.start} — {trial.sample.end}</span></td>
              <td>{formatNumber(trial.cost_points_per_side)} 點</td><td>{formatNumber(trial.round_trips)}</td>
              <td className={"pnl-" + (trial.integrity_failure ? "negative" : pnlTone(trial.net_pnl_points))}>{trial.integrity_failure ? "驗證未通過" : formatNumber(trial.net_pnl_points) + " 點"}</td>
              <td>{formatTime(trial.created_at)}</td></tr>)}
          </tbody></table></div>}
        <p className="data-footnote">回測使用歷史樣本與成本假設；Paper 使用實際模擬紀錄。商品、期間與成本不同時，請分開比較。</p>
      </Panel>
      <Panel className="research-question"><PanelHeading title="AI 是否增加價值" /><p>以固定規則為對照，先記錄 AI 建議，再比較相同條件下的結果。目前先呈現已記錄的建議與資料；成對收益、成本與樣本未齊前，不宣稱 AI 勝出。</p></Panel>
    </> : <EmptyBlock />}
  </TabPanel>;
}

function StrategyCard({ profile, performance, trial }: { profile: StrategyProfile; performance?: StrategyPerformance; trial?: ResearchTrial }) {
  const known = profile.id === "tmf-foreign-options-agreement-only" && profile.version === "0.1.0";
  return <Panel className="strategy-card">
    <div className="strategy-card-heading"><div><span className="eyebrow">{profile.product} / {humanize(profile.session)} / {profile.version}</span><h3>{strategyName(profile.id)}</h3></div>
      <StatusBadge>{humanize(profile.stage)}</StatusBadge></div>
    <p className="strategy-hypothesis">{known ? "觀察前一交易日外資期貨部位與變化，並要求選擇權方向一致，測試它是否有助於隔日日盤交易。" : profile.hypothesis}</p>
    <div className="strategy-comparison">
      <div><span className="summary-label">最近已記錄回測</span><strong>{trial && !trial.integrity_failure ? formatNumber(trial.net_pnl_points) + " 點" : "尚無可用結果"}</strong><small>{trial ? trial.sample.start + " — " + trial.sample.end : "等待研究摘要接入"}</small>{trial && <small>{trial.data_product ?? "商品未確認"} · 每側成本 {formatNumber(trial.cost_points_per_side)} 點 · {formatNumber(trial.round_trips)} 次往返</small>}</div>
      <div><span className="summary-label">Paper 淨損益</span><strong>{formatMoney(performance?.net_realized_pnl_twd)}</strong><small>{formatNumber(performance?.verified_trades)} 筆完整交易 · 勝率 {formatPercent(performance?.win_rate)}</small></div>
    </div>
    <dl className="strategy-rules">
      <div><dt>進場</dt><dd>{known ? "通過開盤跳空檢查後，依固定規則進場，最多一口。" : profile.entry}</dd></div>
      <div><dt>退出</dt><dd>{known ? "觸及凍結停損條件，或在日盤結束前平倉。" : profile.exit}</dd></div>
      <div><dt>研究成本假設</dt><dd>每次往返 {formatNumber(profile.round_trip_cost_points)} 點；實際交易費用另列。</dd></div>
    </dl>
    <details className="source-detail"><summary>原始假設與資料限制</summary><p>{profile.hypothesis}</p><p>{profile.signal}</p><p>{profile.evidence_note || "尚無額外研究限制說明"}</p><code>{profile.id}@{profile.version}</code></details>
  </Panel>;
}
