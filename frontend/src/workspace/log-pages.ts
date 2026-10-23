import type { LogRow, LogsResponse } from "../types";

// Pure helpers of the Logs page's paging over /api/logs (newest page first, then
// older pages through next_before_sequence).

/**
 * The loaded rows, oldest first and once each. The older pages are kept only while
 * the newest page still reaches them: firstOlderBefore is the before_sequence the first
 * older page was read with. When many new rows pushed the newest page past it, the
 * older pages would leave a gap, so they are dropped and reset says so.
 */
export function mergeLogPages(newest: LogsResponse, older: LogsResponse[], firstOlderBefore: number | null): { rows: LogRow[]; older: LogsResponse[]; reset: boolean } {
  const reaches = newest.next_before_sequence === null || (firstOlderBefore !== null && newest.next_before_sequence <= firstOlderBefore);
  const kept = older.length === 0 || reaches ? older : [];
  const rows = new Map<number, LogRow>();
  for (const page of [newest, ...kept]) for (const row of page.rows) if (!rows.has(row.sequence)) rows.set(row.sequence, row);
  return { rows: [...rows.values()].sort((left, right) => left.sequence - right.sequence), older: kept, reset: kept.length !== older.length };
}
