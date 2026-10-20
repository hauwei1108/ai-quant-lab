import { CumulativePnlChart } from "../../charts/cumulative-pnl-chart";
import { CodeLabel, CodeWithLabel, EmptyBlock, ErrorBlock, Facts, HistoricalTradeTable, LoadingBlock, Panel, PnlTag, StatusBadge, StatusLight, TimelineSteps } from "../../components";
import { formatEventTime, formatMoney, formatPercent, formatShortDate, formatTime, humanize, pnlClass, statusTone, strategyName } from "../../format";
import { navigate, routeHash } from "../../router";
import type { DailyResearchReview, HistoricalTrade, SelectionSummary, PaperSessionObservation } from "../../types";
import { PageFrame, type PageStatusInput } from "../page-primitives";
import type { StatusTone } from "../page-status";
import { useHomeData, type HomeData } from "../use-dashboard-data";
import { OrdersPanel, PositionDetail, PriceChartPanel, RiskPanel } from "./trading-details";

function positionText(contracts: number | null, direction: string | null): string {
  if (contracts === null) return "未確認";
  if (contracts === 0) return "0 口 · 空手";
  return Math.abs(contracts) + " 口 · " + (direction === "short" ? "空單" : "多單");
}

function runTone({ day }: HomeData): StatusTone {
  if (day.today.status === "failed") return "error";
  return day.system_status.status === "normal" ? "ok" : "warn";
}

// The navbar pill and tab title come from this page's own read: the position as
// last reconciled and the time of the newest event, not the time of the read.
function homeStatus(data: HomeData, date: string, today: string): PageStatusInput {
  const contracts = data.day.position.position.contracts;
  const label = contracts === null ? "部位 UNKNOWN" : contracts === 0 ? "空手" : "持倉中";
  return {
    tone: runTone(data),
    label: date === today ? label : formatShortDate(date) + " " + label,
    eventLabel: "事件截至",
    eventText: data.day.evidence_as_of ? formatEventTime(data.day.evidence_as_of) : null,
    ...(date === today ? { openCount: contracts === null ? null : Math.abs(contracts) } : {}),
  };
}

// Home keeps the 2026-08-28 order: status, position, P&L and system summary
// first, then Decision, Stage Timeline, Risk, orders, Performance, Recent Trades.
export function HomePage({ date, today, refreshNonce, onSelectTrade, selectedTradeId }: {
  date: string;
  today: string;
  refreshNonce: number;
  onSelectTrade: (trade: HistoricalTrade) => void;
  selectedTradeId: string | null;
}) {
  const state = useHomeData(date, refreshNonce);
  const data = state.data;
  return <PageFrame page="home" title="交易總覽" state={state} status={data ? homeStatus(data, date, today) : undefined}
    toolbar={<>
      <span className="toolbar-note">{data?.day.trading_date ?? "—"} · 日盤觀察</span>
      <div className="toolbar-actions">
        {date !== today && <a className="text-link" href={routeHash({ name: "home" })}>回到今天</a>}
        <label className="date-control" htmlFor="trading-date">
          <span>交易日</span>
          <input id="trading-date" type="date" value={date} max={today}
            onChange={(event) => { if (event.target.value) navigate(event.target.value === today ? { name: "home" } : { name: "day", date: event.target.value }, { replace: true }); }} />
        </label>
      </div>
    </>}>
    {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? <HomeContent {...data} isToday={date === today} onSelectTrade={onSelectTrade} selectedTradeId={selectedTradeId} /> : <EmptyBlock />}
  </PageFrame>;
}

function HomeContent({ day, performance, sessions, isToday, onSelectTrade, selectedTradeId }: HomeData & { isToday: boolean; onSelectTrade: (trade: HistoricalTrade) => void; selectedTradeId: string | null }) {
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
  const runTitle = today.status === "cash" ? sessions.day?.evidence.risk ? "風控拒絕進場" : cashLabel(sessions.day?.evidence.cash_category) : humanize(today.status);
  return <div className="grid">
    <Panel title="今日狀態" span={6} height={6} pad className="today-panel">
      <section className="lead" aria-label="當日執行結果" data-section="status">
        <div className="lead-line">
          <StatusLight tone={failed ? "error" : today.status === "completed" ? "ok" : "unknown"} />
          <span className="lead-name">今日執行：</span>
          <h4 className="lead-value">{runTitle}</h4>
        </div>
        <p className="lead-note">{today.execution.message} <a className="text-link" href={routeHash({ name: "logs" })}>查看執行原因 →</a></p>
      </section>
      <Facts rows={[
        { metric: "position", section: "position", name: "最近核對部位", value: positionText(position.contracts, position.direction), note: position.as_of ? formatTime(position.as_of) + " 核對" : "尚無部位核對時間" },
        { metric: "today-realized", section: "pnl", name: "今日已實現損益", value: <span className={pnlClass(pnl.today_realized_pnl_twd)}>{formatMoney(pnl.today_realized_pnl_twd)}</span>, note: pnl.evidence_message },
        { metric: "today-net", name: "今日淨損益", value: <PnlTag value={pnl.today_net_pnl_twd} />, info: "已實現 − 費用 + 目前未實現；缺一項就不估算。" },
        { metric: "cumulative", name: "累計淨損益", value: <PnlTag value={pnl.cumulative_pnl_twd} />, info: "只累加有可靠 Evidence 的 Paper 結果。" },
      ]} />
    </Panel>
    <Panel title="系統摘要" span={6} height={6} pad section="system" className="system-panel"
      action={<StatusBadge tone={statusTone(day.system_status.status)}>{humanize(day.system_status.status)}</StatusBadge>}>
      <Facts rows={[
        { name: "狀態原因", value: day.system_status.reasons.length
          ? <ul className="plain-list">{day.system_status.reasons.map(reason => <li key={reason}><CodeLabel code={reason} /></li>)}</ul>
          : "系統沒有回報原因" },
        { name: "Host 排程與 Gate", value: "UNKNOWN", info: "Dashboard 唯讀，目前沒有 Host timer 與 Gate 的證據來源。" },
        { name: "Runtime 在線", value: "UNKNOWN", note: "需要 Phase 2a 的 /api/status" },
      ]} />
      <div className={`pnl-evidence-banner pnl-evidence-${pnl.evidence_status}`} role="status">
        <strong>損益證據</strong><span>{pnl.evidence_message}</span>
        <small>{pnl.as_of ? `截至 ${formatTime(pnl.as_of)}` : "尚無可核對時間"} · {humanize(pnl.source)}</small>
      </div>
    </Panel>
    {holding && <PositionDetail session={session} />}
    <Panel title="今日選擇與執行" height={7} pad section="decision" className="desk-decision" info="Regime → Selector → Execution：盤前市場狀態、Selector 選出的策略，以及最後實際執行的決策。">
      <div className="decision-body">
        <div>
          {today.selection ? <SelectionFlow selection={today.selection} /> : <div className="evidence-empty"><strong>今天沒有 Selector 紀錄</strong><span>舊交易日或 Evidence 尚未接入；不能從最終 cash 反推是否曾選過策略。</span></div>}
        </div>
        <div>
          <div className="execution-decision">
            <span className="step-label">03 / 最終執行</span>
            {decision ? <>
              <p className="strategy-title"><strong>{decision.strategy_id ? strategyName(decision.strategy_id) : "策略身分未確認"}</strong></p>
              <div className="decision-line"><StatusBadge tone={statusTone(decision.action)}>{humanize(decision.action)}</StatusBadge><span>{formatTime(decision.at)}</span></div>
              <p className="decision-rationale">{decision.rationale || "未保存決策理由"}</p>
              <a className="text-link" href={routeHash({ name: "strategies" })}>查看策略規則與研究狀態 →</a>
            </> : <div className="evidence-empty"><strong>今天沒有有效決策紀錄</strong><span>{failed ? "執行失敗與策略主動選擇空手是不同結果。" : "資料尚未齊備，不能判斷策略選擇。"}</span></div>}
          </div>
          <p className="data-footnote">事件紀錄截至 {formatTime(day.evidence_as_of)}；資料更新時間與交易結果分開判讀。</p>
          <div className="advice-note"><span className="step-label">AI 盤中建議</span>
            {today.advice ? <><p><strong>{humanize(today.advice.action)}</strong> · {formatTime(today.advice.at)}</p><p>{today.advice.rationale || "本次沒有有效建議"}</p><small>{today.advice.position_effect === "none" ? "只記錄建議，部位依固定規則執行" : "參照當時執行政策"}</small></> : <p>尚無已記錄的盤中建議。成對收益資料未齊，暫不判斷 AI 增量價值。</p>}
          </div>
        </div>
      </div>
    </Panel>
    <Panel title="已保存的交易階段" height={3} pad section="timeline" className="timeline-panel">
      <TimelineSteps expected={day.timeline.expected_stages} events={session.timeline} />
    </Panel>
    <RiskPanel session={session} />
    <OrdersPanel orders={session.orders} />
    <PriceChartPanel session={session} decision={today.decision} trades={day.trades.trades} tradingDate={day.trading_date} isToday={isToday} />
    <Panel title="累計交易成果" height={8} pad flush section="performance" className="desk-performance"
      action={<a className="text-link" href={routeHash({ name: "performance" })}>查看績效 →</a>}>
      <p className="lead-sentence">Paper 期間累計淨損益 <PnlTag className="desk-pnl-value" value={performance?.metrics.net_realized_pnl_twd} />
        <span className="fact-note">可計算交易的已實現損益 − 費用 · {performance?.requested_from || "—"} 至 {performance?.requested_to || "—"}</span></p>
      {hasCurve && performance ? <CumulativePnlChart points={performance.daily} /> :
        <div className="evidence-empty"><strong>尚未累積可用的損益曲線</strong><span>交易與紀錄缺漏可直接在交易頁檢查；空白不代表零報酬。</span></div>}
      {observations && <p className="observation-strip">
        <span><strong>{observations.completed_days}</strong> 已完成日盤</span>
        <span><strong>{observations.cash_days}</strong> 完整空手日</span>
        <span><strong>{observations.failed_days}</strong> 執行失敗日</span>
        <span><strong>{observations.observed_days}</strong> 有紀錄日期</span>
      </p>}
    </Panel>
    <Panel title="當日交易紀錄" height={5} section="trades" className="recent-ledger"
      action={<a className="text-link" href={routeHash({ name: "trades" })}>查看全部 →</a>}>
      {day.trades.trades.length ? <HistoricalTradeTable trades={day.trades.trades.slice(0, 5)} compact onSelect={onSelectTrade} selectedId={selectedTradeId} /> :
        <div className="compact-empty">今天尚無交易紀錄。{failed ? "當日流程未成功執行。" : "請與上方策略決策一起判讀。"}</div>}
    </Panel>
    {day.mode === "paper" && <PaperSessionSummary sessions={sessions} />}
    <Panel title="最近交易日覆盤" span={day.mode === "paper" ? 6 : 12} height={8} pad section="review" className="daily-review-panel">
      {review ? <DailyReviewSummary review={review} /> : <div className="evidence-empty"><strong>尚無 Portfolio 每日覆盤</strong><span>日盤、夜盤及跨日持倉證據接入後，在次日盤前產生。</span></div>}
    </Panel>
  </div>;
}

function DailyReviewSummary({ review }: { review: DailyResearchReview }) {
  return <div className="daily-review-body">
    <div className="daily-review-head"><strong>{review.trading_date} · Portfolio 覆盤</strong><StatusBadge tone={review.status === "complete" ? "positive" : "warning"}>{review.status === "complete" ? "證據已核對" : "證據尚未齊全"}</StatusBadge></div>
    {review.subjects.map((subject, index) => <section key={`${subject.kind}-${subject.position_id ?? index}`} className="daily-review-checks" aria-label={subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"}>
      <div className="daily-review-head"><strong>{subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"} · {subject.exchange_trading_date} · {subject.strategy_id ? `${strategyName(subject.strategy_id)} ${subject.strategy_version ?? ""}` : subject.result === "cash" ? "Cash／未選策略" : "選擇未知"}</strong><span>{subject.result === "cash" ? "空手" : subject.result === "realized" ? <>已平倉 <PnlTag value={subject.realized_net_pnl_twd} /></> : subject.result === "not_observed" ? "退出尚未觀察" : "結果待核對"}</span></div>
      {subject.position_id && <p className="panel-note">部位：{subject.position_id}</p>}
      {subject.checks.map(check => <div key={check.code} className="daily-review-check">
        <span className="selection-badges"><StatusBadge tone={check.outcome === "supported" ? "positive" : "warning"}>{check.outcome === "supported" ? "符合" : check.outcome === "questioned" ? "待研究" : check.outcome === "not_observed" ? "尚未觀察" : "待補證據"}</StatusBadge></span>
        <div><strong>{check.question}</strong><p>{check.observation}</p></div>
      </div>)}
    </section>)}
    {review.questions.length === 0 && review.missing_evidence.length === 0 ? <p className="daily-review-clear">今日條件已核對，暫無新疑點；單日結果不決定策略去留。</p> : null}
    {review.questions.length > 0 && <div className="daily-review-questions"><strong>待驗證疑點</strong><ul>{review.questions.map((question, index) => <li key={`${question.lane}-${question.code}-${index}`}>{question.strategy_id ? `${strategyName(question.strategy_id)} · ` : ""}{question.question}{question.repeated && <span className="repeat-note">最近五份覆盤出現 {question.occurrences} 次</span>}</li>)}</ul></div>}
    {review.missing_evidence.length > 0 && <p className="daily-review-missing">缺少必要證據：{review.missing_evidence.map((code, index) => <span key={code}>{index > 0 && "、"}<CodeLabel code={code} /></span>)}</p>}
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
      <span className="step-label">01 / TX 市場狀態</span>
      {regime ? <>
        <div className="selection-badges"><StatusBadge tone="neutral">{regime.direction}</StatusBadge><StatusBadge tone="neutral">{regime.volatility}</StatusBadge><StatusBadge tone={auditPassed ? "positive" : "warning"}>{auditPassed ? "確定性核對通過" : humanize(selection.audit?.status ?? "audit_pending")}</StatusBadge></div>
        <small>{regime.as_of} · 信心 {formatPercent(regime.confidence)}（不是獲利機率）</small>
      </> : <><strong>未提供 Regime</strong><small>可能是資料不足、人工 cash 或 Selector fallback。</small></>}
    </div>
    <div className="selection-step">
      <span className="step-label">02 / 盤前 Selector</span>
      <strong>{selected}</strong>
      <small>Selector {selection.selector_version ?? "版本未知"} · {humanize(selection.source)} · {formatTime(selection.accepted_at)}</small>
      <p>{selection.rationale}</p>
      <details className="candidate-detail"><summary>查看 {selection.candidates.length} 個凍結候選</summary><ul>{selection.candidates.map(candidate =>
        <li key={`${candidate.strategy_id}@${candidate.strategy_version}`}><span>{strategyName(candidate.strategy_id)} · {candidate.strategy_version}</span><StatusBadge tone={candidate.eligible ? "positive" : "warning"}>{candidate.eligible ? "可評估" : "不符合"}</StatusBadge>{candidate.reason && <small><CodeLabel code={candidate.reason} /></small>}</li>)}</ul></details>
    </div>
  </div>;
}

function cashLabel(category?: string): string {
  return ({ normal_cash: "策略條件未達，維持空手", data_insufficient_cash: "資料不足，維持空手", tool_failure_cash: "工具故障，維持空手", fallback_cash: "備援決策，維持空手" } as Record<string, string>)[category ?? ""] ?? "空手原因尚待核對";
}

function PaperSessionSummary({ sessions }: { sessions?: { day: PaperSessionObservation | null; night: PaperSessionObservation | null } }) {
  return <Panel title="日夜盤執行證據" span={6} height={8} pad section="evidence" info="日期使用交易所交易日；夜盤可能從前一個交易日開始。空手不代表成交、持倉及退出流程已通過。">
    <div className="daily-review-subjects">{(["day", "night"] as const).map(key => {
      const observed = sessions?.[key];
      const evidence = observed?.evidence;
      const selection = evidence?.risk ? "風控拒絕進場" : evidence?.selection_action === "cash" ? cashLabel(evidence.cash_category) : evidence?.entry_fill_count ? "已有確認成交" : "尚未觀察進場";
      return <section key={key} className="daily-review-checks" aria-label={key === "day" ? "日盤執行證據" : "夜盤執行證據"}>
        <div className="daily-review-head"><strong>{key === "day" ? "日盤" : "夜盤"} · {evidence?.trading_date ?? "未取得"}</strong><StatusBadge tone={observed?.outcome === "failed" ? "negative" : observed?.full_cycle_completed ? "positive" : "warning"}>{observed ? humanize(observed.outcome) : "讀取未完成"}</StatusBadge></div>
        <p>{observed ? selection : "尚無可核對結果；請重新整理。"}</p>
        {evidence?.risk && <p>風控原因：{humanize(evidence.risk.reason_code)}</p>}
        {observed && <><p className="panel-note">確認進場 {evidence?.entry_fill_count} 筆 · 確認退出 {evidence?.exit_fill_count} 筆 · {observed.full_cycle_completed ? "完整交易週期已觀察" : "完整交易週期尚未驗證"}</p>
          <details className="evidence-detail"><summary>查看核對細節</summary><p>決策原因：<CodeWithLabel code={evidence?.decision_reason} /> · 排程：<CodeWithLabel code={observed.schedule_state} /></p>{evidence?.risk && <p>風控代碼：<CodeWithLabel code={evidence.risk.reason_code} /> · <CodeWithLabel code={evidence.risk.state} /> · {formatTime(evidence.risk.observed_at)}</p>}<p>服務終態：{observed.services_completed ? "已確認" : "未確認"} · 帳本對帳：{observed.account_reconciled ? "已確認" : "未確認"}</p>{observed.unknowns.length > 0 && <p>待核對：{observed.unknowns.map((code, index) => <span key={code}>{index > 0 && "、"}<CodeWithLabel code={code} /></span>)}</p>}</details></>}
      </section>;
    })}</div>
  </Panel>;
}
