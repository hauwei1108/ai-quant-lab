import { useEffect, useRef, useState } from "react";
import {
  loadDay,
  loadLogs,
  loadPaperSession,
  loadPerformance,
  loadPortfolioEquity,
  loadPortfolioPositions,
  loadStrategies,
  loadTrades,
} from "../api";
import type {
  HistoricalDayResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  HistoryRange,
  LogRow,
  LogsResponse,
  PaperSessionObservation,
  PortfolioEquityResponse,
  PortfolioPositionsResponse,
} from "../types";
import { joinLogPages, joinOlderPage, noLogJoin, type LogJoin } from "./log-pages";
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

// The server writes the mode upper-case into <body data-mode> (the badge text).
function paperMode(): boolean {
  return document.body.dataset.mode?.toLowerCase() === "paper";
}

// The day response is required; the other reads degrade to null (shown as unknown).
// The positions route answers for the current cycle day, so only today reads it.
async function loadHome(tradingDate: string, current: boolean, signal: AbortSignal): Promise<HomeData> {
  const paper = paperMode();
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

export interface StrategiesData {
  strategies: HistoricalStrategiesResponse;
  /** The performance days and trades (up to the server's 500) of the same period, for the per-strategy figures; null when that read failed. */
  performance: HistoricalPerformanceResponse | null;
  trades: HistoricalTradesResponse | null;
}

// The strategies response is required; the figures' reads degrade to the panel's failure line.
async function loadStrategiesPage(range: HistoryRange, signal: AbortSignal): Promise<StrategiesData> {
  const [strategies, performance, trades] = await Promise.allSettled([
    loadStrategies(range, undefined, undefined, signal),
    loadPerformance(range, undefined, undefined, signal),
    loadTrades(range, undefined, undefined, undefined, signal, 500),
  ]);
  if (strategies.status === "rejected") throw strategies.reason;
  return { strategies: strategies.value, performance: performance.status === "fulfilled" ? performance.value : null, trades: trades.status === "fulfilled" ? trades.value : null };
}

export function useStrategiesData(range: HistoryRange, refreshNonce: number): AsyncState<StrategiesData> {
  return useRemote((signal) => loadStrategiesPage(range, signal), [range, refreshNonce]);
}

export interface BotsData extends StrategiesData {
  /** The model ledger's book now (Paper only; "not_read" in Live); null when the read failed. */
  positions: PortfolioPositionsResponse | null | "not_read";
  /** The current trading date's day and night decisions (Paper only; null in Live). A failed read is null. */
  sessions: HomeData["sessions"] | null;
}

// The Dashboard page: the strategies page's reads plus the book now, which degrades to
// "持倉 UNKNOWN" on its own, and the current trading date's sessions (no date: the server's).
async function loadBotsPage(range: HistoryRange, signal: AbortSignal): Promise<BotsData> {
  const paper = paperMode();
  const [page, positions, daySession, nightSession] = await Promise.allSettled([
    loadStrategiesPage(range, signal),
    paper ? loadPortfolioPositions(signal) : Promise.resolve("not_read" as const),
    paper ? loadPaperSession("", "day", signal) : Promise.resolve(null),
    paper ? loadPaperSession("", "night", signal) : Promise.resolve(null),
  ]);
  if (page.status === "rejected") throw page.reason;
  const settled = <T,>(result: PromiseSettledResult<T | null>) => (result.status === "fulfilled" ? result.value : null);
  return { ...page.value, positions: positions.status === "fulfilled" ? positions.value : null, sessions: paper ? { day: settled(daySession), night: settled(nightSession) } : null };
}

export function useBotsData(range: HistoryRange, refreshNonce: number): AsyncState<BotsData> {
  return useRemote((signal) => loadBotsPage(range, signal), [range, refreshNonce]);
}

export const logPageRows = 200;

export interface LogsFeed {
  /** The newest page, read on every tick and filter change: the page's required read. */
  newest: AsyncState<LogsResponse>;
  /** The newest page, then the older pages still joined to it. */
  pages: LogsResponse[];
  /** The loaded rows, oldest first and once each. */
  rows: LogRow[];
  /** Older pages were dropped because more than a page of new rows came in between two reads. */
  reset: boolean;
  /** The before_sequence of the next older page; null when the last loaded page reached the first row. */
  olderBefore: number | null;
  olderLoading: boolean;
  olderError: string | null;
  loadOlder: () => void;
}

interface OlderPages { scope: string; join: LogJoin; reset: boolean; loading: boolean; error: string | null }
const noOlderPages = (scope: string): OlderPages => ({ scope, join: noLogJoin, reset: false, loading: false, error: null });

// /api/logs newest first: the newest page is read again on every tick, and 載入更早 adds
// the page below the last loaded one. Another trading date starts over from the newest page.
export function useLogsFeed(tradingDate: string, refreshNonce: number): LogsFeed {
  const newest = useRemote((signal) => loadLogs(logPageRows, undefined, tradingDate || undefined, signal), [tradingDate, refreshNonce], tradingDate);
  const [older, setOlder] = useState<OlderPages>(() => noOlderPages(tradingDate));
  const reading = useRef<AbortController | null>(null);
  // A trading_date change discards the older pages, also when the earlier date comes back.
  useEffect(() => {
    setOlder(state => (state.scope === tradingDate ? state : noOlderPages(tradingDate)));
    return () => {
      reading.current?.abort();
      reading.current = null;
    };
  }, [tradingDate]);
  const current = older.scope === tradingDate ? older : noOlderPages(tradingDate);
  const merged = newest.data ? joinLogPages(newest.data, current.join) : null;
  // A newest page read again joins the loaded range (the page it replaces stays loaded)
  // or drops it; the dropped pages stay dropped (a later older read starts below the
  // newest page again).
  useEffect(() => {
    const page = newest.data;
    if (!page) return;
    setOlder(state => {
      if (state.scope !== tradingDate) return state;
      const next = joinLogPages(page, state.join);
      return next.join === state.join ? state : { ...state, join: next.join, reset: state.reset || next.reset };
    });
  }, [newest.data, tradingDate, older]);
  const pages = newest.data && merged ? [newest.data, ...merged.join.pages] : [];
  const olderBefore = pages.length ? pages[pages.length - 1].next_before_sequence : null;
  const loadOlder = () => {
    const shown = newest.data;
    if (!shown || olderBefore === null || current.loading) return;
    const before = olderBefore;
    const controller = new AbortController();
    reading.current?.abort();
    reading.current = controller;
    setOlder(state => ({ ...(state.scope === tradingDate ? state : noOlderPages(tradingDate)), loading: true, error: null }));
    loadLogs(logPageRows, before, tradingDate || undefined, controller.signal)
      .then((page) => {
        if (controller.signal.aborted) return;
        // A page the server could not read answers nothing about the rows below: they
        // stay unknown (the error line), never "the first row is reached".
        setOlder(state => (state.scope !== tradingDate ? state : page.source.status !== "available"
          ? { ...state, loading: false, error: "日誌來源無法讀取" }
          : { ...state, join: joinOlderPage(state.join, page, shown, before), reset: false, loading: false, error: null }));
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setOlder(state => (state.scope !== tradingDate ? state : { ...state, loading: false, error: requestErrorMessage(error) }));
      });
  };
  return { newest, pages, rows: merged?.rows ?? [], reset: current.reset || (merged?.reset ?? false), olderBefore, olderLoading: current.loading, olderError: current.error, loadOlder };
}
