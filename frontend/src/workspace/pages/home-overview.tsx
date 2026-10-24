import { CodeLabel, CodeWithLabel, Facts, InfoTip, PnlTag, StatusBadge, StatusLight, TimelineSteps, type Fact } from "../../components";
import { afterFirstUnknown, dayKind } from "../../charts/aggregate";
import {
  codeLabel, dataStatusLabel, dayEvidenceLabel, dayEvidenceNote, formatMoney, formatNumber, formatPercent, formatShortDate, formatTime, formatWeekday, humanize, pnlClass, positionKind, sideName, strategyLabel, strategyName,
} from "../../format";
import { navigate, routeHash } from "../../router";
import type { DailyResearchReview, DecisionSummary, HistoricalPerformanceResponse, PaperSessionObservation, PositionView, SelectionSummary, StatusAlert, StatusResponse } from "../../types";
import type { StatusTone } from "../page-status";
import { alertSeverityLabel, commandOutcomeLabel, corroborationText, ledgerText, pickRuntimeCommand, runtimeSummary, useRuntimeStatus } from "../runtime-status";
import type { AsyncState } from "../types";
import type { HomeData } from "../use-dashboard-data";
import { RiskLimits } from "./trading-details";

export type OverviewTab = "today" | "days" | "risk" | "review" | "general";

// The position line. Only a reconciled zero is 空手; an unverified one says so in words,
// not only by the light's colour.
function positionText(position: PositionView): string {
  const kind = positionKind(position);
  if (kind === "unknown") return "未確認";
  if (kind === "unverified") return "0 口 · 未核對";
  if (kind === "flat") return "0 口 · 空手";
  return Math.abs(position.contracts ?? 0) + " 口 · " + (sideName(position.direction) ?? "方向未確認") + (position.verified ? "" : " · 未核對");
}

function positionNote(position: PositionView): string {
  const at = position.as_of ? formatTime(position.as_of) : null;
  if (positionKind(position) === "unverified") return "不能當成空手" + (at ? " · " + at + " 回報" : "");
  if (!at) return "尚無部位核對時間";
  return at + (position.verified ? " 核對" : " 回報");
}

// A cash category's own label; "not_cash" or an unfamiliar one is not given a meaning.
function cashLabel(category?: string): string {
  return (category && category !== "not_cash" && codeLabel(category)) || "空手原因尚待核對";
}

type RiskRefusal = NonNullable<PaperSessionObservation["evidence"]["risk"]>;

/** The day's Risk refusal, day session first, with the session it was recorded in. */
function riskRefusal(sessions: HomeData["sessions"]): { session: "日盤" | "夜盤"; risk: RiskRefusal } | null {
  if (sessions.day?.evidence.risk) return { session: "日盤", risk: sessions.day.evidence.risk };
  if (sessions.night?.evidence.risk) return { session: "夜盤", risk: sessions.night.evidence.risk };
  return null;
}

export function runTone({ day }: HomeData): StatusTone {
  if (day.today.status === "failed") return "error";
  return day.system_status.status === "normal" ? "ok" : "warn";
}

// FreqUI keeps its control buttons at the top of this column; here the same place
// holds the four answers the 2026-08-28 decision puts first: today's run, the
// position, today's net P&L and the system. Each is one bold line; the line under
// it is the evidence (always visible), and longer explanations sit behind ⓘ.
export function StatusBlock({ data, prefix }: { data: HomeData; prefix: string }) {
  const { day, sessions } = data;
  const today = day.today;
  const position = day.position.position;
  const pnl = day.pnl;
  const failed = today.status === "failed";
  const refusal = riskRefusal(sessions);
  // Without the session reads a refusal cannot be ruled out, so the Runtime's cash
  // message (which a refusal would contradict) gives way to saying what is unread.
  const unread = !refusal && data.sessionReadFailed ? (today.status === "cash" ? "風控與空手原因讀取未完成" : "風控結果讀取未完成") : null;
  const runTitle = today.status === "cash" ? refusal ? "風控拒絕進場" : unread ? "空手原因讀取未完成" : cashLabel(sessions.day?.evidence.cash_category) : humanize(today.status);
  const reasons = day.system_status.reasons;
  return (
    <div className="status-block">
      <section className="status-item" aria-label="當日執行結果" data-section="status">
        <div className="status-line">
          <StatusLight tone={failed ? "error" : today.status === "completed" ? "ok" : "unknown"} />
          <span>{prefix}執行：</span>
          <h4 className="status-value">{runTitle}</h4>
        </div>
        {/* A refusal's reason is the run's cause; the Runtime's cash message would contradict it. */}
        <p className="status-note">
          {refusal && <span className="risk-reason">風控原因（{refusal.session}）：<CodeLabel code={refusal.risk.reason_code} /></span>}
          {refusal && today.status !== "cash" && " · "}
          {unread && <span className="risk-reason">{unread}</span>}
          {unread && today.status !== "cash" && " · "}
          {((!refusal && !unread) || today.status !== "cash") && today.execution.message}
          {" "}<a className="text-link" href={routeHash({ name: "logs", date: day.trading_date })}>執行原因 →</a>
        </p>
      </section>
      <div className="status-item" data-section="position" data-metric="position">
        <div className="status-line">
          <StatusLight tone={position.contracts === null ? "unknown" : position.verified ? "ok" : "warn"} />
          <span>部位：</span>
          <strong className="status-value">{positionText(position)}</strong>
          {position.contracts ? " " + (position.contract ?? position.product ?? "") : null}
        </div>
        <p className="status-note">{positionNote(position)}</p>
      </div>
      <div className="status-item" data-section="pnl" data-metric="today-net">
        <div className="status-line">
          <StatusLight tone={pnl.evidence_status === "observed" ? "ok" : pnl.evidence_status === "partial" ? "warn" : "unknown"} />
          <span>{prefix}淨損益：</span>
          <PnlTag value={pnl.today_net_pnl_twd} />
          <InfoTip label={"說明：" + prefix + "淨損益"} text="淨損益 = 已實現 − 費用 + 目前未實現。缺任何一項就不估算，顯示 —；— 不是 0。紅色是獲利、綠色是虧損，數字一律帶正負號。" />
        </div>
        <p className="status-note">已實現 <strong className={pnlClass(pnl.today_realized_pnl_twd)} data-metric="today-realized">{formatMoney(pnl.today_realized_pnl_twd)}</strong>
          {" · "}費用 <strong>{formatMoney(pnl.today_fees_twd, false)}</strong>
          {" · "}未實現 <strong className={pnlClass(pnl.current_unrealized_pnl_twd)}>{formatMoney(pnl.current_unrealized_pnl_twd)}</strong></p>
        <p className="status-note pnl-evidence">{pnl.evidence_message}{pnl.as_of ? ` · 截至 ${formatTime(pnl.as_of)}` : " · 尚無可核對時間"}</p>
      </div>
      <div className="status-item" data-section="system" data-metric="system">
        <div className="status-line">
          <StatusLight tone={day.system_status.status === "normal" ? "ok" : "warn"} />
          <span>系統：</span>
          <strong className="status-value">{humanize(day.system_status.status)}</strong>
          <InfoTip label="說明：系統" text="系統狀態來自當日 Runtime 證據。Dashboard 唯讀，沒有 Host timer 與 Gate 的證據來源，所以寫 UNKNOWN。Runtime 最近一次指令紀錄見「一般」分頁。" />
        </div>
        <p className="status-note">
          {reasons.length ? reasons.map((reason, index) => <span key={reason}>{index > 0 && "、"}<CodeLabel code={reason} /></span>) : "系統沒有回報原因"}
          {" · "}Host 排程與 Gate UNKNOWN
        </p>
      </div>
    </div>
  );
}

function decisionText(decision: DecisionSummary): string {
  const direction = sideName(decision.side) ?? "";
  if (decision.action === "enter") return "進場" + direction;
  if (decision.action === "hold") return "維持" + direction;
  return humanize(decision.action);
}

// 今日: the decision (Regime → Selector → execution), the stage timeline and four
// performance rows. AI advice and the frozen candidates are one 展開 away.
export function TodayTab({ data }: { data: HomeData }) {
  const { day, performance } = data;
  const today = day.today;
  const decision = today.decision;
  const selection = today.selection;
  const failed = today.status === "failed";
  return (
    <>
      <section className="overview-section" data-section="decision">
        <h4 className="overview-heading">決策</h4>
        <Facts className="overview-facts" rows={[
          { name: "最終執行", value: decision ? decisionText(decision) : "—",
            note: decision ? `${decision.strategy_id ? strategyLabel(decision.strategy_id, decision.strategy_version) : "策略身分未確認"} · ${formatTime(decision.at)}`
              : failed ? "沒有有效決策紀錄；執行失敗與策略主動選擇空手是不同結果。" : "沒有有效決策紀錄；資料尚未齊備，不能判斷策略選擇。" },
          { name: "盤前 Selector", value: selection ? selectedText(selection) : "—",
            note: selection ? `Selector ${selection.selector_version ?? "版本未知"} · ${humanize(selection.source)} · ${formatTime(selection.accepted_at)}` : "沒有 Selector 紀錄；不能從最終 cash 反推是否曾選過策略。" },
          { name: "TX 市場狀態", value: selection?.regime ? `${selection.regime.direction} · ${selection.regime.volatility}` : "—",
            note: selection?.regime ? <>信心 {formatPercent(selection.regime.confidence)}（不是獲利機率）· {regimeAudit(selection)}</> : "未提供 Regime：可能是資料不足、人工 cash 或 Selector fallback。" },
        ]} />
        <details className="expand-detail">
          <summary>展開：AI 建議與 {selection?.candidates.length ?? 0} 個候選</summary>
          <p><strong>決策理由</strong>　{decision?.rationale || "未保存決策理由"}</p>
          {selection && <p><strong>Selector 理由</strong>　{selection.rationale}</p>}
          {selection && <ul className="candidate-list" aria-label="凍結候選">{selection.candidates.map(candidate =>
            <li key={`${candidate.strategy_id}@${candidate.strategy_version}`}><span>{strategyLabel(candidate.strategy_id, candidate.strategy_version)}</span>
              <StatusBadge tone={candidate.eligible ? "positive" : "warning"}>{candidate.eligible ? "可評估" : "不符合"}</StatusBadge>
              {candidate.reason && <small><CodeLabel code={candidate.reason} /></small>}</li>)}</ul>}
          <p><strong>AI 盤中建議</strong>　{today.advice
            ? <>{humanize(today.advice.action)} · {formatTime(today.advice.at)} · {today.advice.rationale || "本次沒有有效建議"}（{today.advice.position_effect === "none" ? "只記錄建議，部位依固定規則執行" : "參照當時執行政策"}）</>
            : "尚無已記錄的盤中建議。成對收益資料未齊，暫不判斷 AI 增量價值。"}</p>
          <a className="text-link" href={routeHash({ name: "strategies" })}>策略規則與研究狀態 →</a>
        </details>
      </section>
      <section className="overview-section" data-section="timeline">
        <h4 className="overview-heading">交易階段</h4>
        <TimelineSteps expected={day.timeline.expected_stages} events={day.session.timeline} />
        <p className="tab-note">事件紀錄截至 {formatTime(day.evidence_as_of)}</p>
      </section>
      <section className="overview-section" data-section="performance">
        <h4 className="overview-heading">績效 <a className="text-link" href={routeHash({ name: "performance" })}>查看 →</a></h4>
        <PerformanceRows performance={performance} />
      </section>
    </>
  );
}

function selectedText(selection: SelectionSummary): string {
  return selection.candidate_strategy_id
    ? `${strategyName(selection.candidate_strategy_id)} · ${selection.candidate_strategy_version ?? "版本未知"}`
    : "Cash／沒有選定策略";
}

function regimeAudit(selection: SelectionSummary): string {
  const audit = selection.audit;
  return audit?.status === "observed" && audit.direction_match === true && audit.volatility_match === true ? "確定性核對通過" : humanize(audit?.status ?? "audit_pending");
}

// The whole Paper period in four rows. Ratios over zero complete trades would be invented, so they stay —.
function PerformanceRows({ performance }: { performance: HistoricalPerformanceResponse | null }) {
  if (!performance) return <p className="tab-note">績效資料讀取失敗，請重新整理；不顯示成 0。</p>;
  const metrics = performance.metrics;
  const observations = performance.observations;
  const traded = (metrics.verified_trades ?? 0) > 0;
  return (
    <Facts className="overview-facts" rows={[
      { name: "累計淨損益", metric: "period-net", value: <PnlTag value={metrics.net_realized_pnl_twd} />, note: `${performance.requested_from || "—"} 至 ${performance.requested_to || "—"} · 已實現 − 費用` },
      { name: "完整交易", value: metrics.verified_trades === null ? "—" : `${formatNumber(metrics.verified_trades)} 筆`, note: `勝率 ${traded ? formatPercent(metrics.win_rate) : "—"} · 部分紀錄 ${formatNumber(metrics.partial_records)} 筆另列` },
      { name: "最大已實現回撤", value: formatMoney(metrics.max_realized_drawdown_twd, false), note: "只計已實現損益，不是帳戶權益回撤" },
      { name: "觀察日", metric: "observations", value: `${observations.completed_days} 已完成日盤 · ${observations.cash_days} 完整空手日 · ${observations.failed_days} 執行失敗日`, note: `有紀錄日 ${observations.observed_days}` },
    ]} />
  );
}

// 交易日: FreqUI's pair list becomes the recorded days, newest first, each with its net
// P&L tag; the selected day is the teal row and a click switches the whole page.
// A day that is not plainly proven carries its class (Owner day rules): unknown, in
// progress, before the ledger, or a proven day after the first unknown one.
export function DaysTab({ date, today, performance }: { date: string; today: string; performance: HistoricalPerformanceResponse | null | undefined }) {
  const days = performance ? performance.daily.filter(point => point.data_status !== "empty").reverse() : [];
  const firstUnknown = performance?.metrics.first_unknown_trading_date ?? null;
  const href = (value: string) => routeHash(value === today ? { name: "home" } : { name: "day", date: value });
  return (
    <>
      <div className="panel-pad">
        <label className="date-control" htmlFor="trading-date">
          <span>交易日</span>
          <input id="trading-date" type="date" value={date} max={today}
            onChange={(event) => { if (event.target.value) navigate(event.target.value === today ? { name: "home" } : { name: "day", date: event.target.value }, { replace: true }); }} />
        </label>
        <p className="tab-note">{performance === undefined ? "讀取有紀錄日…"
          : performance === null ? "有紀錄日清單讀取失敗；可直接用日期選擇器查詢。"
          : `有紀錄日 ${days.length} · ${dataStatusLabel(performance.data_status)} · 點一列切換整頁`}</p>
      </div>
      {days.length > 0 && <ul className="day-list" aria-label="有紀錄的交易日">
        {days.map(point => (
          <li key={point.trading_date}>
            <a className={"day-row" + (point.trading_date === date ? " is-selected" : "")} href={href(point.trading_date)} aria-current={point.trading_date === date ? "true" : undefined}>
              <span className="day-date">{formatShortDate(point.trading_date)} {formatWeekday(point.trading_date)}</span>
              {(dayKind(point) !== "known" || afterFirstUnknown(point, firstUnknown)) && <span className="day-flag" title={dayEvidenceNote(point, firstUnknown) ?? undefined}>{dayEvidenceLabel(point, firstUnknown)}</span>}
              <PnlTag value={point.net_realized_pnl_twd} />
            </a>
          </li>
        ))}
      </ul>}
    </>
  );
}

export function RiskTab({ data }: { data: HomeData }) {
  return <div className="panel-pad" data-section="risk"><RiskLimits risk={data.day.session.risk} /></div>;
}

// 覆盤: Paper day/night evidence and the latest daily review.
export function ReviewTab({ data }: { data: HomeData }) {
  const review = data.day.review ?? data.day.latest_review;
  return (
    <div className="panel-pad">
      {data.day.mode === "paper" && <PaperSessionEvidence sessions={data.sessions} />}
      <section className="overview-section daily-review" data-section="review">
        <h4 className="overview-heading">每日覆盤</h4>
        {review ? <DailyReviewSummary review={review} /> : <p className="tab-note"><strong>尚無 Portfolio 每日覆盤</strong>　日盤、夜盤及跨日持倉證據接入後，在次日盤前產生。</p>}
      </section>
    </div>
  );
}

function PaperSessionEvidence({ sessions }: { sessions: HomeData["sessions"] }) {
  return (
    <section className="overview-section" data-section="evidence">
      <h4 className="overview-heading">日夜盤執行證據 <InfoTip label="說明：日夜盤執行證據" text="日期使用交易所交易日；夜盤可能從前一個交易日開始。空手不代表成交、持倉及退出流程已通過。" /></h4>
      <div className="daily-review-subjects">{(["day", "night"] as const).map(key => <SessionEvidence key={key} name={key} observed={sessions[key]} />)}</div>
    </section>
  );
}

function SessionEvidence({ name, observed }: { name: "day" | "night"; observed: PaperSessionObservation | null }) {
  const evidence = observed?.evidence;
  const selection = evidence?.risk ? "風控拒絕進場" : evidence?.selection_action === "cash" ? cashLabel(evidence.cash_category) : evidence?.entry_fill_count ? "已有確認成交" : "尚未觀察進場";
  return (
    <section className="daily-review-checks" aria-label={name === "day" ? "日盤執行證據" : "夜盤執行證據"}>
      <div className="daily-review-head"><strong>{name === "day" ? "日盤" : "夜盤"} · {evidence?.trading_date ?? "未取得"}</strong>
        <StatusBadge tone={observed?.outcome === "failed" ? "negative" : observed?.full_cycle_completed ? "positive" : "warning"}>{observed ? humanize(observed.outcome) : "讀取未完成"}</StatusBadge></div>
      <p>{observed ? selection : "尚無可核對結果；請重新整理。"}</p>
      {evidence?.risk && <p>風控原因：{humanize(evidence.risk.reason_code)}</p>}
      {observed && <>
        <p className="tab-note">確認進場 {evidence?.entry_fill_count} 筆 · 確認退出 {evidence?.exit_fill_count} 筆 · {observed.full_cycle_completed ? "完整交易週期已觀察" : "完整交易週期尚未驗證"}</p>
        <details className="evidence-detail"><summary>查看核對細節</summary>
          <p>決策原因：<CodeWithLabel code={evidence?.decision_reason} /> · 排程：<CodeWithLabel code={observed.schedule_state} /></p>
          {evidence?.risk && <p>風控代碼：<CodeWithLabel code={evidence.risk.reason_code} /> · <CodeWithLabel code={evidence.risk.state} /> · {formatTime(evidence.risk.observed_at)}</p>}
          <p>服務終態：{observed.services_completed ? "已確認" : "未確認"} · 帳本對帳：{observed.account_reconciled ? "已確認" : "未確認"}</p>
          {observed.unknowns.length > 0 && <p>待核對：{observed.unknowns.map((code, index) => <span key={code}>{index > 0 && "、"}<CodeWithLabel code={code} /></span>)}</p>}
        </details>
      </>}
    </section>
  );
}

function DailyReviewSummary({ review }: { review: DailyResearchReview }) {
  return <div className="daily-review-body">
    <div className="daily-review-head"><strong>{review.trading_date} · Portfolio 覆盤</strong><StatusBadge tone={review.status === "complete" ? "positive" : "warning"}>{review.status === "complete" ? "證據已核對" : "證據尚未齊全"}</StatusBadge></div>
    {review.subjects.map((subject, index) => <section key={`${subject.kind}-${subject.position_id ?? index}`} className="daily-review-checks" aria-label={subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"}>
      <div className="daily-review-head"><strong>{subject.kind === "multiday_position" ? "跨日持倉" : subject.session === "day" ? "日盤" : "夜盤"} · {subject.exchange_trading_date} · {subject.strategy_id ? strategyLabel(subject.strategy_id, subject.strategy_version) : subject.result === "cash" ? "Cash／未選策略" : "選擇未知"}</strong><span>{subject.result === "cash" ? "空手" : subject.result === "realized" ? <>已平倉 <PnlTag value={subject.realized_net_pnl_twd} /></> : subject.result === "not_observed" ? "退出尚未觀察" : "結果待核對"}</span></div>
      {subject.position_id && <p className="tab-note">部位：{subject.position_id}</p>}
      {subject.checks.map(check => <div key={check.code} className="daily-review-check">
        <span className="selection-badges"><StatusBadge tone={check.outcome === "supported" ? "positive" : "warning"}>{check.outcome === "supported" ? "符合" : check.outcome === "questioned" ? "待研究" : check.outcome === "not_observed" ? "尚未觀察" : "待補證據"}</StatusBadge></span>
        <div><strong>{check.question}</strong><p>{check.observation}</p></div>
      </div>)}
    </section>)}
    {review.questions.length === 0 && review.missing_evidence.length === 0 ? <p className="daily-review-clear">今日條件已核對，暫無新疑點；單日結果不決定策略去留。</p> : null}
    {review.questions.length > 0 && <div className="daily-review-questions"><strong>待驗證疑點</strong><ul>{review.questions.map((question, index) => <li key={`${question.lane}-${question.code}-${index}`}>{question.strategy_id ? `${strategyName(question.strategy_id)} · ` : ""}{question.question}{question.repeated && <span className="repeat-note">最近五份覆盤出現 {question.occurrences} 次</span>}</li>)}</ul></div>}
    {review.missing_evidence.length > 0 && <p className="daily-review-missing">缺少必要證據：{review.missing_evidence.map((code, index) => <span key={code}>{index > 0 && "、"}<CodeLabel code={code} /></span>)}</p>}
    <p className="tab-note">第 {review.revision} 版 · {formatTime(review.reviewed_at)} · 覆盤只提供研究線索，不改變交易權限。</p>
  </div>;
}

// 一般: what this page is reading — strategy version, contract, Paper period and sources —
// then the Runtime facts of the shell's /api/status read.
export function GeneralTab({ data }: { data: HomeData }) {
  const { day, performance } = data;
  const runtime = useRuntimeStatus();
  const now = Date.now();
  const session = day.session;
  const strategy = session.strategy ?? (day.today.decision?.strategy_id ? { id: day.today.decision.strategy_id, version: day.today.decision.strategy_version ?? "" } : null);
  const position = session.position;
  return (
    <div className="panel-pad">
      <Facts className="overview-facts" rows={[
        { name: "模式", value: day.mode === "paper" ? "Paper · 模擬" : "Live · 唯讀", note: "Dashboard 只讀取，不能下單或改變設定" },
        { name: "策略版本", value: strategy ? `${strategyName(strategy.id)} · ${strategy.version || "版本未知"}` : "—", note: !strategy ? "這個交易日沒有策略身分紀錄" : strategyName(strategy.id) === strategy.id ? undefined : strategy.id },
        { name: "合約", value: position.contract ? `${position.product ?? "—"} · ${position.contract}` : position.product ?? "—", note: position.contract ? undefined : "合約未確認" },
        { name: "Paper 期間", value: performance ? `${performance.available_from ?? "—"} 至 ${performance.available_to ?? "—"}` : "—",
          note: performance ? `有紀錄日 ${performance.observations.observed_days}` : "績效資料讀取失敗" },
        { name: "資料狀態", value: dataStatusLabel(day.data_status), note: day.data_message },
        { name: "資料來源", value: `損益：${humanize(day.pnl.source)}`, note: `部位：${humanize(position.source)} · 決策：${humanize(day.today.decision?.source)}` },
        { name: "事件紀錄截至", value: formatTime(day.evidence_as_of), note: `頁面讀取時間在導覽列；兩者分開判讀` },
        ...runtimeRows(runtime, now),
      ]} />
      <p className="tab-note">告警是否已處理：UNKNOWN（Dashboard 看不到處理紀錄）</p>
    </div>
  );
}

// The newest alert of the shell's status read (the list is not promised in order).
function newestAlert(latest: StatusAlert[]): StatusAlert | null {
  const at = (alert: StatusAlert) => (alert.created_at ? Date.parse(alert.created_at) : Number.NEGATIVE_INFINITY);
  return latest.reduce<StatusAlert | null>((best, alert) => (best === null || at(alert) > at(best) ? alert : best), null);
}

// The four Runtime rows of 一般, from the shell's /api/status read; a failed read is — in each.
function runtimeRows(state: AsyncState<StatusResponse>, now: number): Fact[] {
  const status = state.data;
  const summary = runtimeSummary(state, now);
  if (!status) {
    const note = state.error ? "伺服器狀態讀取失敗" : "伺服器狀態讀取中";
    return ["Runtime 最近指令", "Paper Release", "帳本", "告警"].map(name => ({ name, value: "—", note }));
  }
  const pick = pickRuntimeCommand(status, now);
  const release = status.identity.paper_release;
  const ledger = ledgerText(status.ledger, now);
  const alert = newestAlert(status.alerts.latest);
  const commandNote = [...(pick ? [commandOutcomeLabel(pick.item.last_outcome)] : []), ...(summary.hostUnknown ? ["主機是否在線 UNKNOWN"] : [])].join(" · ");
  return [
    { name: "Runtime 最近指令", value: summary.line, note: commandNote || undefined },
    { name: "Paper Release", value: release.release_id ?? "—",
      note: release.status === "unavailable" ? <CodeLabel code={release.reason} /> : (release.release_state ?? "狀態未知") + " · " + corroborationText(release.corroborated) },
    { name: "帳本", value: ledger.value, note: ledger.note },
    status.alerts.status === "unavailable" ? { name: "告警", value: "告警無法讀取" }
      : { name: "告警", value: status.alerts.recorded_total === null ? "— 筆" : status.alerts.recorded_total + " 筆",
        note: alert ? <>{alertSeverityLabel(alert.severity)} · <CodeLabel code={alert.code} /></> : "沒有告警紀錄" },
  ];
}

