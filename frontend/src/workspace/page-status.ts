import { useSyncExternalStore } from "react";

// Status lights never use green (green is a loss here): ok teal, warn amber,
// error orange, unknown grey.
export type StatusTone = "ok" | "warn" | "error" | "unknown";

// What the routed page knows about itself, shown in the navbar status pill and
// the browser tab title. Only the mounted page publishes, so the shell never
// shows another page's (or an earlier read's) status as current.
export interface PageStatus {
  page: string;
  tone: StatusTone;
  label: string;
  /** "事件截至" for event evidence, "資料至" for the last date with records. */
  eventLabel?: string;
  /** Preformatted; null means the page has no such time (shown as —). Omitted: not applicable. */
  eventText?: string | null;
  /** When this browser last finished reading the page's data. */
  readAt: number | null;
  /** Open position size on today's home page; null when unknown, omitted elsewhere. */
  openCount?: number | null;
  refreshable: boolean;
}

let current: PageStatus | null = null;
const listeners = new Set<() => void>();

function same(left: PageStatus | null, right: PageStatus): boolean {
  if (!left) return false;
  return (Object.keys(right) as Array<keyof PageStatus>).every((key) => left[key] === right[key])
    && Object.keys(left).length === Object.keys(right).length;
}

export function publishPageStatus(next: PageStatus): void {
  if (same(current, next)) return;
  current = next;
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The status of `page`, or null until that page has published one. */
export function usePageStatus(page: string): PageStatus | null {
  const status = useSyncExternalStore(subscribe, () => current);
  return status && status.page === page ? status : null;
}
