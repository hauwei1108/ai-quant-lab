import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  HistoryRange,
  PaperSessionObservation,
} from "./types";
import {
  assertHistoricalDayResponse,
  assertPaperSessionObservation,
  assertHistoricalOperationsResponse,
  assertHistoricalPerformanceResponse,
  assertHistoricalStrategiesResponse,
  assertHistoricalTradesResponse,
} from "./contract";

export class DashboardRequestError extends Error {
  readonly status: number;

  constructor(message: string, status = 0) {
    super(message);
    this.name = "DashboardRequestError";
    this.status = status;
  }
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
    if (response.status === 401) {
      window.location.href = "/auth/google";
      throw new DashboardRequestError("authentication_required", response.status);
    }
    if (!response.ok)
      throw new DashboardRequestError(
        `request_${response.status}`,
        response.status,
      );
    const value: unknown = await response.json();
    validate?.(value);
    return value as T;
  } catch (error) {
    if (timedOut) throw new DashboardRequestError("request_timeout");
    throw error;
  } finally {
    window.clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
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
): Promise<HistoricalTradesResponse> {
  const params = new URLSearchParams(queryForRange(range, from, to));
  params.set("limit", "100");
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

export function loadOperations(
  range: HistoryRange,
  from?: string,
  to?: string,
  signal?: AbortSignal,
): Promise<HistoricalOperationsResponse> {
  const params = new URLSearchParams(queryForRange(range, from, to));
  params.set("limit", "500");
  return fetchJSON<HistoricalOperationsResponse>(
    `/history/operations?${params.toString()}`,
    signal,
    assertHistoricalOperationsResponse,
  );
}

export function loadPaperSession(date: string, session: "day" | "night", signal?: AbortSignal): Promise<PaperSessionObservation> {
  return fetchJSON<PaperSessionObservation>(`/paper/session?trading_date=${encodeURIComponent(date)}&session=${session}`, signal, assertPaperSessionObservation);
}
