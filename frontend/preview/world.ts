// Serves the history endpoints from per-date day records the way internal/dashboard does
// on contract v2: performance lists exchange trading days only, each classified by the
// Owner day rules (closed, idle_flat, proven_without_marker, in_progress, unknown,
// pre_ledger, future); only Portfolio round trips count, from the first unknown day on the
// cumulative values are unknown, and unknown values stay null.
import type {
  APIDataStatus, DailyResearchReview, DayEvidence, HistoricalDayResponse, HistoricalOperation, HistoricalOperationsResponse, HistoricalPerformanceResponse,
  HistoricalStrategiesResponse, HistoricalTrade, HistoricalTradesResponse, HistoryMeta, HistoryRange, IntegrityView, LogsResponse,
  PaperSessionObservation, PerformanceMetrics, PerformancePoint, PortfolioEquityResponse, PortfolioPositionsResponse, PositionView, ResearchTrial,
  StatusResponse, StrategyPerformance, StrategyProfile,
} from "../src/types";
import { DASHBOARD_SCHEMA_VERSION } from "../src/contract";
import { addDays, calendarDates, firstPaperDate, isTradingDate, iso, sessionWindow, type Session } from "./market";
import { previewEquity, previewLedgerSeries, previewLogs, previewPositions, previewStatus } from "./portfolio";

export type SessionEvidence = PaperSessionObservation["evidence"];

export interface DayRecord {
  day: HistoricalDayResponse;
  // How the trusted 200k model ledger classifies this trading day.
  evidence: Exclude<DayEvidence, "pre_ledger" | "future">;
  unknownReason?: string;
  completed: boolean;
  failed: boolean;
  cash: boolean;
  // Cycles with a known strategy identity (the strategy page's usage count).
  cycles: Array<{ id: string; strategy_id: string; strategy_version: string; at: string }>;
  sessions: Record<Session, SessionEvidence>;
}

export interface HistoryQuery { range: string; from?: string; to?: string; strategyID?: string; limit?: number; offset?: number }

export class InvalidHistoryRequest extends Error {}

export interface World {
  day(date: string): HistoricalDayResponse;
  performance(query: HistoryQuery): HistoricalPerformanceResponse;
  trades(query: HistoryQuery): HistoricalTradesResponse;
  strategies(query: HistoryQuery): HistoricalStrategiesResponse;
  operations(query: HistoryQuery): HistoricalOperationsResponse;
  session(date: string, session: Session): PaperSessionObservation;
  positions(): PortfolioPositionsResponse;
  equity(query: HistoryQuery, maxPoints: number): PortfolioEquityResponse;
  status(): StatusResponse;
  logs(limit: number, before?: number, tradingDate?: string): LogsResponse;
}

// internal/dashboard ExpectedTimelineStages.
export const expectedStages = ["preparation", "decision", "gap_check", "risk", "order", "fill", "exit", "eod", "reconcile"] as const;
const partialMessage = "部分資料不完整；統計只使用已驗證紀錄";
const emptyMessage = "這段期間沒有可用資料";
export const previewIntegrity: IntegrityView = { chain: "verified", ledger: "verified", evidence_tail_sequence: 4120, untrusted_from_sequence: null, reason: null };

interface DayClass { date: string; evidence: DayEvidence; reason: string | null; hasEvidence: boolean }
const known = (day: DayClass) => day.evidence === "closed" || day.evidence === "idle_flat" || day.evidence === "proven_without_marker";
const isPortfolio = (row: HistoricalTrade) => row.source === "portfolio_ledger";

// performance_days.go pointDataStatus: a proven day after the first unknown one keeps its
// own net but not the cumulative, so it is partial.
function pointStatus(day: DayClass, cascading: boolean): APIDataStatus {
  if (known(day)) return cascading ? "partial" : "complete";
  if (day.evidence === "in_progress") return "partial";
  if (day.evidence === "unknown") return "unknown";
  if (day.evidence === "pre_ledger") return day.hasEvidence ? "unavailable" : "empty";
  return "empty";
}

// performance_days.go dayMessage.
function dayMessage(day: DayClass): string {
  const messages: Record<DayEvidence, string> = { closed: "交易日已收盤結算", idle_flat: "帳本證明當日沒有部位與交易", proven_without_marker: "缺收盤結算標記，但帳本證明當日已空手",
    in_progress: "交易日進行中", pre_ledger: "模型帳戶開始記帳前的日子，不列入績效", future: "尚未到這個交易日", unknown: "交易日尚未結算，無法確認當日損益" };
  return messages[day.evidence];
}

const tradeTime = (row: HistoricalTrade) => Date.parse(row.exit_at ?? row.entry_at ?? row.entry_recorded_at ?? "1970-01-01T00:00:00Z");
const newestFirst = (left: HistoricalTrade, right: HistoricalTrade) => tradeTime(right) - tradeTime(left) || (right.id > left.id ? 1 : right.id < left.id ? -1 : 0);

function monthsBefore(date: string, months: number): string {
  const [year, month, day] = date.split("-").map(Number);
  return new Date(Date.UTC(year, month - 1 - months, day)).toISOString().slice(0, 10);
}

function validDate(value: string | undefined): value is string {
  return !!value && /^\d{4}-\d{2}-\d{2}$/.test(value) && new Date(value + "T00:00:00Z").toISOString().slice(0, 10) === value;
}

// A scenario's own versions of the Phase 2a responses, from the generated ones.
export interface PortfolioOverrides {
  positions?(response: PortfolioPositionsResponse): PortfolioPositionsResponse;
  equity?(response: PortfolioEquityResponse, query: HistoryQuery): PortfolioEquityResponse;
  status?(response: StatusResponse): StatusResponse;
  logs?(response: LogsResponse, limit: number, before?: number, tradingDate?: string): LogsResponse;
}

export interface WorldOptions {
  today: string; now: string; latestReview: DailyResearchReview | null; library: StrategyProfile[]; trials: ResearchTrial[];
  // The first trading day of the 200k model ledger (default: the first Paper day); earlier days are pre_ledger.
  ledgerStart?: string;
  portfolio?: PortfolioOverrides;
}

// A round trip before the ledger existed is a legacy Runtime audit trip (history.go
// runtimeRoundTrip), never a Portfolio one.
function legacyTrip(row: HistoricalTrade): HistoricalTrade {
  return { ...row, id: row.cycle_id + ":roundtrip", source: "runtime_evidence", entry_at: row.entry_recorded_at, lane: null, position_id: null, entry_recorded_at: null, entry_authorized_at: null,
    stop_price_twd: null, planned_loss_twd: null, holding_trading_days: null, price_unit: null, fee_basis: row.lifecycle === "closed" ? "recorded_fee" : null, unknown_fields: [] };
}

export function createWorld(records: DayRecord[], options: WorldOptions): World {
  const ledgerStart = options.ledgerStart ?? firstPaperDate;
  const byDate = new Map(records.map(record => [record.day.trading_date, record]));
  const observed = [...byDate.keys()].sort();
  const rows = records.flatMap(record => record.day.trades.trades).filter((row, index, all) => all.findIndex(other => other.id === row.id) === index)
    .map(row => (isPortfolio(row) && row.trading_date < ledgerStart ? legacyTrip(row) : row)).sort(newestFirst);
  const { today } = options;
  const overrides = options.portfolio ?? {};
  const closedDays = records.filter(record => record.evidence === "closed").map(record => record.day.trading_date);

  // performance_days.go classifyDay, from the day records.
  function classOf(date: string): DayClass {
    const record = byDate.get(date);
    if (date > today) return { date, evidence: "future", reason: null, hasEvidence: false };
    if (date < ledgerStart) return { date, evidence: "pre_ledger", reason: null, hasEvidence: !!record || rows.some(row => row.trading_date === date) };
    if (!record) return { date, evidence: "unknown", reason: "day_not_closed", hasEvidence: false };
    return { date, evidence: record.evidence, reason: record.evidence === "unknown" ? record.unknownReason ?? "day_not_closed" : null, hasEvidence: true };
  }
  const classesOf = (dates: string[]) => dates.filter(isTradingDate).map(classOf);

  // round_trips.go: an open lot is in every window ending on or after its entry day, a
  // closed trip on its exit day, any other row on its trading date.
  const inWindow = (row: HistoricalTrade, span: { from: string; to: string }) => isPortfolio(row) && row.lifecycle === "open"
    ? !!row.entry_trading_date && row.entry_trading_date <= span.to
    : row.trading_date >= span.from && row.trading_date <= span.to;
  const onDay = (row: HistoricalTrade, date: string) => isPortfolio(row)
    ? (row.lifecycle === "open" ? !!row.entry_trading_date && row.entry_trading_date <= date : row.entry_trading_date === date || row.exit_trading_date === date)
    : row.trading_date === date;
  const undated = rows.filter(row => row.trading_date === "").length;

  // history.go historyMeta: the observed-date meta the Operations route keeps.
  function observedMeta(range: HistoryRange, from: string, to: string, dates: string[]): HistoryMeta {
    const missing = dates.filter(date => !byDate.has(date));
    const anyObserved = dates.length > 0 && missing.length < dates.length;
    return {
      schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper", range, requested_from: from, requested_to: to,
      available_from: observed[0] ?? null, available_to: observed[observed.length - 1] ?? null,
      data_status: !anyObserved ? "empty" : missing.length ? "partial" : "complete",
      data_message: !anyObserved ? emptyMessage : missing.length ? partialMessage : "資料完整",
      missing_dates: missing, unknown_fields: missing.length ? ["history.missing_dates"] : [], integrity: previewIntegrity,
    };
  }

  // history.go classifiedMeta: the missing dates are the unknown trading days.
  function historyMeta(range: HistoryRange, from: string, to: string, classes: DayClass[], partialReasons: string[], anyRows: boolean, extra: string[]): HistoryMeta {
    const missing = classes.filter(day => day.evidence === "unknown").map(day => day.date);
    const considered = anyRows || classes.some(day => day.evidence === "unknown" || known(day) || day.evidence === "in_progress" || day.evidence === "pre_ledger" && day.hasEvidence);
    const partial = missing.length > 0 || partialReasons.length > 0;
    const unknown = [...extra, ...partialReasons, ...(missing.length ? ["history.missing_dates"] : [])];
    return {
      schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper", range, requested_from: from, requested_to: to,
      available_from: observed[0] ?? null, available_to: observed[observed.length - 1] ?? null,
      data_status: !considered ? "empty" : partial ? "partial" : "complete",
      data_message: !considered ? emptyMessage : partial ? partialMessage : "資料完整",
      missing_dates: missing, unknown_fields: [...new Set(unknown)].sort(), integrity: previewIntegrity,
    };
  }

  // finalize: the day's own status, and its trade list framed like a one-day history window.
  for (const record of records) {
    const day = record.day;
    const date = day.trading_date;
    const dayClass = classOf(date);
    day.data_status = pointStatus(dayClass, false);
    day.data_message = dayMessage(dayClass);
    day.trades.trades = rows.filter(row => onDay(row, date));
    const partial = day.trades.trades.filter(row => row.completeness !== "complete").length;
    const meta = historyMeta("custom", date, date, classesOf([date]), partial ? ["history.partial_records"] : [], day.trades.trades.length > 0, []);
    Object.assign(day.trades, meta, { total_records: day.trades.trades.length, verified_trades: day.trades.trades.length - partial, partial_records: partial, undated_records: undated });
    if (partial > 0 && !day.unknown_fields.includes("history.partial_records")) day.unknown_fields.push("history.partial_records");
  }

  function window(query: HistoryQuery): { range: HistoryRange; from: string; to: string; dates: string[] } {
    const aliases: Record<string, HistoryRange> = { "": "all", "1w": "7d", "1month": "1m", "3month": "3m" };
    const requested = query.range.trim().toLowerCase();
    const range = (aliases[requested] ?? requested) as HistoryRange;
    const span = (from: string, to: string) => ({ range, from, to, dates: from && to && from <= to ? calendarDates(from, to) : [] });
    if (range === "all") return span(observed[0] ?? "", observed[observed.length - 1] ?? "");
    if (range === "custom") {
      if (!validDate(query.from) || !validDate(query.to) || query.from > query.to) throw new InvalidHistoryRequest("custom range");
      return span(query.from, query.to);
    }
    const from = ({ today, "7d": addDays(today, -6), "1m": addDays(monthsBefore(today, 1), 1), "3m": addDays(monthsBefore(today, 3), 1), ytd: today.slice(0, 4) + "-01-01" } as Record<string, string>)[range];
    if (!from) throw new InvalidHistoryRequest("range");
    return span(from, today);
  }

  const matches = (row: HistoricalTrade, query: HistoryQuery) => !query.strategyID || row.strategy_id === query.strategyID;
  const page = <T,>(items: T[], query: HistoryQuery) => {
    const limit = Math.min(query.limit && query.limit > 0 ? query.limit : 100, 500);
    const offset = Math.min(Math.max(query.offset ?? 0, 0), items.length);
    return items.slice(offset, offset + limit);
  };

  const world: World = {
    day: (date) => byDate.get(date)?.day ?? emptyDay(date, options.latestReview, isTradingDate(date) ? classOf(date) : null,
      historyMeta("custom", date, date, classesOf([date]), [], false, [])),

    performance(query) {
      const span = window(query);
      const classes = classesOf(span.dates);
      const windowRows = rows.filter(row => inWindow(row, span) && matches(row, query));
      const exits = new Map<string, HistoricalTrade[]>();
      let nonPortfolio = 0, preLedger = 0;
      for (const row of windowRows) {
        if (!isPortfolio(row)) { if (row.trading_date < ledgerStart) preLedger++; else nonPortfolio++; continue; }
        if (row.lifecycle === "closed" && row.completeness === "complete") exits.set(row.trading_date, [...(exits.get(row.trading_date) ?? []), row]);
      }
      const points: PerformancePoint[] = [];
      const observations = { observed_days: 0, completed_days: 0, failed_days: 0, cash_days: 0, known_pnl_days: 0 };
      let cascading = false, cumulative = 0, knownThrough: string | null = null, firstUnknown: string | null = null;
      for (const day of classes) {
        if (day.evidence === "unknown" && !cascading) { cascading = true; firstUnknown = day.date; }
        const point: PerformancePoint = { trading_date: day.date, data_status: pointStatus(day, cascading), day_evidence: day.evidence, unknown_reason: day.reason,
          realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_net_realized_pnl_twd: null, verified_trades: null, partial_records: null };
        if (known(day)) {
          const trips = exits.get(day.date) ?? [];
          const realized = trips.reduce((sum, row) => sum + (row.realized_pnl_twd ?? 0), 0);
          const fees = trips.reduce((sum, row) => sum + (row.fee_twd ?? 0), 0);
          Object.assign(point, { realized_pnl_twd: realized, fees_twd: fees, net_realized_pnl_twd: realized - fees, verified_trades: trips.length, partial_records: 0 });
          if (!cascading) { cumulative += realized - fees; point.cumulative_net_realized_pnl_twd = cumulative; knownThrough = day.date; }
          observations.known_pnl_days++;
        }
        const record = byDate.get(day.date);
        if (record) {
          observations.observed_days++;
          if (record.completed) observations.completed_days++;
          else if (record.failed) observations.failed_days++;
          if (record.cash) observations.cash_days++;
        }
        points.push(point);
      }
      const prefix = knownThrough === null ? [] : [...exits.entries()].filter(([date]) => date <= knownThrough!).flatMap(([, trips]) => trips);
      const partialRecords = windowRows.filter(row => isPortfolio(row) && row.completeness !== "complete").length;
      const metrics = performanceMetrics(points, prefix, partialRecords, knownThrough !== null);
      Object.assign(metrics, { known_through_trading_date: knownThrough, first_unknown_trading_date: firstUnknown, non_portfolio_trades_excluded: nonPortfolio, pre_ledger_trades_excluded: preLedger });
      const position: PositionView | undefined = span.to === today ? byDate.get(today)?.day.position.position : undefined;
      if (position && position.contracts !== null && position.unrealized_pnl_twd !== null) metrics.current_unrealized_pnl_twd = position.unrealized_pnl_twd;
      const unknown = ["performance.account_equity_twd", "performance.return_pct", "performance.sharpe", "performance.max_drawdown_twd",
        ...(["realized_pnl_twd", "fees_twd", "net_realized_pnl_twd", "current_unrealized_pnl_twd", "win_rate", "profit_factor", "average_win_twd", "average_loss_twd", "realized_drawdown_twd"] as const)
          .filter(key => metrics[key] === null).map(key => "performance." + key), ...(firstUnknown ? ["performance.after_first_unknown_trading_date"] : [])];
      const preLedgerEvidence = classes.some(day => day.evidence === "pre_ledger" && day.hasEvidence);
      const reasons = [...(preLedgerEvidence || preLedger ? ["performance.pre_ledger_trades_excluded"] : []), ...(nonPortfolio ? ["performance.non_portfolio_trades_excluded"] : [])];
      return { ...historyMeta(span.range, span.from, span.to, classes, reasons, windowRows.length > 0, unknown), metrics, daily: points, observations };
    },

    trades(query) {
      const span = window(query);
      const filtered = rows.filter(row => inWindow(row, span) && matches(row, query));
      const visible = page(filtered, query);
      const partial = filtered.filter(row => row.completeness !== "complete").length;
      const meta = historyMeta(span.range, span.from, span.to, classesOf(span.dates), partial ? ["history.partial_records"] : [], filtered.length > 0, visible.flatMap(row => row.unknown_fields));
      const counted = span.dates.length > 0 && meta.data_status !== "empty";
      return { ...meta, trades: visible, total_records: counted ? filtered.length : null, verified_trades: counted ? filtered.length - partial : null, partial_records: counted ? partial : null, undated_records: undated };
    },

    strategies(query) {
      const span = window(query);
      const windowRows = rows.filter(row => inWindow(row, span) && matches(row, query));
      const groups = new Map<string, { id: string; version: string | null; usage: number; lastUsedAt: string | null; trades: HistoricalTrade[] }>();
      const group = (id: string, version: string | null) => {
        const key = id + "\u0000" + (version ?? "");
        if (!groups.has(key)) groups.set(key, { id, version, usage: 0, lastUsedAt: null, trades: [] });
        return groups.get(key)!;
      };
      for (const date of span.dates) for (const cycle of byDate.get(date)?.cycles ?? []) {
        if (query.strategyID && cycle.strategy_id !== query.strategyID) continue;
        const entry = group(cycle.strategy_id, cycle.strategy_version);
        entry.usage++;
        if (!entry.lastUsedAt || cycle.at > entry.lastUsedAt) entry.lastUsedAt = cycle.at;
      }
      let unknownStrategy = 0;
      for (const row of windowRows) {
        if (row.strategy_id === null) { unknownStrategy++; continue; }
        const entry = group(row.strategy_id, row.strategy_version);
        entry.trades.push(row);
        const at = row.exit_at ?? row.entry_at;
        if (at && (!entry.lastUsedAt || Date.parse(at) > Date.parse(entry.lastUsedAt))) entry.lastUsedAt = at;
      }
      const strategies: StrategyPerformance[] = [...groups.entries()].sort(([left], [right]) => (left < right ? -1 : 1)).map(([, entry]) => strategyPerformance(entry));
      const partialRows = windowRows.some(row => row.completeness !== "complete") || unknownStrategy > 0;
      const meta = historyMeta(span.range, span.from, span.to, classesOf(span.dates), partialRows ? ["history.partial_records"] : [], windowRows.length > 0 || groups.size > 0,
        ["strategies.account_equity_twd", "strategies.formal_drawdown_twd", ...(unknownStrategy ? ["strategies.unknown_strategy"] : [])]);
      return { ...meta, strategies, unknown_strategy_records: meta.data_status === "empty" ? null : unknownStrategy, undated_records: undated, library: options.library,
        research: { status: "available", total_records: options.trials.length, trials: options.trials } };
    },

    operations(query) {
      const span = window(query);
      const events: HistoricalOperation[] = span.dates.flatMap(date => (byDate.get(date)?.day.timeline.events ?? []).map(event => ({
        id: event.id, trading_date: date, cycle_id: event.cycle_id, stage: event.stage,
        ...(event.original_stage ? { original_stage: event.original_stage } : {}), status: event.status, human_status: humanStatus(event.status),
        ...(event.error_code ? { error_code: event.error_code } : {}), at: event.at, source: event.source,
      })));
      events.sort((left, right) => Date.parse(right.at) - Date.parse(left.at) || (right.id > left.id ? 1 : right.id < left.id ? -1 : 0));
      const meta = observedMeta(span.range, span.from, span.to, span.dates);
      return { ...meta, events: page(events, query), total_records: meta.data_status !== "empty" && span.dates.length > 0 ? events.length : null };
    },

    session(date, session) {
      const evidence = byDate.get(date)?.sessions[session] ?? notObserved(date, session, options.now);
      // The Dashboard never has a fresh Host snapshot, so a full cycle is never claimed.
      return { evidence, outcome: "unknown", schedule_state: "unknown", services_completed: false, account_reconciled: false, full_cycle_completed: false,
        unknowns: byDate.has(date) ? ["fresh_host_snapshot"] : ["review_binding"], transaction_authority: false, live_effect: "none" };
    },

    // The Phase 2a routes (portfolio.ts); the status clock is the preview's trading day.
    positions: () => {
      const response = previewPositions(byDate.get(today)?.day, rows, options.now);
      return overrides.positions ? overrides.positions(response) : response;
    },
    // The ledger's equity series, whatever the day classes, priced at the end by the
    // account snapshot the positions route reads; a closed day has its day marker row.
    equity: (query, maxPoints) => {
      const response = previewEquity(previewLedgerSeries(rows, ledgerStart, closedDays, world.positions(), today), world.performance(query), options.now, maxPoints, ledgerStart);
      return overrides.equity ? overrides.equity(response, query) : response;
    },
    status: () => {
      const opened = rows.some(row => isPortfolio(row) && row.entry_trading_date === today);
      const response = previewStatus(today, options.now, opened);
      return overrides.status ? overrides.status(response) : response;
    },
    logs: (limit, before, tradingDate) => {
      const response = previewLogs(world.operations({ range: "all", limit: 500 }), options.now, limit, before, tradingDate);
      return overrides.logs ? overrides.logs(response, limit, before, tradingDate) : response;
    },
  };
  return world;
}

function notObserved(date: string, session: Session, now: string): SessionEvidence {
  const window = sessionWindow(date, session);
  return { trading_date: date, session, observed_at: now, open_at: iso(window.open), close_at: iso(window.close), selection_action: "not_observed",
    cash_category: "unknown", decision_reason: "not_observed", entry_fill_count: 0, exit_fill_count: 0, session_closed: window.close <= Date.parse(now) };
}

function humanStatus(status: string): string {
  const value = status.toLowerCase();
  if (["succeeded", "success", "completed"].includes(value)) return "已完成";
  if (["failed", "error"].includes(value)) return "執行失敗";
  if (value === "skipped") return "已略過";
  if (["started", "running"].includes(value)) return "進行中";
  return "狀態未知";
}

const netOf = (row: HistoricalTrade) => (row.realized_pnl_twd === null || row.fee_twd === null ? null : row.realized_pnl_twd - row.fee_twd);

// history.go knownPrefixMetrics and realizedDrawdownFromPoints: the metrics of the known
// prefix of a window (no metric without a known day).
function performanceMetrics(points: PerformancePoint[], trades: HistoricalTrade[], partial: number, anyKnown: boolean): PerformanceMetrics {
  const metrics: PerformanceMetrics = { realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_realized_pnl_twd: null, cumulative_fees_twd: null,
    cumulative_net_realized_pnl_twd: null, current_unrealized_pnl_twd: null, total_trades: null, verified_trades: null, partial_records: null, winning_trades: null,
    losing_trades: null, flat_trades: null, win_rate: null, profit_factor: null, average_win_twd: null, average_loss_twd: null, realized_drawdown_twd: null, max_realized_drawdown_twd: null,
    known_through_trading_date: null, first_unknown_trading_date: null, non_portfolio_trades_excluded: null, pre_ledger_trades_excluded: null };
  if (!anyKnown) return metrics;
  const verified = trades.length;
  const realized = trades.reduce((sum, row) => sum + (row.realized_pnl_twd ?? 0), 0);
  const fees = trades.reduce((sum, row) => sum + (row.fee_twd ?? 0), 0);
  const nets = trades.map(netOf).filter((value): value is number => value !== null);
  const wins = nets.filter(value => value > 0);
  const losses = nets.filter(value => value < 0);
  Object.assign(metrics, { total_trades: verified, verified_trades: verified, partial_records: partial, winning_trades: wins.length, losing_trades: losses.length, flat_trades: nets.length - wins.length - losses.length });
  Object.assign(metrics, { realized_pnl_twd: realized, fees_twd: fees, net_realized_pnl_twd: realized - fees, cumulative_realized_pnl_twd: realized, cumulative_fees_twd: fees, cumulative_net_realized_pnl_twd: realized - fees });
  const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
  if (verified > 0) {
    metrics.win_rate = wins.length / verified;
    if (losses.length) metrics.profit_factor = sum(wins) / -sum(losses);
    if (wins.length) metrics.average_win_twd = sum(wins) / wins.length;
    if (losses.length) metrics.average_loss_twd = sum(losses) / losses.length;
  }
  let highWater = 0, current = 0, deepest = 0, known = false;
  for (const point of points) {
    if (point.cumulative_net_realized_pnl_twd === null) continue;
    known = true;
    current = point.cumulative_net_realized_pnl_twd;
    highWater = Math.max(highWater, current);
    deepest = Math.max(deepest, highWater - current);
  }
  if (known) Object.assign(metrics, { realized_drawdown_twd: highWater - current, max_realized_drawdown_twd: deepest });
  return metrics;
}

function strategyPerformance(entry: { id: string; version: string | null; usage: number; lastUsedAt: string | null; trades: HistoricalTrade[] }): StrategyPerformance {
  const complete = entry.trades.filter(row => row.completeness === "complete");
  const dates = [...new Set(entry.trades.map(row => row.trading_date))].sort();
  const trend = dates.map(date => {
    const day = complete.filter(row => row.trading_date === date);
    return { trading_date: date, verified_trades: day.length, realized_pnl_twd: day.length ? day.reduce((sum, row) => sum + (row.realized_pnl_twd ?? 0), 0) : null };
  });
  const result: StrategyPerformance = { strategy_id: entry.id, strategy_version: entry.version, usage_count: entry.usage, verified_trades: complete.length,
    partial_records: entry.trades.length - complete.length, realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, win_rate: null, profit_factor: null,
    max_realized_drawdown_twd: null, last_used_at: entry.lastUsedAt, trend };
  if (!complete.length) return result;
  const realized = complete.reduce((sum, row) => sum + (row.realized_pnl_twd ?? 0), 0);
  const fees = complete.reduce((sum, row) => sum + (row.fee_twd ?? 0), 0);
  const nets = complete.map(row => netOf(row) ?? 0);
  const grossWins = nets.filter(value => value > 0).reduce((sum, value) => sum + value, 0);
  const grossLosses = -nets.filter(value => value < 0).reduce((sum, value) => sum + value, 0);
  let highWater = 0, cumulative = 0, deepest = 0;
  for (const row of [...complete].sort((left, right) => (left.trading_date < right.trading_date ? -1 : left.trading_date > right.trading_date ? 1 : 0))) {
    cumulative += row.realized_pnl_twd ?? 0;
    highWater = Math.max(highWater, cumulative);
    deepest = Math.max(deepest, highWater - cumulative);
  }
  return { ...result, realized_pnl_twd: realized, fees_twd: fees, net_realized_pnl_twd: realized - fees, win_rate: nets.filter(value => value > 0).length / complete.length,
    profit_factor: grossLosses > 0 ? grossWins / grossLosses : null, max_realized_drawdown_twd: deepest };
}

// A date with no saved evidence (weekend, holiday, before Paper, or no record): everything unknown.
function emptyDay(date: string, latestReview: DailyResearchReview | null, dayClass: DayClass | null, tradesMeta: HistoryMeta): HistoricalDayResponse {
  const meta = { schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper" as const, trading_date: date, evidence_as_of: null, integrity: previewIntegrity };
  const position: PositionView = { product: null, contract: null, direction: null, contracts: null, entry_price_twd: null, current_price_twd: null,
    unrealized_pnl_twd: null, stop_price_twd: null, as_of: null, mark_reason: null, mark_captured_at: null, mark_basis: null, verified: false, source: "unknown" };
  const system = { status: "warning" as const, reasons: ["position_observation_unavailable", "pnl_observation_unavailable"] };
  const pnlUnknown = ["pnl.today_realized_pnl_twd", "pnl.today_fees_twd", "pnl.current_unrealized_pnl_twd"];
  const sessionUnknown = ["position.contracts", "session.state", "session.strategy", "session.eod_flat_at", "session.price_series"];
  return {
    ...meta, unknown_fields: ["position.contracts", ...pnlUnknown, ...sessionUnknown.slice(1), "history.day"],
    data_status: dayClass ? pointStatus(dayClass, false) : "empty", data_message: dayClass ? dayMessage(dayClass) : "非交易日", review: null, latest_review: latestReview,
    today: { ...meta, unknown_fields: ["position.contracts"], status: null, status_source: "unknown", selection: null, position, system_status: system,
      execution: { message: "尚無完整執行結果", failed_stage: null, error_code: null, as_of: null }, advice: null },
    position: { ...meta, unknown_fields: ["position.contracts"], position },
    pnl: { ...meta, unknown_fields: pnlUnknown, today_realized_pnl_twd: null, cumulative_realized_pnl_twd: null, today_fees_twd: null, cumulative_fees_twd: null,
      today_net_pnl_twd: null, cumulative_pnl_twd: null, current_unrealized_pnl_twd: null, as_of: null, evidence_status: "unavailable",
      evidence_message: "尚未取得可核對的損益 Evidence", source: "unknown" },
    trades: { ...tradesMeta, trades: [], total_records: null, verified_trades: null, partial_records: null, undated_records: null },
    timeline: { ...meta, unknown_fields: [], expected_stages: [...expectedStages], missing_stages: [...expectedStages], events: [] },
    system_status: { ...meta, unknown_fields: [], ...system },
    session: { state: null, strategy: null, position, today_realized_pnl_twd: null, today_fees_twd: null, holding_since: null, eod_flat_at: null,
      next_expected_action: null, distance_to_stop_points: null,
      risk: { status: "unknown", position_contracts: null, maximum_contracts: null, maximum_planned_loss_twd: null, stop_active: null, daily_loss_within_limit: null,
        eod_flat_armed: null, broker_connected: null, as_of: null },
      orders: [], price_series: [], timeline: [], unknown_fields: sessionUnknown },
  };
}
