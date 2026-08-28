import type { ReactNode } from "react";
import { formatMoney } from "../format";
import type { HistoryRange } from "../types";
import type { Tab } from "./types";

export const rangeOptions: Array<[HistoryRange, string]> = [
  ["all", "ALL"],
  ["today", "Today"],
  ["7d", "7D"],
  ["1m", "1M"],
  ["3m", "3M"],
  ["ytd", "YTD"],
];

export function metricValue(
  value: number | null | undefined,
  suffix = "",
): string {
  const formatted = formatMoney(value);
  return formatted === "—" ? formatted : formatted + suffix;
}

export function rangeQueryLabel(range: HistoryRange): string {
  return range === "custom"
    ? "自訂期間"
    : (rangeOptions.find(([value]) => value === range)?.[1] ??
        range.toUpperCase());
}

export function TabPanel({
  id,
  tab,
  active,
  children,
}: {
  id: string;
  tab: Tab;
  active: boolean;
  children: ReactNode;
}) {
  return (
    <section
      id={id}
      className={`tab-panel ${active ? "is-active" : ""}`}
      role="tabpanel"
      aria-labelledby={`tab-${tab}`}
      tabIndex={0}
      hidden={!active}
    >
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
