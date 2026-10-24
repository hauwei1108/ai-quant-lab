import type { LogRow, LogsResponse } from "../types";

// Pure helpers of the Logs page's paging over /api/logs (newest page first, then
// older pages through next_before_sequence).

/**
 * The loaded range below the newest page: the older pages 載入更早 read (newest of them
 * first), the rows of earlier newest pages that the current one no longer holds, the
 * newest page the range was last joined to (base), and the sequence a newest page must
 * reach when base names no tail (its next_before_sequence at most reach).
 */
export interface LogJoin { pages: LogsResponse[]; carried: LogRow[]; base: LogsResponse | null; reach: number | null }
export const noLogJoin: LogJoin = { pages: [], carried: [], base: null, reach: null };

const sortedRows = (groups: LogRow[][]): LogRow[] => {
  const rows = new Map<number, LogRow>();
  for (const group of groups) for (const row of group) if (!rows.has(row.sequence)) rows.set(row.sequence, row);
  return [...rows.values()].sort((left, right) => left.sequence - right.sequence);
};

/** The range after 載入更早 read page with before_sequence before, under the newest page shown. */
export function joinOlderPage(join: LogJoin, page: LogsResponse, shown: LogsResponse, before: number): LogJoin {
  return join.pages.length ? { ...join, pages: [...join.pages, page] } : { pages: [page], carried: [], base: shown, reach: before };
}

/**
 * The loaded rows, oldest first and once each. A newest page read again takes the place
 * of base, whose rows stay loaded: base's window ran up to its tail_sequence, so the new
 * page leaves no row out while its next_before_sequence is at most that tail + 1. When
 * more than a page of rows came in between, the older rows would leave a gap, so they
 * are dropped and reset says so. A newest page that is not available changes nothing.
 */
export function joinLogPages(newest: LogsResponse, join: LogJoin): { rows: LogRow[]; join: LogJoin; reset: boolean } {
  const older = join.pages.map(page => page.rows);
  if (!join.pages.length) return { rows: sortedRows([newest.rows]), join, reset: false };
  if (join.base === newest || newest.source.status !== "available") return { rows: sortedRows([newest.rows, join.base?.rows ?? [], join.carried, ...older]), join, reset: false };
  const tail = join.base?.source.status === "available" ? join.base.source.tail_sequence : null;
  const reach = tail !== null ? tail + 1 : join.reach;
  const next = newest.next_before_sequence;
  if (next !== null && (reach === null || next > reach)) return { rows: sortedRows([newest.rows]), join: noLogJoin, reset: true };
  // The rows at or above next are the newest page's own; the rest of base stays below it.
  const carried = next === null ? [] : [...(join.base?.rows ?? []), ...join.carried].filter(row => row.sequence < next);
  return { rows: sortedRows([newest.rows, carried, ...older]), join: { pages: join.pages, carried, base: newest, reach }, reset: false };
}
