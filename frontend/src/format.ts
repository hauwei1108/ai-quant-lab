import type { HistoryDataStatus } from "./types";

const numberFormatter = new Intl.NumberFormat("zh-TW", {
  maximumFractionDigits: 2,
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
  portfolio_ledger: "Portfolio 帳本",
  completed_cash: "完整空手日",
};

export function strategyName(id: string): string {
  if (id === "tmf-foreign-options-agreement-only") return "外資期貨與選擇權同向策略";
  if (id === "tmf-sector-relative-sideway-reversal-provisional") return "產業相對強弱盤整反轉策略";
  return id;
}

export function humanize(value: string | null | undefined): string {
  if (!value) return "未確認";
  return labels[value.toLowerCase()] ?? value;
}

export function formatNumber(value: number | null | undefined): string {
  return value === null || value === undefined || Number.isNaN(value)
    ? "—"
    : numberFormatter.format(value);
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

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(
    value.includes("T") ? value : `${value}T00:00:00+08:00`,
  );
  return Number.isNaN(parsed.getTime()) ? value : dateFormatter.format(parsed);
}

export function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : instantFormatter("minute").format(parsed);
}

// Time of day in the display time zone; used for axis ticks and notices.
export function formatClock(value: string | number | Date | null | undefined, withSeconds = false): string {
  if (value === null || value === undefined || value === "") return "—";
  const parsed = value instanceof Date ? value : new Date(value);
  return Number.isNaN(parsed.getTime()) ? "—" : instantFormatter(withSeconds ? "second" : "clock").format(parsed);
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

export function dataStatusLabel(value: HistoryDataStatus): string {
  if (value === "complete") return "資料完整";
  if (value === "partial") return "部分資料";
  return "沒有資料";
}
