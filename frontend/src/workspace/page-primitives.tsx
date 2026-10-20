import type { ReactNode } from "react";
import { formatClock } from "../format";
import { useSettings } from "../settings";
import type { HistoryRange } from "../types";
import type { AsyncState } from "./types";

export const rangeOptions: Array<[HistoryRange, string]> = [
  ["all", "ALL"],
  ["today", "Today"],
  ["7d", "7D"],
  ["1m", "1M"],
  ["3m", "3M"],
  ["ytd", "YTD"],
];

export function FetchNotice({ state }: { state: AsyncState<unknown> }) {
  const { displayTimeZone } = useSettings();
  const text = state.loading
    ? "正在讀取最新資料…"
    : state.error ? "本次讀取失敗，請重新整理"
    : state.fetchedAt === null ? "尚未取得資料"
    : `頁面讀取 ${formatClock(state.fetchedAt, true)} (${displayTimeZone}) · 每分鐘自動更新`;
  return <div id="notice" className="notice" role="status" aria-live="polite">{text}</div>;
}

// One routed page: only the active route's PageFrame is mounted.
export function PageFrame({
  page,
  eyebrow,
  title,
  description,
  actions,
  state,
  children,
}: {
  page: string;
  eyebrow: string;
  title: string;
  description?: string;
  actions?: ReactNode;
  /** The page's data request; omit for pages without one (Settings). */
  state?: AsyncState<unknown>;
  children: ReactNode;
}) {
  const headingId = `page-${page}-title`;
  return (
    <section id={`page-${page}`} className="page" data-page={page} aria-labelledby={headingId}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">{eyebrow}</div>
          <h2 id={headingId} tabIndex={-1}>{title}</h2>
          {description && <p className="page-description">{description}</p>}
        </div>
        {actions}
      </div>
      {state && <FetchNotice state={state} />}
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
    <div className="range-controls" role="group" aria-label="資料期間">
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
