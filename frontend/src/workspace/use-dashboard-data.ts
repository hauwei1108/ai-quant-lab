import { useEffect, useState } from "react";
import {
  loadDay,
  loadPaperSession,
  loadOperations,
  loadPerformance,
  loadPortfolioEquity,
  loadPortfolioPositions,
  loadStrategies,
  loadTrades,
} from "../api";
import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  HistoryRange,
  PaperSessionObservation,
  PortfolioEquityResponse,
  PortfolioPositionsResponse,
} from "../types";
import type { AsyncState } from "./types";

function requestErrorMessage(error: unknown): string {
  if (error instanceof Error && error.name === "AbortError") return "";
  if (error instanceof Error && error.message === "authentication_required") {
    return "需要重新登入";
  }
  if (error instanceof Error && ["request_timeout", "request_504"].includes(error.message)) {
    return "讀取逾時，請重新整理再試";
  }
  return "目前無法讀取資料，請稍後再試";
}

// A page mounts its hook only while its route is active, so leaving the route
// aborts the request. Previous data stays visible while a refresh is loading,
// unless `scope` changes (another trading date): then it would be the wrong
// date's numbers beside the new date, so it is hidden until the new read ends.
function useRemote<T>(load: (signal: AbortSignal) => Promise<T>, dependencies: readonly unknown[], scope = ""): AsyncState<T> {
  const [state, setState] = useState<AsyncState<T> & { scope: string }>({ data: null, loading: true, error: null, fetchedAt: null, scope });
  useEffect(() => {
    const controller = new AbortController();
    setState((current) => (current.scope === scope ? { ...current, loading: true, error: null } : { data: null, loading: true, error: null, fetchedAt: null, scope }));
    load(controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setState({ data, loading: false, error: null, fetchedAt: Date.now(), scope });
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ data: null, fetchedAt: null, loading: false, error: requestErrorMessage(error), scope });
      });
    return () => controller.abort();
  }, dependencies);
  return state.scope === scope ? state : { data: null, loading: true, error: null, fetchedAt: null };
}

export interface HomeData {
  day: HistoricalDayResponse;
  performance: HistoricalPerformanceResponse | null;
  sessions: { day: PaperSessionObservation | null; night: PaperSessionObservation | null };
  // A Paper session read failed, so the day's Risk refusal (only in the sessions) is unknown.
  sessionReadFailed: boolean;
  /** The model ledger's book now: read on today's Paper page only ("not_read" otherwise); null when the read failed. */
  positions: PortfolioPositionsResponse | null | "not_read";
}

// The day response is required; the other reads degrade to null (shown as unknown).
// The positions route answers for the current cycle day, so only today reads it.
async function loadHome(tradingDate: string, current: boolean, signal: AbortSignal): Promise<HomeData> {
  const paper = document.body.dataset.mode === "paper";
  const [day, performance, daySession, nightSession, positions] = await Promise.allSettled([
    loadDay(tradingDate, signal),
    loadPerformance("all", undefined, undefined, signal),
    paper ? loadPaperSession(tradingDate, "day", signal) : Promise.resolve(null),
    paper ? loadPaperSession(tradingDate, "night", signal) : Promise.resolve(null),
    current && paper ? loadPortfolioPositions(signal) : Promise.resolve("not_read" as const),
  ]);
  if (day.status === "rejected") throw day.reason;
  const settled = <T,>(result: PromiseSettledResult<T | null>) => (result.status === "fulfilled" ? result.value : null);
  return {
    day: day.value,
    performance: settled(performance),
    sessions: { day: settled(daySession), night: settled(nightSession) },
    sessionReadFailed: daySession.status === "rejected" || nightSession.status === "rejected",
    positions: settled(positions),
  };
}

export function useHomeData(tradingDate: string, today: string, refreshNonce: number): AsyncState<HomeData> {
  const current = tradingDate === today;
  return useRemote((signal) => loadHome(tradingDate, current, signal), [tradingDate, current, refreshNonce], tradingDate);
}

export interface PerformanceData {
  performance: HistoricalPerformanceResponse;
  /** The trades of the same period (up to the server's 500); null when only that read failed (shown as such, not as no trades). */
  trades: HistoricalTradesResponse | null;
  /** The model account's equity of the same period; null when only that read failed. */
  equity: PortfolioEquityResponse | null;
}

// The performance response is required; the trades and the equity degrade to their panels' failure lines.
async function loadPerformancePage(range: HistoryRange, from: string | undefined, to: string | undefined, signal: AbortSignal): Promise<PerformanceData> {
  const [performance, trades, equity] = await Promise.allSettled([
    loadPerformance(range, from, to, signal),
    loadTrades(range, from, to, undefined, signal, 500),
    loadPortfolioEquity(range, from, to, 500, signal),
  ]);
  if (performance.status === "rejected") throw performance.reason;
  return { performance: performance.value, trades: trades.status === "fulfilled" ? trades.value : null, equity: equity.status === "fulfilled" ? equity.value : null };
}

export function usePerformanceData(range: HistoryRange, from: string, to: string, refreshNonce: number): AsyncState<PerformanceData> {
  const custom = range === "custom";
  // The dates matter only to a custom range: a named range is not read again when they change.
  return useRemote((signal) => loadPerformancePage(range, custom ? from : undefined, custom ? to : undefined, signal), [range, custom ? from : "", custom ? to : "", refreshNonce]);
}

export function useTradesData(range: HistoryRange, strategyID: string, refreshNonce: number): AsyncState<HistoricalTradesResponse> {
  return useRemote((signal) => loadTrades(range, undefined, undefined, strategyID, signal), [range, strategyID, refreshNonce]);
}

// The trading day of the trade selected on the trades page: its session holds the stop
// and the orders. Nothing is read until a trade is selected.
export function useTradeDayData(tradingDate: string | null, refreshNonce: number): AsyncState<HistoricalDayResponse | null> {
  return useRemote((signal) => (tradingDate ? loadDay(tradingDate, signal) : Promise.resolve(null)), [tradingDate, refreshNonce], tradingDate ?? "");
}

export function useStrategiesData(range: HistoryRange, refreshNonce: number): AsyncState<HistoricalStrategiesResponse> {
  return useRemote((signal) => loadStrategies(range, undefined, undefined, signal), [range, refreshNonce]);
}

export function useLogsData(range: HistoryRange, refreshNonce: number): AsyncState<HistoricalOperationsResponse> {
  return useRemote((signal) => loadOperations(range, undefined, undefined, signal), [range, refreshNonce]);
}
