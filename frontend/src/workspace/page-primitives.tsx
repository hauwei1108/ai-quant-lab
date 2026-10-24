import { useEffect, useSyncExternalStore, type ReactNode } from "react";
import { ErrorBlock } from "../components";
import { dataStatusLabel, formatClock, formatEventTime } from "../format";
import { useSettings } from "../settings";
import type { APIDataStatus, APIMeta, HistoryRange } from "../types";
import { publishPageStatus, type StatusTone } from "./page-status";
import { runtimeDatabaseSentence, useRuntimeStatus } from "./runtime-status";
import type { AsyncState } from "./types";

// The phone breakpoint in styles.css: there a trade's detail opens as a dialog instead
// of a panel, and lists show fewer rows.
const phoneQuery = "(max-width: 639.98px)";

function subscribePhone(listener: () => void): () => void {
  const query = window.matchMedia(phoneQuery);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}

/** True on phone widths; re-renders when the window crosses the breakpoint. */
export function useIsPhone(): boolean {
  return useSyncExternalStore(subscribePhone, () => window.matchMedia(phoneQuery).matches);
}

const rangeOptions: Array<[HistoryRange, string]> = [
  ["all", "全部"],
  ["today", "今日"],
  ["7d", "7 天"],
  ["1m", "1 月"],
  ["3m", "3 月"],
  ["ytd", "今年"],
];

// The page's read for screen readers (and tests): the visible equivalent is the
// navbar status pill, so this line is not drawn.
function FetchNotice({ state }: { state: AsyncState<unknown> }) {
  const { displayTimeZone } = useSettings();
  const text = state.loading
    ? "正在讀取最新資料…"
    : state.error ? "本次讀取失敗，請重新整理"
    : state.fetchedAt === null ? "尚未取得資料"
    : `頁面讀取 ${formatClock(state.fetchedAt, true)} (${displayTimeZone}) · 每分鐘自動更新`;
  return <div id="notice" className="notice sr-only" role="status" aria-live="polite">{text}</div>;
}

/** What a page knows about its data once it has some; the read state is added here. */
export interface PageStatusInput {
  tone: StatusTone;
  label: string;
  /** The label of a failed read; "讀取失敗" when omitted. */
  errorLabel?: string;
  eventLabel?: string;
  eventText?: string | null;
  openCount?: number | null;
}

// Partial and unknown data are a warning; unavailable and empty carry no data at all.
export const dataTone = (status: APIDataStatus): StatusTone => (status === "complete" ? "ok" : status === "partial" || status === "unknown" ? "warn" : "unknown");

// A history read's own evidence status (the routes without a position).
export function historyStatus(data: { data_status: APIDataStatus; available_to: string | null } | null): PageStatusInput | undefined {
  if (!data) return undefined;
  return { tone: dataTone(data.data_status), label: dataStatusLabel(data.data_status), eventLabel: "資料至", eventText: data.available_to };
}

// An /api/* read's own evidence status (logs): the newest record it saw.
export function apiStatus(meta: Pick<APIMeta, "data_status" | "evidence_as_of"> | null): PageStatusInput | undefined {
  if (!meta) return undefined;
  return { tone: dataTone(meta.data_status), label: dataStatusLabel(meta.data_status), eventLabel: "最新紀錄", eventText: meta.evidence_as_of === null ? null : formatEventTime(meta.evidence_as_of) };
}

function usePublishedStatus(page: string, state: AsyncState<unknown>, status: PageStatusInput | undefined) {
  const tone = state.error ? "error" : status?.tone ?? "unknown";
  const label = state.error ? status?.errorLabel ?? "讀取失敗" : status?.label ?? "讀取中";
  const eventLabel = !state.error ? status?.eventLabel : undefined;
  const eventText = !state.error ? status?.eventText : undefined;
  const openCount = !state.error ? status?.openCount : undefined;
  const readAt = state.fetchedAt;
  useEffect(() => {
    publishPageStatus({
      page, tone, label, readAt,
      ...(eventLabel === undefined ? {} : { eventLabel, eventText }),
      ...(openCount === undefined ? {} : { openCount }),
    });
  }, [page, tone, label, eventLabel, eventText, openCount, readAt]);
}

/** Why a read failed beyond its own message: the Runtime database cannot be read (null when it can, or is not known). */
export function useRuntimeDatabaseNote(): string | null {
  return useRuntimeStatus().data?.data_sources.runtime_db === "unavailable" ? runtimeDatabaseSentence : null;
}

// A page's required read failed. When the Runtime database cannot be read either, the
// message says so, and that this does not mean Paper stopped or is still running.
export function PageReadError({ message }: { message: string }) {
  const note = useRuntimeDatabaseNote();
  return <ErrorBlock message={note ? message + "。" + note : message} />;
}

// One routed page: only the active route's PageFrame is mounted. FreqUI has no
// page header, so the heading is for assistive technology only and the controls
// sit in a one-line toolbar above the panels. A `fill` page (trades, logs) ends at
// the bottom of the window on wide screens: its last grid row takes the space left.
export function PageFrame({
  page,
  title,
  toolbar,
  state,
  status,
  fill = false,
  children,
}: {
  page: string;
  title: string;
  toolbar?: ReactNode;
  /** The page's required read (Settings: the shared /api/status read). */
  state: AsyncState<unknown>;
  status?: PageStatusInput;
  fill?: boolean;
  children: ReactNode;
}) {
  usePublishedStatus(page, state, status);
  const headingId = `page-${page}-title`;
  return (
    <section id={`page-${page}`} className={"page" + (fill ? " page-fill-layout" : "")} data-page={page} aria-labelledby={headingId}>
      <h2 id={headingId} className="sr-only" tabIndex={-1}>{title}</h2>
      <FetchNotice state={state} />
      {toolbar && <div className="page-toolbar">{toolbar}</div>}
      {children}
    </section>
  );
}

export function RangeControls({
  range,
  setRange,
  includeCustom = false,
}: {
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  includeCustom?: boolean;
}) {
  return (
    <div className="button-group" role="group" aria-label="資料期間">
      {rangeOptions.map(([value, label]) => (
        <button
          type="button"
          key={value}
          aria-pressed={range === value}
          onClick={() => setRange(value)}
        >
          {label}
        </button>
      ))}
      {includeCustom && (
        <button
          type="button"
          aria-pressed={range === "custom"}
          onClick={() => setRange("custom")}
        >
          自訂
        </button>
      )}
    </div>
  );
}

export function SelectRange({
  id,
  value,
  setValue,
}: {
  id: string;
  value: HistoryRange;
  setValue: (value: HistoryRange) => void;
}) {
  return (
    <select
      id={id}
      value={value}
      onChange={(event) => setValue(event.target.value as HistoryRange)}
    >
      {rangeOptions.map(([option, label]) => (
        <option value={option} key={option}>
          {label}
        </option>
      ))}
    </select>
  );
}
