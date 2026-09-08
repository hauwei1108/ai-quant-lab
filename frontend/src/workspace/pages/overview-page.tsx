import { EmptyBlock, ErrorBlock, HistoricalTradeTable, LoadingBlock, MetricTile, Panel, PanelHeading, PerformanceChart, StatusBadge } from "../../components";
import { formatMoney, formatNumber, formatTime, humanize, pnlTone, statusTone, strategyName } from "../../format";
import type { HistoricalDayResponse, HistoricalPerformanceResponse, HistoricalTrade } from "../../types";
import type { AsyncState, Tab } from "../types";
import { TabPanel } from "../page-primitives";
import { TradingDetails } from "./trading-details";

export function OverviewPanel({ active, state, onGoTab, onSelectTrade }: {
  active: boolean;
  state: AsyncState<{ day: HistoricalDayResponse; performance: HistoricalPerformanceResponse | null }>;
  onGoTab: (tab: Tab) => void;
  onSelectTrade: (trade: HistoricalTrade) => void;
}) {
  const data = state.data;
  return <TabPanel id="panel-overview" tab="overview" active={active}>
    <div className="page-heading">
      <div><div className="eyebrow">01 / TODAY</div><h2>交易總覽</h2></div>
      <span className="panel-note">{data?.day.trading_date ?? "—"} · 日盤觀察</span>
    </div>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <OverviewContent {...data} onGoTab={onGoTab} onSelectTrade={onSelectTrade} /> : <EmptyBlock />}
  </TabPanel>;
}

function OverviewContent({ day, performance, onGoTab, onSelectTrade }: {
  day: HistoricalDayResponse; performance: HistoricalPerformanceResponse | null;
  onGoTab: (tab: Tab) => void; onSelectTrade: (trade: HistoricalTrade) => void;
}) {
  const today = day.today;
  const position = day.position.position;
  const pnl = day.pnl;
  const failed = today.status === "failed";
  const hasCurve = performance?.daily.some(point => point.cumulative_net_realized_pnl_twd !== null);
  const decision = today.decision;
  const observations = performance?.observations;
  const positionLabel = position.contracts === null ? "未確認"
    : position.contracts === 0 ? "0 口 · 空手"
    : Math.abs(position.contracts) + " 口 · " + (position.direction === "short" ? "空單" : "多單");
  return <>
    <section className={"run-summary run-" + (failed ? "failed" : today.status === "completed" ? "completed" : "pending")} aria-label="當日執行結果">
      <div className="run-status-mark" aria-hidden="true">{failed ? "!" : today.status === "completed" ? "✓" : "·"}</div>
      <div className="run-summary-copy"><span className="summary-label">今日執行</span>
        <h3>{today.status === "cash" ? "策略選擇空手" : humanize(today.status)}</h3>
        <p>{today.execution.message}</p>
      </div>
      <button className="text-link" type="button" onClick={() => onGoTab("operations")}>查看執行原因 →</button>
    </section>
    <section className="desk-kpis" aria-label="交易與部位摘要">
      <MetricTile label="今日已實現損益" value={formatMoney(pnl.today_realized_pnl_twd)} detail={pnl.today_realized_pnl_twd === null ? "尚未取得已實現損益" : "費用另列，不當作帳戶報酬率"} tone={pnlTone(pnl.today_realized_pnl_twd)} />
      <MetricTile label="最近核對部位" value={positionLabel} detail={position.as_of ? formatTime(position.as_of) + " 核對" : "尚無部位核對時間"} />
      <MetricTile label="持倉未實現損益" value={formatMoney(pnl.current_unrealized_pnl_twd)} detail={position.contracts === 0 ? "最近核對時沒有持倉" : "依最近價格觀察"} tone={pnlTone(pnl.current_unrealized_pnl_twd)} />
      <MetricTile label="可計算完整交易" value={formatNumber(performance?.metrics.verified_trades)} detail={formatNumber(performance?.metrics.partial_records) + " 筆紀錄仍有欄位缺漏"} />
    </section>
    <div className="desk-main-grid">
      <Panel className="desk-performance">
        <PanelHeading eyebrow="PERFORMANCE" title="累計交易成果" action={<button className="text-link" onClick={() => onGoTab("performance")}>查看績效 →</button>} />
        <div className="desk-pnl-value">{formatMoney(performance?.metrics.net_realized_pnl_twd)}</div>
        <p className="panel-note">可計算交易的已實現損益 − 費用 · {performance?.requested_from || "—"} 至 {performance?.requested_to || "—"}</p>
        {hasCurve && performance ? <PerformanceChart points={performance.daily} /> :
          <div className="evidence-empty"><strong>尚未累積可用的損益曲線</strong><span>交易與紀錄缺漏可直接在交易頁檢查；空白不代表零報酬。</span></div>}
        {observations && <div className="observation-strip">
          <span><strong>{observations.completed_days}</strong> 已完成日盤</span>
          <span><strong>{observations.cash_days}</strong> 完整空手日</span>
          <span><strong>{observations.failed_days}</strong> 執行失敗日</span>
          <span><strong>{observations.observed_days}</strong> 有紀錄日期</span>
        </div>}
      </Panel>
      <Panel className="desk-decision">
        <PanelHeading eyebrow="STRATEGY" title="今天執行的策略" />
        {decision ? <>
          <h3 className="strategy-title">{decision.strategy_id ? strategyName(decision.strategy_id) : "策略身分未確認"}</h3>
          <div className="decision-line"><StatusBadge tone={statusTone(decision.action)}>{humanize(decision.action)}</StatusBadge><span>{formatTime(decision.at)}</span></div>
          <p className="decision-rationale">{decision.rationale || "未保存決策理由"}</p>
          <button className="text-link" onClick={() => onGoTab("strategies")}>查看策略規則與研究狀態 →</button>
        </> : <div className="evidence-empty"><strong>今天沒有有效決策紀錄</strong><span>{failed ? "執行失敗與策略主動選擇空手是不同結果。" : "資料尚未齊備，不能判斷策略選擇。"}</span></div>}
        <div className="data-footnote">事件紀錄截至 {formatTime(day.evidence_as_of)}<br />資料更新時間與交易結果分開判讀。</div>
        <div className="advice-note"><strong>AI 盤中建議</strong>
          {today.advice ? <><span>{humanize(today.advice.action)} · {formatTime(today.advice.at)}</span><p>{today.advice.rationale || "本次沒有有效建議"}</p><small>{today.advice.position_effect === "none" ? "只記錄建議，部位依固定規則執行" : "參照當時執行政策"}</small></> : <p>尚無已記錄的盤中建議。成對收益資料未齊，暫不判斷 AI 增量價值。</p>}
        </div>
      </Panel>
    </div>
    <TradingDetails day={day} />
    <Panel className="recent-ledger">
      <PanelHeading eyebrow="TRADE JOURNAL" title="當日交易紀錄" action={<button className="text-link" onClick={() => onGoTab("trades")}>查看全部 →</button>} />
      {day.trades.trades.length ? <HistoricalTradeTable trades={day.trades.trades.slice(0, 5)} compact onSelect={onSelectTrade} /> :
        <div className="compact-empty">今天尚無交易紀錄。{failed ? "當日流程未成功執行。" : "請與上方策略決策一起判讀。"}</div>}
    </Panel>
  </>;
}
