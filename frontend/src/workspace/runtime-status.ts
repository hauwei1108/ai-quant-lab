import { useSyncExternalStore } from "react";
import { formatClock, formatEventTime, formatTime, stageLabel } from "../format";
import type { StatusCommand, StatusResponse } from "../types";
import type { AsyncState } from "./types";

// The shell's /api/status read (app.tsx useTradingClock), shared with every consumer
// so nothing reads the route a second time. It holds the last settled read.
let current: AsyncState<StatusResponse> = { data: null, loading: true, error: null, fetchedAt: null };
const listeners = new Set<() => void>();

export function publishRuntimeStatus(state: AsyncState<StatusResponse>): void {
  if (current.data === state.data && current.loading === state.loading && current.error === state.error && current.fetchedAt === state.fetchedAt) return;
  current = state;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useRuntimeStatus(): AsyncState<StatusResponse> {
  return useSyncExternalStore(subscribe, () => current);
}

export type CommandWord = "完成" | "失敗" | "已開始" | "未見結束" | "結果未知";
export interface CommandPick {
  item: StatusCommand;
  word: CommandWord;
  /** The time the word refers to. */
  at: string | null;
  basis: "failed_today" | "unfinished" | "newest";
}

// A display bound, not evidence of health: 已開始 claims only that a start was recorded.
const unfinishedAfter = 10 * 60_000;
const instant = (value: string | null) => (value === null ? Number.NEGATIVE_INFINITY : Date.parse(value));
const activityAt = (item: StatusCommand) => (instant(item.last_terminal_at) > instant(item.last_started_at) ? item.last_terminal_at : item.last_started_at);
const newestBy = (items: StatusCommand[], time: (item: StatusCommand) => string | null) =>
  items.reduce<StatusCommand | null>((best, item) => (best === null || instant(time(item)) > instant(time(best)) ? item : best), null);
// A start without a known time is never read as recent.
const startedLongAgo = (item: StatusCommand, now: number) => item.last_started_at === null || !(now - Date.parse(item.last_started_at) <= unfinishedAfter);

/**
 * The Portfolio command the Runtime summary names: a failure today first, then a run
 * today without its end for over 10 minutes, then the newest activity (today's when
 * there is any). An unfinished run is named by its start, never the previous run's end.
 * null when there is no paper-portfolio.* item. now is ms since epoch.
 */
export function pickRuntimeCommand(status: StatusResponse, now: number): CommandPick | null {
  const items = status.commands.items.filter(item => item.stage.startsWith("paper-portfolio."));
  if (!items.length) return null;
  const today = status.clock.current_trading_date;
  const todays = today === null ? [] : items.filter(item => item.trading_date === today);
  const failed = newestBy(todays.filter(item => item.last_process_result === "exit_failed"), item => item.last_terminal_at);
  if (failed) return { item: failed, word: "失敗", at: failed.last_terminal_at, basis: "failed_today" };
  const unfinished = newestBy(todays.filter(item => item.last_process_result === "started_without_terminal" && startedLongAgo(item, now)), item => item.last_started_at);
  if (unfinished) return { item: unfinished, word: "未見結束", at: unfinished.last_started_at, basis: "unfinished" };
  const item = newestBy(todays.length ? todays : items, activityAt)!;
  switch (item.last_process_result) {
    case "started_without_terminal":
      return { item, word: startedLongAgo(item, now) ? "未見結束" : "已開始", at: item.last_started_at, basis: "newest" };
    case "exit_ok":
      return { item, word: "完成", at: item.last_terminal_at, basis: "newest" };
    case "exit_failed":
      // Only an earlier day's failure reaches here; it is still a failure.
      return { item, word: "失敗", at: item.last_terminal_at, basis: "newest" };
    default:
      return { item, word: "結果未知", at: activityAt(item), basis: "newest" };
  }
}

export interface RuntimeSummary {
  /** Pill: "Runtime 12:35 完成" / "Runtime 10/17 完成". */
  short: string;
  /** Menu and 一般: "最近指令 盤中風控輪詢 完成 · 12:35". */
  line: string;
  /** InfoTip: completeness, cache and host caveats. */
  detail: string;
  hostUnknown: boolean;
  /** data_sources.runtime_db === "unavailable" */
  cacheOnly: boolean;
}

const incomplete = "指令紀錄可能不完整（寫入端佇列滿時會丟棄）。";
const hostSentence = "Dashboard 無法探測主機，主機是否在線 UNKNOWN。";
const cacheSentence = "Runtime 資料庫無法讀取，指令紀錄來自快取，可能不是最新";
/** data_sources.runtime_db is unavailable: said with every read failure and the data sources. */
export const runtimeDatabaseSentence = "無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行";
const databaseSentence = runtimeDatabaseSentence + "。";

// The display-time-zone calendar date of an instant, as YYYY/MM/DD.
const civilDate = (value: string | number) => formatTime(new Date(value).toISOString()).slice(0, 10);

/** The Runtime part of the pill, the menu and the 一般 tab. It never claims the Runtime is online. */
export function runtimeSummary(state: AsyncState<StatusResponse>, now: number): RuntimeSummary {
  const status = state.data;
  // Without a status read nothing shows the host, so it stays unknown.
  const hostUnknown = status === null || status.unknown_fields.includes("status.host_state");
  const cacheOnly = status?.data_sources.runtime_db === "unavailable";
  const fromCache = cacheOnly && status?.commands.status === "available";
  const summary = (short: string, line: string, extra = ""): RuntimeSummary => ({
    short, line: fromCache ? line + " · " + cacheSentence : line,
    detail: incomplete + (hostUnknown ? hostSentence : "") + (fromCache ? cacheSentence + "。" : cacheOnly ? databaseSentence : "") + extra,
    hostUnknown, cacheOnly,
  });
  if (status === null) return state.loading && !state.error ? summary("Runtime 讀取中", "伺服器狀態讀取中") : summary("Runtime —", "伺服器狀態讀取失敗");
  if (status.commands.status === "not_configured") return summary("Runtime 未設定指令紀錄", "未設定指令紀錄");
  if (status.commands.status === "unavailable") return summary("Runtime 指令紀錄無法讀取", "指令紀錄無法讀取");
  const pick = pickRuntimeCommand(status, now);
  if (!pick) return summary("Runtime 尚無指令紀錄", "尚無指令紀錄");
  // A fixed short form without the stage or the year: the time today, else the date.
  const when = pick.at === null || Number.isNaN(Date.parse(pick.at)) ? "—" : civilDate(pick.at) === civilDate(now) ? formatClock(pick.at) : civilDate(pick.at).slice(5);
  const stage = stageLabel(pick.item.stage) ?? pick.item.stage;
  const line = (pick.basis === "failed_today" ? "今日 " : "最近指令 ") + stage + " " + pick.word + " · " + formatEventTime(pick.at, now);
  return summary("Runtime " + when + " " + pick.word, line, pick.word === "已開始" ? "已開始不代表正在正常執行。" : "");
}

const outcomeLabels: Record<NonNullable<StatusCommand["last_outcome"]>, string> = {
  closed: "已平倉", opened: "已開倉", order_intent_authorized: "已授權委託", risk_rejected: "風控拒絕", no_action: "無動作", unknown: "結果未知",
};
/** What a command's last run did, as the Operation Log recorded it. */
export const commandOutcomeLabel = (outcome: StatusCommand["last_outcome"]) => (outcome ? outcomeLabels[outcome] : "結果未知");

const ledgerLabels: Record<StatusResponse["ledger"]["status"], string> = { verified: "已驗證", untrusted: "未通過驗證", unverified: "驗證未更新", unavailable: "無法讀取" };
/** The model ledger as /api/status sees it: its state, then its revision, time and a pending order. */
export function ledgerText(ledger: StatusResponse["ledger"], now: number): { value: string; note: string } {
  const parts = [ledger.revision === null ? "版本未知" : "第 " + ledger.revision + " 版", ...(ledger.recorded_at ? [formatEventTime(ledger.recorded_at, now)] : []),
    ...(ledger.pending_order === true ? ["有待處理委託"] : [])];
  return { value: ledgerLabels[ledger.status], note: parts.join(" · ") };
}

/** Whether the Paper Release was corroborated by the Runtime's own records. */
export const corroborationText = (corroborated: boolean | null) => (corroborated === true ? "已互相印證" : corroborated === false ? "未印證" : "無法檢查");

const severityLabels: Record<string, string> = { critical: "嚴重", major_anomaly: "重大異常", warning: "警告" };
/** An alert's severity in words; an unfamiliar one is shown as-is. */
export const alertSeverityLabel = (severity: string | null) => (severity ? severityLabels[severity] ?? severity : "等級未知");
