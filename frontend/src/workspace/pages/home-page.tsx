import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { EmptyBlock, ErrorBlock, HistoricalTradeTable, LoadingBlock, MetricTile, Panel, PanelHeading, StatusBadge, TimelineSteps } from "../../components";
import { formatMoney, formatPercent, formatTime, humanize, pnlClass, statusTone, strategyName } from "../../format";
import { navigate, routeHash } from "../../router";
import type { DailyResearchReview, HistoricalDayResponse, HistoricalTrade, SelectionSummary, PaperSessionObservation } from "../../types";
import { PageFrame } from "../page-primitives";
import { useHomeData, type HomeData } from "../use-dashboard-data";
import { OrdersPanel, PositionDetail, PriceChartPanel, RiskPanel } from "./trading-details";

// Home keeps the 2026-08-28 order: status, position, P&L and system summary
// first, then Decision, Stage Timeline, Risk, orders, Performance, Recent Trades.
export function HomePage({ date, today, refreshNonce, onSelectTrade }: {
  date: string;
  today: string;
  refreshNonce: number;
  onSelectTrade: (trade: HistoricalTrade) => void;
}) {
  const state = useHomeData(date, refreshNonce);
  const data = state.data;
  return <PageFrame page="home" eyebrow="01 / TODAY" title="交易總覽" state={state}
    actions={<div className="page-actions">
      <span className="panel-note">{data?.day.trading_date ?? "—"} · 日盤觀察</span>
      {date !== today && <a className="text-link" href={routeHash({ name: "home" })}>回到今天</a>}
      <label className="date-control" htmlFor="trading-date">
        <span>交易日</span>
        <input id="trading-date" type="date" value={date} max={today}
          onChange={(event) => { if (event.target.value) navigate(event.target.value === today ? { name: "home" } : { name: "day", date: event.target.value }, { replace: true }); }} />
      </label>
    </div>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <HomeContent {...data} onSelectTrade={onSelectTrade} /> : <EmptyBlock />}
  </PageFrame>;
}

function HomeContent({ day, performance, sessions, onSelectTrade }: HomeData & { onSelectTrade: (trade: HistoricalTrade) => void }) {
  const today = day.today;
  const position = day.position.position;
  const pnl = day.pnl;
  const failed = today.status === "failed";
  const hasCurve = performance?.daily.some(point => point.cumulative_net_realized_pnl_twd !== null);
  const decision = today.decision;
  const observations = performance?.observations;
  const review = day.review ?? day.latest_review;
  const session = day.session;
  const holding = session.position.contracts !== null && session.position.contracts !== 0;
  const positionLabel = position.contracts === null ? "未確認"
    : position.contracts === 0 ? "0 口 · 空手"
    : Math.abs(position.contracts) + " 口 · " + (position.direction === "short" ? "空單" : "多單");
  return <div className="grid">
    <section className={"run-summary span-12 run-" + (failed ? "failed" : today.status === "completed" ? "completed" : "pending")} aria-label="當日執行結果" data-section="status">
      <div className="run-status-mark" aria-hidden="true">{failed ? "!" : today.status === "completed" ? "✓" : "·"}</div>
      <div className="run-summary-copy"><span className="summary-label">今日執行</span>
        <h3>{today.status === "cash" ? sessions.day?.evidence.risk ? "風控拒絕進場" : cashLabel(sessions.day?.evidence.cash_category) : humanize(today.status)}</h3>
        <p>{today.execution.message}</p>
      </div>
      <a className="text-link" href={routeHash({ name: "logs" })}>查看執行原因 →</a>
    </section>
    <MetricTile metric="position" section="position" label="最近核對部位" value={positionLabel} detail={position.as_of ? formatTime(position.as_of) + " 核對" : "尚無部位核對時間"} />
    <MetricTile metric="today-realized" section="pnl" label="今日已實現損益" value={formatMoney(pnl.today_realized_pnl_twd)} detail={pnl.evidence_message} pnl={pnl.today_realized_pnl_twd} />
    <MetricTile metric="today-net" label="今日淨損益" value={formatMoney(pnl.today_net_pnl_twd)} detail="已實現 − 費用 + 目前未實現；缺一項就不估算" pnl={pnl.today_net_pnl_twd} />
    <MetricTile metric="cumulative" label="累計淨損益" value={formatMoney(pnl.cumulative_pnl_twd)} detail="只累加有可靠 Evidence 的 Paper 結果" pnl={pnl.cumulative_pnl_twd} />
    <Panel section="system" className="system-panel">
      <PanelHeading eyebrow="SYSTEM" title="系統摘要" action={<StatusBadge tone={statusTone(day.system_status.status)}>{humanize(day.system_status.status)}</StatusBadge>} />
      <div className="system-facts">
        <div><span className="summary-label">狀態原因</span>{day.system_status.reasons.length
          ? <ul className="plain-list">{day.system_status.reasons.map(reason => <li key={reason}>{humanize(reason)}</li>)}</ul>
          : <span>系統沒有回報原因</span>}</div>
        <div><span className="summary-label">Host 排程與 Gate</span><strong>UNKNOWN</strong><small>Dashboard 唯讀，目前沒有 Host timer 與 Gate 的證據來源。</small></div>
      </div>
      <div className={`pnl-evidence-banner pnl-evidence-${pnl.evidence_status}`} role="status">
        <strong>損益證據</strong><span>{pnl.evidence_message}</span>
        <small>{pnl.as_of ? `截至 ${formatTime(pnl.as_of)}` : "尚無可核對時間"} · {humanize(pnl.source)}</small>
      </div>
    </Panel>
    {holding && <PositionDetail session={session} />}
    <Panel section="decision" className="desk-decision">
      <PanelHeading eyebrow="REGIME → SELECTOR → EXECUTION" title="今日選擇與執行" />
      <div className="decision-body">
        <div>
          {today.selection ? <SelectionFlow selection={today.selection} /> : <div className="evidence-empty"><strong>今天沒有 Selector 紀錄</strong><span>舊交易日或 Evidence 尚未接入；不能從最終 cash 反推是否曾選過策略。</span></div>}
        </div>
        <div>
          <div className="execution-decision">
            <span className="summary-label">03 / 最終執行</span>
            {decision ? <>
              <h3 className="strategy-title">{decision.strategy_id ? strategyName(decision.strategy_id) : "策略身分未確認"}</h3>
              <div className="decision-line"><StatusBadge tone={statusTone(decision.action)}>{humanize(decision.action)}</StatusBadge><span>{formatTime(decision.at)}</span></div>
              <p className="decision-rationale">{decision.rationale || "未保存決策理由"}</p>
              <a className="text-link" href={routeHash({ name: "strategies" })}>查看策略規則與研究狀態 →</a>
            </> : <div className="evidence-empty"><strong>今天沒有有效決策紀錄</strong><span>{failed ? "執行失敗與策略主動選擇空手是不同結果。" : "資料尚未齊備，不能判斷策略選擇。"}</span></div>}
          </div>
          <div className="data-footnote">事件紀錄截至 {formatTime(day.evidence_as_of)}<br />資料更新時間與交易結果分開判讀。</div>
          <div className="advice-note"><strong>AI 盤中建議</strong>
            {today.advice ? <><span>{humanize(today.advice.action)} · {formatTime(today.advice.at)}</span><p>{today.advice.rationale || "本次沒有有效建議"}</p><small>{today.advice.position_effect === "none" ? "只記錄建議，部位依固定規則執行" : "參照當時執行政策"}</small></> : <p>尚無已記錄的盤中建議。成對收益資料未齊，暫不判斷 AI 增量價值。</p>}
          </div>
        </div>
      </div>
    </Panel>
    <Panel section="timeline" className="timeline-panel"><PanelHeading title="已保存的交易階段" />
      <TimelineSteps expected={day.timeline.expected_stages} events={session.timeline} />
    </Panel>
    <RiskPanel session={session} />
    <OrdersPanel orders={session.orders} />
    {session.price_series.length > 1 && <PriceChartPanel session={session} />}
    <Panel section="performance" className="desk-performance">
      <PanelHeading eyebrow="PERFORMANCE" title="累計交易成果" action={<a className="text-link" href={routeHash({ name: "performance" })}>查看績效 →</a>} />
      <div className={"desk-pnl-value " + pnlClass(performance?.metrics.net_realized_pnl_twd)}>{formatMoney(performance?.metrics.net_realized_pnl_twd)}</div>
      <p className="panel-note">可計算交易的已實現損益 − 費用 · {performance?.requested_from || "—"} 至 {performance?.requested_to || "—"}</p>
      {hasCurve && performance ? <CumulativePnlChart points={performance.daily} /> :
        <div className="evidence-empty"><strong>尚未累積可用的損益曲線</strong><span>交易與紀錄缺漏可直接在交易頁檢查；空白不代表零報酬。</span></div>}
      {observations && <div className="observation-strip">
        <span><strong>{observations.completed_days}</strong> 已完成日盤</span>
        <span><strong>{observations.cash_days}</strong> 完整空手日</span>
        <span><strong>{observations.failed_days}</strong> 執行失敗日</span>
        <span><strong>{observations.observed_days}</strong> 有紀錄日期</span>
      </div>}
    </Panel>
    <Panel section="trades" className="recent-ledger">
      <PanelHeading eyebrow="TRADE JOURNAL" title="當日交易紀錄" action={<a className="text-link" href={routeHash({ name: "trades" })}>查看全部 →</a>} />
      {day.trades.trades.length ? <HistoricalTradeTable trades={day.trades.trades.slice(0, 5)} compact onSelect={onSelectTrade} /> :
        <div className="compact-empty">今天尚無交易紀錄。{failed ? "當日流程未成功執行。" : "請與上方策略決策一起判讀。"}</div>}
    </Panel>
    {day.mode === "paper" && <PaperSessionSummary sessions={sessions} />}
    <Panel section="review" className="daily-review-panel">
      <PanelHeading eyebrow="DAILY RESEARCH REVIEW" title="最近交易日覆盤" />
      {review ? <DailyReviewSummary review={review} /> : <div className="evidence-empty"><strong>尚無 Portfolio 每日覆盤</strong><span>日盤、夜盤及跨日持倉證據接入後，在次日盤前產生。</span></div>}
    </Panel>
  </div>;
}

function DailyReviewSummary({ review }: { review: DailyResearchReview }) {
  return <div className="daily-review-body">
    <div className="daily-review-head"><strong>{review.trading_date} · Portfolio 覆盤</strong><StatusBadge tone={review.status === "complete" ? "positive" : "warning"}>{review.status === "complete" ? "證據已核對" : "證據尚未齊全"}</StatusBadge></div>
    {review.subjects.map((subject, index) => <section key={`${subject.kind}-${subject.position_id ?? index}`} className="daily-review-checks" aria-label={subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"}>
      <div className="daily-review-head"><strong>{subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"} · {subject.exchange_trading_date} · {subject.strategy_id ? `${strategyName(subject.strategy_id)} ${subject.strategy_version ?? ""}` : subject.result === "cash" ? "Cash／未選策略" : "選擇未知"}</strong><span>{subject.result === "cash" ? "空手" : subject.result === "realized" ? <>已平倉 <span className={pnlClass(subject.realized_net_pnl_twd)}>{formatMoney(subject.realized_net_pnl_twd)}</span></> : subject.result === "not_observed" ? "退出尚未觀察" : "結果待核對"}</span></div>
      {subject.position_id && <p className="panel-note">部位：{subject.position_id}</p>}
      {subject.checks.map(check => <div key={check.code} className="daily-review-check">
        <span className="selection-badges"><StatusBadge tone={check.outcome === "supported" ? "positive" : "warning"}>{check.outcome === "supported" ? "符合" : check.outcome === "questioned" ? "待研究" : check.outcome === "not_observed" ? "尚未觀察" : "待補證據"}</StatusBadge></span>
        <div><strong>{check.question}</strong><p>{check.observation}</p></div>
      </div>)}
    </section>)}
    {review.questions.length === 0 && review.missing_evidence.length === 0 ? <p className="daily-review-clear">今日條件已核對，暫無新疑點；單日結果不決定策略去留。</p> : null}
    {review.questions.length > 0 && <div className="daily-review-questions"><strong>待驗證疑點</strong><ul>{review.questions.map((question, index) => <li key={`${question.lane}-${question.code}-${index}`}>{question.strategy_id ? `${strategyName(question.strategy_id)} · ` : ""}{question.question}{question.repeated && <span className="repeat-note">最近五份覆盤出現 {question.occurrences} 次</span>}</li>)}</ul></div>}
    {review.missing_evidence.length > 0 && <p className="daily-review-missing">缺少必要證據：{review.missing_evidence.join("、")}</p>}
    <small className="data-footnote">第 {review.revision} 版 · {formatTime(review.reviewed_at)} · 覆盤只提供研究線索，不改變交易權限。</small>
  </div>;
}

function SelectionFlow({ selection }: { selection: SelectionSummary }) {
  const regime = selection.regime;
  const auditPassed = selection.audit?.status === "observed" && selection.audit.direction_match === true && selection.audit.volatility_match === true;
  const selected = selection.candidate_strategy_id
    ? `${strategyName(selection.candidate_strategy_id)} · ${selection.candidate_strategy_version ?? "版本未知"}`
    : "Cash／沒有選定策略";
  return <div className="selection-flow">
    <div className="selection-step">
      <span className="summary-label">01 / TX 市場狀態</span>
      {regime ? <>
        <div className="selection-badges"><StatusBadge tone="neutral">{regime.direction}</StatusBadge><StatusBadge tone="neutral">{regime.volatility}</StatusBadge><StatusBadge tone={auditPassed ? "positive" : "warning"}>{auditPassed ? "確定性核對通過" : humanize(selection.audit?.status ?? "audit_pending")}</StatusBadge></div>
        <small>{regime.as_of} · 信心 {formatPercent(regime.confidence)}（不是獲利機率）</small>
      </> : <><strong>未提供 Regime</strong><small>可能是資料不足、人工 cash 或 Selector fallback。</small></>}
    </div>
    <div className="selection-step">
      <span className="summary-label">02 / 盤前 Selector</span>
      <strong>{selected}</strong>
      <small>Selector {selection.selector_version ?? "版本未知"} · {humanize(selection.source)} · {formatTime(selection.accepted_at)}</small>
      <p>{selection.rationale}</p>
      <details className="candidate-detail"><summary>查看 {selection.candidates.length} 個凍結候選</summary><ul>{selection.candidates.map(candidate =>
        <li key={`${candidate.strategy_id}@${candidate.strategy_version}`}><span>{strategyName(candidate.strategy_id)} · {candidate.strategy_version}</span><StatusBadge tone={candidate.eligible ? "positive" : "warning"}>{candidate.eligible ? "可評估" : "不符合"}</StatusBadge>{candidate.reason && <small>{humanize(candidate.reason)}</small>}</li>)}</ul></details>
    </div>
  </div>;
}

function cashLabel(category?: string): string {
  return ({ normal_cash: "策略條件未達，維持空手", data_insufficient_cash: "資料不足，維持空手", tool_failure_cash: "工具故障，維持空手", fallback_cash: "備援決策，維持空手" } as Record<string, string>)[category ?? ""] ?? "空手原因尚待核對";
}

function PaperSessionSummary({ sessions }: { sessions?: { day: PaperSessionObservation | null; night: PaperSessionObservation | null } }) {
  return <Panel section="evidence"><PanelHeading eyebrow="PAPER SESSION EVIDENCE" title="日夜盤執行證據" />
    <div className="daily-review-subjects">{(["day", "night"] as const).map(key => {
      const observed = sessions?.[key];
      const evidence = observed?.evidence;
      const selection = evidence?.risk ? "風控拒絕進場" : evidence?.selection_action === "cash" ? cashLabel(evidence.cash_category) : evidence?.entry_fill_count ? "已有確認成交" : "尚未觀察進場";
      return <section key={key} className="daily-review-checks" aria-label={key === "day" ? "日盤執行證據" : "夜盤執行證據"}>
        <div className="daily-review-head"><strong>{key === "day" ? "日盤" : "夜盤"} · {evidence?.trading_date ?? "未取得"}</strong><StatusBadge tone={observed?.outcome === "failed" ? "negative" : observed?.full_cycle_completed ? "positive" : "warning"}>{observed ? humanize(observed.outcome) : "讀取未完成"}</StatusBadge></div>
        <p>{observed ? selection : "尚無可核對結果；請重新整理。"}</p>
        {evidence?.risk && <p>風控原因：{humanize(evidence.risk.reason_code)}</p>}
        {observed && <><p className="panel-note">確認進場 {evidence?.entry_fill_count} 筆 · 確認退出 {evidence?.exit_fill_count} 筆 · {observed.full_cycle_completed ? "完整交易週期已觀察" : "完整交易週期尚未驗證"}</p>
          <details><summary>查看核對細節</summary><p>決策原因：{evidence?.decision_reason} · 排程：{humanize(observed.schedule_state)}</p>{evidence?.risk && <p>風控代碼：{evidence.risk.reason_code} · {humanize(evidence.risk.state)} · {formatTime(evidence.risk.observed_at)}</p>}<p>服務終態：{observed.services_completed ? "已確認" : "未確認"} · 帳本對帳：{observed.account_reconciled ? "已確認" : "未確認"}</p>{observed.unknowns.length > 0 && <p>待核對：{observed.unknowns.join("、")}</p>}</details></>}
      </section>;
    })}</div>
    <p className="panel-note">日期使用交易所交易日；夜盤可能從前一個交易日開始。空手不代表成交、持倉及退出流程已通過。</p>
  </Panel>;
}
