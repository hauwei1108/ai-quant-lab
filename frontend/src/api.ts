import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  HistoryRange,
} from "./types";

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
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    credentials: "same-origin",
    cache: "no-store",
    signal,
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
  return (await response.json()) as T;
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
  );
}
