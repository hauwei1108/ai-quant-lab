import type {
  HistoricalDayResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  HistoryRange,
  LogsResponse,
  PaperSessionObservation,
  PortfolioEquityResponse,
  PortfolioPositionsResponse,
  StatusResponse,
} from "./types";
import {
  DASHBOARD_SCHEMA_VERSION,
  assertHistoricalDayResponse,
  assertPaperSessionObservation,
  assertHistoricalPerformanceResponse,
  assertHistoricalStrategiesResponse,
  assertHistoricalTradesResponse,
  assertLogsResponse,
  assertPortfolioEquityResponse,
  assertPortfolioPositionsResponse,
  assertStatusResponse,
} from "./contract";

export class DashboardRequestError extends Error {
  readonly status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "DashboardRequestError";
    this.status = status;
  }
}

// At most one reload a minute, so a Dashboard that keeps refusing the Access
// token shows the failure instead of reloading forever.
function reloadOnceForSignIn() {
  const key = "aiql-dashboard-sign-in-reload";
  try {
    const last = Number(window.sessionStorage.getItem(key) ?? "0");
    if (Date.now() - last < 60_000) return;
    window.sessionStorage.setItem(key, String(Date.now()));
  } catch {
    return;
  }
  window.location.reload();
}

export async function fetchJSON<T>(
  path: string,
  signal?: AbortSignal,
  validate?: (value: unknown) => void,
): Promise<T> {
  const controller = new AbortController();
  const abort = () => controller.abort(signal?.reason);
  if (signal?.aborted) abort();
  else signal?.addEventListener("abort", abort, { once: true });
  let timedOut = false;
  const timer = window.setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, 12_000);
  try {
    const response = await fetch(`/api${path}`, {
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
      headers: { Accept: "application/json" },
    });
    // Cloudflare Access signs the Owner in before the Dashboard sees a request;
    // a 401 means that sign-in lapsed, and a full reload goes through it again.
    if (response.status === 401) {
      reloadOnceForSignIn();
      throw new DashboardRequestError("authentication_required", response.status);
    }
    // An unread error body keeps the request open; release it before failing.
    if (!response.ok) {
      await response.body?.cancel().catch(() => undefined);
      throw new DashboardRequestError(
        `request_${response.status}`,
        response.status,
      );
    }
    const value: unknown = await response.json();
    if (validate) {
      try {
        validate(value);
      } catch (error) {
        reloadOnceForSchema(value);
        throw error;
      }
    }
    return value as T;
  } catch (error) {
    if (timedOut) throw new DashboardRequestError("request_timeout");
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}

const schemaReloadKey = "aiql.dashboard.schema-reload";

// A response of another read-model version means this page's code is older (or newer)
// than the server's: reload once to fetch the matching build. The version reloaded for
// is remembered for the tab, so a server that keeps answering it cannot loop the page.
function reloadOnceForSchema(value: unknown): void {
  const version = value !== null && typeof value === "object" ? (value as { schema_version?: unknown }).schema_version : undefined;
  if (typeof version !== "number" || version === DASHBOARD_SCHEMA_VERSION) return;
  try {
    if (window.sessionStorage.getItem(schemaReloadKey) === String(version)) return;
    window.sessionStorage.setItem(schemaReloadKey, String(version));
  } catch {
    return;
  }
  window.location.reload();
}

export function queryForRange(
  range: HistoryRange,
  from?: string,
  to?: string,
): string {
  const params = new URLSearchParams({ range });
  if (range === "custom" && from && to) {
    params.set("from", from);
    params.set("to", to);
  }
  return params.toString();
}

export function loadDay(
  date: string,
  signal?: AbortSignal,
): Promise<HistoricalDayResponse> {
  return fetchJSON<HistoricalDayResponse>(
    `/history/day?trading_date=${encodeURIComponent(date)}`,
    signal,
    assertHistoricalDayResponse,
  );
}

export function loadPerformance(
  range: HistoryRange,
  from?: string,
  to?: string,
  signal?: AbortSignal,
): Promise<HistoricalPerformanceResponse> {
  return fetchJSON<HistoricalPerformanceResponse>(
    `/history/performance?${queryForRange(range, from, to)}`,
    signal,
    assertHistoricalPerformanceResponse,
  );
}

export function loadTrades(
  range: HistoryRange,
  from?: string,
  to?: string,
  strategyID?: string,
  signal?: AbortSignal,
  // After signal, so the existing callers keep their arguments; the server allows 1–500.
  limit = 100,
): Promise<HistoricalTradesResponse> {
  const params = new URLSearchParams(queryForRange(range, from, to));
  params.set("limit", String(limit));
  if (strategyID?.trim()) params.set("strategy_id", strategyID.trim());
  return fetchJSON<HistoricalTradesResponse>(
    `/history/trades?${params.toString()}`,
    signal,
    assertHistoricalTradesResponse,
  );
}

export function loadStrategies(
  range: HistoryRange,
  from?: string,
  to?: string,
  signal?: AbortSignal,
): Promise<HistoricalStrategiesResponse> {
  return fetchJSON<HistoricalStrategiesResponse>(
    `/history/strategies?${queryForRange(range, from, to)}`,
    signal,
    assertHistoricalStrategiesResponse,
  );
}

// Without a date the server answers for its current trading date.
export function loadPaperSession(date: string, session: "day" | "night", signal?: AbortSignal): Promise<PaperSessionObservation> {
  const params = new URLSearchParams(date ? { trading_date: date, session } : { session });
  return fetchJSON<PaperSessionObservation>(`/paper/session?${params.toString()}`, signal, assertPaperSessionObservation);
}

// The Dashboard's own status; the shell reads its clock every minute.
export function loadStatus(signal?: AbortSignal): Promise<StatusResponse> {
  return fetchJSON<StatusResponse>("/status", signal, assertStatusResponse);
}

export function loadPortfolioPositions(signal?: AbortSignal): Promise<PortfolioPositionsResponse> {
  return fetchJSON<PortfolioPositionsResponse>("/portfolio/positions", signal, assertPortfolioPositionsResponse);
}

// A custom range needs both dates (Go answers 400 without them), like the history loaders.
export function loadPortfolioEquity(range: HistoryRange, from?: string, to?: string, maxPoints = 500, signal?: AbortSignal): Promise<PortfolioEquityResponse> {
  const params = new URLSearchParams(queryForRange(range, from, to));
  params.set("max_points", String(maxPoints));
  return fetchJSON<PortfolioEquityResponse>(`/portfolio/equity?${params.toString()}`, signal, assertPortfolioEquityResponse);
}

export function loadLogs(limit = 100, beforeSequence?: number, tradingDate?: string, signal?: AbortSignal): Promise<LogsResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (beforeSequence !== undefined) params.set("before_sequence", String(beforeSequence));
  if (tradingDate) params.set("trading_date", tradingDate);
  return fetchJSON<LogsResponse>(`/logs?${params.toString()}`, signal, assertLogsResponse);
}
