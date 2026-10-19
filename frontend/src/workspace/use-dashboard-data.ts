import { useEffect, useState } from "react";
import {
  loadDay,
  loadPaperSession,
  loadOperations,
  loadPerformance,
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
} from "../types";
import type { AsyncState } from "./types";

function emptyState<T>(): AsyncState<T> {
  return { data: null, loading: false, error: null, fetchedAt: null };
}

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

export function useOverviewData(
  enabled: boolean,
  tradingDate: string,
  refreshNonce: number,
): AsyncState<{
  day: HistoricalDayResponse;
  performance: HistoricalPerformanceResponse | null;
  sessions?: { day: PaperSessionObservation | null; night: PaperSessionObservation | null };
}> {
  const [state, setState] = useState<
    AsyncState<{
      day: HistoricalDayResponse;
      performance: HistoricalPerformanceResponse | null;
  sessions?: { day: PaperSessionObservation | null; night: PaperSessionObservation | null };
    }>
  >(emptyState);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((current) => ({ ...current, loading: true, error: null }));
    Promise.allSettled([
      loadDay(tradingDate, controller.signal),
      loadPerformance("all", undefined, undefined, controller.signal),
      document.body.dataset.mode === "paper" ? loadPaperSession(tradingDate, "day", controller.signal) : Promise.resolve(null),
      document.body.dataset.mode === "paper" ? loadPaperSession(tradingDate, "night", controller.signal) : Promise.resolve(null),
    ]).then((results) => {
      if (controller.signal.aborted) return;
      const dayResult = results[0];
      const performanceResult = results[1];
      if (dayResult.status === "rejected") {
        setState({
          data: null,
          fetchedAt: null,
          loading: false,
          error: requestErrorMessage(dayResult.reason),
        });
        return;
      }
      setState({
        data: {
          day: dayResult.value,
          sessions: { day: results[2].status === "fulfilled" ? results[2].value : null, night: results[3].status === "fulfilled" ? results[3].value : null },
          performance:
            performanceResult.status === "fulfilled"
              ? performanceResult.value
              : null,
        },
        loading: false,
        fetchedAt: Date.now(),
        error: null,
      });
    });
    return () => controller.abort();
  }, [enabled, tradingDate, refreshNonce]);
  return state;
}

export function usePerformanceData(
  enabled: boolean,
  range: HistoryRange,
  from: string,
  to: string,
  refreshNonce: number,
): AsyncState<HistoricalPerformanceResponse> {
  const [state, setState] =
    useState<AsyncState<HistoricalPerformanceResponse>>(emptyState);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((current) => ({ ...current, loading: true, error: null }));
    loadPerformance(
      range,
      range === "custom" ? from : undefined,
      range === "custom" ? to : undefined,
      controller.signal,
    )
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ data, loading: false, error: null, fetchedAt: Date.now() });
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            fetchedAt: null,
            loading: false,
            error: requestErrorMessage(error),
          });
        }
      });
    return () => controller.abort();
  }, [enabled, range, from, to, refreshNonce]);
  return state;
}

export function useTradesData(
  enabled: boolean,
  range: HistoryRange,
  strategyID: string,
  refreshNonce: number,
): AsyncState<HistoricalTradesResponse> {
  const [state, setState] =
    useState<AsyncState<HistoricalTradesResponse>>(emptyState);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((current) => ({ ...current, loading: true, error: null }));
    loadTrades(range, undefined, undefined, strategyID, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ data, loading: false, error: null, fetchedAt: Date.now() });
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            fetchedAt: null,
            loading: false,
            error: requestErrorMessage(error),
          });
        }
      });
    return () => controller.abort();
  }, [enabled, range, strategyID, refreshNonce]);
  return state;
}

export function useStrategiesData(
  enabled: boolean,
  range: HistoryRange,
  refreshNonce: number,
): AsyncState<HistoricalStrategiesResponse> {
  const [state, setState] =
    useState<AsyncState<HistoricalStrategiesResponse>>(emptyState);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((current) => ({ ...current, loading: true, error: null }));
    loadStrategies(range, undefined, undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ data, loading: false, error: null, fetchedAt: Date.now() });
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            fetchedAt: null,
            loading: false,
            error: requestErrorMessage(error),
          });
        }
      });
    return () => controller.abort();
  }, [enabled, range, refreshNonce]);
  return state;
}

export function useOperationsData(
  enabled: boolean,
  range: HistoryRange,
  refreshNonce: number,
): AsyncState<HistoricalOperationsResponse> {
  const [state, setState] =
    useState<AsyncState<HistoricalOperationsResponse>>(emptyState);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    setState((current) => ({ ...current, loading: true, error: null }));
    loadOperations(range, undefined, undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setState({ data, loading: false, error: null, fetchedAt: Date.now() });
        }
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) {
          setState({
            data: null,
            fetchedAt: null,
            loading: false,
            error: requestErrorMessage(error),
          });
        }
      });
    return () => controller.abort();
  }, [enabled, range, refreshNonce]);
  return state;
}
