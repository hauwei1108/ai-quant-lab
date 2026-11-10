import { afterFirstUnknown, dayKind } from "./charts/aggregate";
import type { APIDataStatus, PerformancePoint, PositionView } from "./types";

const numberFormatter = new Intl.NumberFormat("zh-TW", {
  maximumFractionDigits: 2,
});
const integerFormatter = new Intl.NumberFormat("zh-TW", {
  maximumFractionDigits: 0,
});

// Trading dates are exchange (Asia/Taipei) calendar dates and never follow the
// display time zone; only instants (formatTime, formatClock) do.
export const exchangeTimeZone = "Asia/Taipei";
const dateFormatter = new Intl.DateTimeFormat("zh-TW", {
  timeZone: exchangeTimeZone,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});

let displayTimeZone = exchangeTimeZone;
const instantFormatters = new Map<string, Intl.DateTimeFormat>();

function instantFormatter(kind: "minute" | "second" | "clock"): Intl.DateTimeFormat {
  const key = kind + "|" + displayTimeZone;
  let formatter = instantFormatters.get(key);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat("zh-TW", {
      timeZone: displayTimeZone,
      ...(kind === "minute" ? { year: "numeric", month: "2-digit", day: "2-digit" } : {}),
      hour: "2-digit",
      minute: "2-digit",
      ...(kind === "second" ? { second: "2-digit" } : {}),
      hour12: false,
    });
    instantFormatters.set(key, formatter);
  }
  return formatter;
}

// Called by the settings module; callers of formatTime keep one argument.
export function setDisplayTimeZone(timeZone: string): void {
  try {
    new Intl.DateTimeFormat("zh-TW", { timeZone });
    displayTimeZone = timeZone;
  } catch {
    displayTimeZone = exchangeTimeZone;
  }
}

export const labels: Record<string, string> = {
  cash: "策略空手",
  enter: "進場",
  hold: "維持",
  flatten: "平倉",
  unknown: "未確認",
  unavailable: "尚無資料",
  partial: "部分資料",
  complete: "資料完整",
  long: "偏多",
  short: "偏空",
  holding: "持倉",
  waiting_for_entry: "等待進場",
  entry_submitted: "進場委託已送出",
  stop_triggered: "停損已觸發",
  exit_submitted: "出場委託已送出",
  flat: "已平倉",
  failed_closed: "執行受阻",
  incomplete: "尚未完成",
  experimental_paper: "Paper 觀察中",
  provisional_paper: "暫定 Paper 候選",
  backtested: "已回測",
  idea: "研究想法",
  validated: "已驗證",
  rejected: "已淘汰",
  risk_rejected: "風控拒絕進場",
  // paper.strategy_judgment reasons (Runtime premarket rows, then Host entry rows).
  signal_not_triggered: "訊號未觸發",
  decision_leg: "有訊號，盤前已選入",
  leg_not_accepted: "有訊號，但盤前未選入",
  candidate_ineligible: "不符候選條件",
  not_selected: "盤前未選入",
  not_evaluated: "盤前判斷未完成",
  reason_unrecorded: "原因未能記錄",
  entry_filled: "已進場成交",
  entry_opened: "已進場",
  entry_held: "持有中",
  entry_terminal_unknown: "進場結果不明",
  entry_result_invalid: "進場結果無法判讀",
  not_last_trading_date_of_month: "不是月底最後交易日",
  portfolio_runtime_failed: "程式執行失敗",
  accept_selection_failed: "盤前判斷失敗",
  premarket: "盤前判斷",
  entry: "進場",
  runtime_intent: "策略訊號",
  host_work: "主機排程",
  safe_risk_rejected: "風控拒絕進場，已確認安全收尾",
  daily_new_risk_blocked: "已達當日新增風險限制",
  daily_forced_pause: "已達當日強制暫停門檻",
  portfolio_aggregate_planned_loss_over_limit: "組合預計損失超過上限",
  portfolio_account_contract_limit_exceeded: "組合總口數超過上限",
  portfolio_lane_already_occupied: "該持倉類型已有部位",
  portfolio_broker_position_mismatch: "券商部位與帳本不一致",
  snapshot_unverified: "券商快照未確認",
  margin_exceeded: "可用保證金不足",
  human_restart_required: "需人工確認後才能重啟",
  new_risk_blocked: "暫停新增風險",
  day: "日盤",
  night: "夜盤",
  multiday: "跨日",
  no_active_position: "目前沒有部位",
  await_entry_checks: "等待進場條件確認",
  await_order_confirmation: "等待券商確認委託",
  await_flat_reconciliation: "等待平倉與對帳",
  await_eod_reconciliation: "等待收盤安全對帳",
  session_complete: "今日交易已安全完成",
  risk_reduction_only: "只允許降低風險",
  await_next_scheduled_check: "等待下一次排程檢查",
  stop_or_eod_flat: "停損觸發或收盤平倉",
  completed: "已完成",
  normal: "正常",
  warning: "注意",
  started: "進行中",
  succeeded: "成功",
  failed: "失敗",
  skipped: "略過",
  observed: "已觀察",
  buy: "買進",
  sell: "賣出",
  intent_recorded: "準備送出",
  filled: "已成交",
  decision: "決策",
  preparation: "資料準備",
  runtime: "交易程序",
  gap_check: "缺口檢查",
  risk: "風險檢查",
  order: "委託",
  fill: "成交",
  exit: "出場",
  eod: "收盤安全",
  reconcile: "對帳",
  runtime_evidence: "Runtime 證據",
  operation_log: "操作紀錄",
  observation: "觀察紀錄",
  ai: "AI 選擇",
  manual: "人工指定",
  fallback: "安全退路",
  audit_pending: "核對尚未完成",
  regime_not_applicable: "市場狀態不適用",
  broker_profit_loss_report: "券商損益報告",
  portfolio_ledger: "模型帳本",
  completed_cash: "完整空手日",

  // Outcomes and schedules of the Paper session observation.
  safe_cash: "空手，已確認安全收尾",
  running: "執行中",
  pending: "等待中",
  enabled_active: "排程啟用中",
  paused: "排程已暫停",
  // Cash categories and decision reasons.
  normal_cash: "策略條件未達，維持空手",
  data_insufficient_cash: "資料不足，維持空手",
  tool_failure_cash: "工具故障，維持空手",
  fallback_cash: "備援決策，維持空手",
  reference_warmup_cash: "參考資料暖機中，維持空手",
  not_cash: "不是空手",
  selector_cash: "Selector 選擇空手",
  accepted_enter: "已接受進場",
  regime_gate_rejected: "市場狀態條件不符",
  regime_cash: "市場狀態不在策略適用範圍，維持空手",
  shock_below_threshold_cash: "價格衝擊未達門檻，維持空手",
  true_range_filter_cash: "波動範圍條件未通過，維持空手",
  zero_return_cash: "當日報酬為 0，維持空手",
  signal_contract_ineligible_cash: "合約不符訊號條件，維持空手",
  signal_ohlc_incomplete_cash: "當日 K 線不完整，維持空手",
  positive_shock_intraday_short_next_session: "日盤大漲，夜盤做空",
  negative_shock_intraday_long_next_session: "日盤大跌，夜盤做多",
  // Why a session's decision could not be read.
  accepted_day_decision: "還沒有日盤決策",
  day_decision_binding: "日盤決策屬於另一個 Release",
  active_program_binding: "讀不到目前的 Paper 策略組合",
  ledger_release_mismatch: "帳本紀錄屬於另一個 Release",
  legacy_reason_unavailable: "舊紀錄沒有保存原因",
  unknown_reason: "原因不明",
  night_input_failed: "夜盤輸入讀取失敗",
  not_observed: "尚未觀察",
  // System status reasons (reader.go warnings).
  pnl_observation_unavailable: "尚無完整損益證據",
  position_observation_unavailable: "尚無部位核對資料",
  runtime_event_chain_invalid: "Runtime 事件鏈校驗失敗",
  open_alerts: "有尚未結案的告警",
  multiple_active_positions: "同時出現多個持倉",
  runtime_failed_closed: "Runtime 已安全停止",
  no_runtime_evidence: "沒有 Runtime 證據",
  operation_log_not_configured: "未設定操作日誌",
  operation_log_unavailable: "操作日誌無法讀取",
  runtime_event_timestamp_invalid: "Runtime 事件時間格式錯誤",
  cycle_timestamp_invalid: "交易週期時間格式錯誤",
  operation_log_timestamp_invalid: "操作日誌時間格式錯誤",
  operation_log_details_invalid: "操作日誌內容格式錯誤",
  operation_log_mode_mismatch: "操作日誌的模式不符",
  operation_log_trading_date_invalid: "操作日誌交易日格式錯誤",
  tmf_audit_invalid: "TMF 稽核紀錄無效",
  market_evidence_stale: "市場資料過舊",
  // Evidence that a Paper session observation could not confirm.
  fresh_host_snapshot: "主機最新快照",
  paper_position: "Paper 部位",
  systemd_timers: "主機排程",
  systemd_timers_partial: "部分主機排程",
  current_day_service_completion: "當日服務完成狀態",
  service_completion: "服務完成狀態",
  service_observation: "服務觀察",
  required_services: "必要服務",
  sqlite_integrity: "資料庫完整性",
  position_disagrees_with_day_result: "部位與當日結果不一致",
  portfolio_observation_stale: "Portfolio 觀察過舊",
  host_binding: "主機版本綁定",
  live_isolation: "Live 隔離",
  recovery_gate: "恢復閘門",
  verified_account: "已驗證的帳戶快照",
  account_orders: "帳戶委託",
  account_ledger_mismatch: "帳戶與帳本不一致",
  pending_order: "未完成委託",
  risk_evidence_invalid: "風控證據無效",
  entry_execution_outcome: "進場執行結果",
  // Why a trading day's net is unknown (performance_days.go).
  day_not_closed: "交易日未結算",
  non_portfolio_trading_evidence: "當日有模型帳本以外的交易",
  exit_attribution_conflict: "出場歸屬衝突",
  ledger_untrusted: "帳本未通過驗證",
  portfolio_ledger_unavailable: "沒有可用的模型帳本",
  mode_has_no_portfolio_ledger: "此模式沒有模型帳本",
  calendar_unavailable: "交易日曆無法使用",
  // Exit reasons.
  protective_stop: "保護性停損",
  signal_exit: "訊號出場",
  strategy_exit: "策略出場",
  eod_flat: "收盤平倉",
  end_of_day_flat: "收盤平倉",
};

export function strategyName(id: string): string {
  if (id === "tmf-foreign-options-agreement-only") return "外資期貨與選擇權同向策略";
  if (id === "tmf-sector-relative-sideway-reversal-provisional") return "產業相對強弱盤整反轉策略";
  return id;
}

/** A strategy as "name · version" everywhere it is listed; — when the record has no strategy. */
export function strategyLabel(id: string | null | undefined, version?: string | null): string {
  if (!id) return "—";
  return strategyName(id) + (version ? " · " + version : "");
}

/** +1 for a long (buy) side, −1 for a short (sell) side, null when the side is unknown. */
export function sideSign(side: string | null | undefined): 1 | -1 | null {
  const value = (side ?? "").toLowerCase();
  if (value === "buy" || value === "long") return 1;
  if (value === "sell" || value === "short") return -1;
  return null;
}

/** 多單 or 空單 for a side; null when the side is unknown (never guessed as long). */
export function sideName(side: string | null | undefined): "多單" | "空單" | null {
  const sign = sideSign(side);
  return sign === 1 ? "多單" : sign === -1 ? "空單" : null;
}

/** Gross index points (before fees) from entry to exit for a direction (+1 long, −1 short); null when any input is unknown. */
export function grossPoints(direction: 1 | -1 | null, entry: number | null | undefined, exit: number | null | undefined): number | null {
  if (direction === null || entry === null || entry === undefined || exit === null || exit === undefined) return null;
  return (exit - entry) * direction;
}

/**
 * What a reconciled position says. A zero that is not verified (the account is not
 * reconciled, or an order is pending) is not flat: it is "unverified", shown as such.
 */
export type PositionKind = "unknown" | "unverified" | "flat" | "open";
export function positionKind(position: Pick<PositionView, "contracts" | "verified">): PositionKind {
  if (position.contracts === null) return "unknown";
  if (position.contracts === 0) return position.verified ? "flat" : "unverified";
  return "open";
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "未確認";
  return labels[value.toLowerCase()] ?? value;
}

// The Chinese label of a machine code, or null when the code is not known yet
// (the caller then shows the code itself rather than inventing a meaning).
export function codeLabel(code: string): string | null {
  return labels[code.toLowerCase()] ?? null;
}

export function formatNumber(value: number | null | undefined): string {
  return value === null || value === undefined || Number.isNaN(value)
    ? "—"
    : numberFormatter.format(value);
}

// Axis ticks are whole TWD or index points; a fractional tick reads as false precision.
export function formatAxisNumber(value: number): string {
  return Number.isFinite(value) ? integerFormatter.format(value) : "";
}

export function formatMoney(
  value: number | null | undefined,
  signed = true,
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  const prefix = signed && value > 0 ? "+" : "";
  return `${prefix}${numberFormatter.format(value)} TWD`;
}

export function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined || Number.isNaN(value)
    ? "—"
    : `${numberFormatter.format(value * 100)}%`;
}

// A value that is already a percent (the equity *_pct: 0.399 means 0.399%), so it is
// not multiplied like formatPercent's fractions.
export function formatPercentValue(value: number | null | undefined, signed = false): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return (signed && value > 0 ? "+" : "") + numberFormatter.format(value) + "%";
}

// An image digest shortened to its first 12 hex characters; anything else is not shown as one.
export function formatDigest(value: string | null | undefined): string {
  const match = /^sha256:([0-9a-f]{64})$/.exec(value ?? "");
  return match ? "sha256:" + match[1].slice(0, 12) + "…" : "—";
}

const secondsFormatter = new Intl.NumberFormat("zh-TW", { maximumFractionDigits: 1 });
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return "—";
  return ms < 1000 ? integerFormatter.format(ms) + " 毫秒" : secondsFormatter.format(ms / 1000) + " 秒";
}

// Runtime command stages, each checked against its command in cmd/quant-cloud-runtime
// (main.go, portfolio_active.go, night_diagnostic.go). A stage without one (a Host work
// kind such as tick or finalize) has no label, so the caller shows its code.
const stageLabels: Record<string, string> = {
  "paper-portfolio.open": "開倉流程",
  "paper-portfolio.open-daily": "每日選擇開倉流程",
  "paper-portfolio.poll-risk": "盤中風控輪詢",
  "paper-portfolio.close-day": "日內部位平倉",
  "paper-portfolio.close-session": "時段收盤處理",
  "paper-portfolio.close-all": "全部平倉",
  "paper-portfolio.reconcile": "對帳",
  "paper-portfolio.recover": "復原",
  "paper-portfolio.night-session-evidence": "夜盤證據",
};
export function stageLabel(stage: string | null | undefined): string | null {
  return stage ? stageLabels[stage] ?? null : null;
}

export function laneLabel(lane: string | null | undefined): string {
  if (!lane) return "—";
  return lane === "day" ? "日內" : lane === "multi_day" ? "跨日" : lane;
}

/**
 * A performance day's class in words (Owner day rules); a known day after the first
 * unknown one is 部分 (dayEvidenceNote says why). Short, so a narrow table cell keeps it.
 */
export function dayEvidenceLabel(point: PerformancePoint, firstUnknown: string | null): string {
  const kind = dayKind(point);
  const after = afterFirstUnknown(point, firstUnknown) ? "（部分）" : "";
  switch (point.day_evidence) {
    case "closed":
    case "idle_flat":
    case "proven_without_marker":
      // A proven day without its net is not shown as proven (aggregate.ts dayKind).
      if (kind !== "known") return "未知（沒有淨損益）";
      return (point.day_evidence === "closed" ? "已結算" : point.day_evidence === "idle_flat" ? "帳本證明空手" : "無標記已證明") + after;
    case "in_progress":
      return "進行中";
    case "pre_ledger":
      return "帳本前";
    case "future":
      return "尚未到來";
    default:
      return "未知（" + (point.unknown_reason ? codeLabel(point.unknown_reason) ?? point.unknown_reason : "原因不明") + "）";
  }
}

/** Why a known day is 部分, for the label's tooltip; null for any other day. */
export function dayEvidenceNote(point: PerformancePoint, firstUnknown: string | null): string | null {
  if (!afterFirstUnknown(point, firstUnknown)) return null;
  return "第一個未知日" + (firstUnknown ? "（" + firstUnknown + "）" : "") + "之後：只有當日淨損益，不計入累計";
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(
    value.includes("T") ? value : `${value}T00:00:00+08:00`,
  );
  return Number.isNaN(parsed.getTime()) ? value : dateFormatter.format(parsed);
}

// ICU versions disagree on the separator between date and time (a space in ICU 77,
// a thin space U+2009 in ICU 78), so the minute format is assembled from its parts.
function formatMinute(instant: Date): string {
  const part: Partial<Record<Intl.DateTimeFormatPartTypes, string>> = {};
  for (const { type, value } of instantFormatter("minute").formatToParts(instant)) part[type] = value;
  return `${part.year}/${part.month}/${part.day} ${part.hour}:${part.minute}`;
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : formatMinute(parsed);
}

// Time of day in the display time zone; used for axis ticks and notices.
export function formatClock(value: string | number | Date | null | undefined, withSeconds = false): string {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = value instanceof Date ? value : new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : instantFormatter(withSeconds ? "second" : "clock").format(parsed);
}

// An event time: the clock alone when it is today in the display time zone,
// otherwise the full date, so yesterday's evidence is never read as fresh.
export function formatEventTime(value: string | null | undefined, now: number = Date.now()): string {
  if (!value) return "—";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "—";
  const day = (instant: Date) => formatMinute(instant).slice(0, 10);
  return day(parsed) === day(new Date(now)) ? formatClock(parsed) : formatTime(value);
}

const weekdayNames = ["日", "一", "二", "三", "四", "五", "六"];
// The weekday of a trading date (an exchange calendar date, so no time zone applies), e.g. 週四.
export function formatWeekday(value: string): string {
  const parsed = /^\d{4}-\d{2}-\d{2}$/.test(value) ? new Date(value + "T00:00:00Z") : null;
  return parsed && !Number.isNaN(parsed.getTime()) ? "週" + weekdayNames[parsed.getUTCDay()] : "";
}

// A trading date (YYYY-MM-DD) as MM/DD.
export function formatShortDate(value: string | null | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return "—";
  return value.slice(5).replace("-", "/");
}

export function formatSignedNumber(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return (value > 0 ? "+" : "") + numberFormatter.format(value);
}

// Taiwan convention: profit is red (up), loss is green (down). The class only
// carries colour; the sign is always part of the formatted text as well.
export function pnlClass(value: number | null | undefined): "pnl-up" | "pnl-down" | "pnl-flat" {
  if (value === null || value === undefined || Number.isNaN(value) || value === 0) return "pnl-flat";
  return value > 0 ? "pnl-up" : "pnl-down";
}

export function statusTone(
  value: string | null | undefined,
): "positive" | "negative" | "warning" | "neutral" {
  const normalized = String(value ?? "").toLowerCase();
  if (
    [
      "normal",
      "completed",
      "cash",
      "holding",
      "long",
      "short",
      "succeeded",
      "filled",
      "complete",
    ].includes(normalized)
  )
    return "positive";
  if (["failed", "error", "failed_closed", "stop_triggered"].includes(normalized)) return "negative";
  if (["warning", "partial", "started", "running", "entry_submitted", "exit_submitted", "waiting_for_entry"].includes(normalized))
    return "warning";
  return "neutral";
}

export function dataStatusLabel(value: APIDataStatus): string {
  if (value === "complete") return "資料完整";
  if (value === "partial") return "部分資料";
  if (value === "unknown") return "無法確認";
  if (value === "unavailable") return "無法取得";
  return "沒有資料";
}
