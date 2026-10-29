import type { HistoricalPerformanceResponse, HistoricalTrade, HistoricalTradesResponse, PerformancePoint } from "../types";

// Pure aggregation of the performance days and trades for the performance and
// strategies pages, by the Owner day rules (workspace/decisions/2026-10-20-dashboard-
// performance-day-rules.md): only proven days carry a value, a period with an unknown
// day is wholly unknown, and from the first unknown day on the values are partial.
// No DOM access, so the tests import it directly.

export type Period = "day" | "week" | "month";
export type DayKind = "known" | "unknown" | "in_progress" | "pre_ledger" | "skip";

export function dayKind(point: PerformancePoint): DayKind {
  switch (point.day_evidence) {
    case "closed":
    case "idle_flat":
    case "proven_without_marker":
      // A proven day always has its net; without one it is not proven.
      return point.net_realized_pnl_twd !== null ? "known" : "unknown";
    case "in_progress":
      return "in_progress";
    case "pre_ledger":
      return point.data_status !== "empty" ? "pre_ledger" : "skip";
    case "future":
      return "skip";
    default:
      return "unknown";
  }
}

/**
 * A known day after the first unknown day (Owner rule: 績效從那天起標「部分」). A known
 * day the server marks partial is one too, also without the window's first unknown date.
 */
export function afterFirstUnknown(point: PerformancePoint, firstUnknown: string | null): boolean {
  if (dayKind(point) !== "known") return false;
  return (firstUnknown !== null && point.trading_date > firstUnknown) || point.data_status === "partial";
}

const dayMilliseconds = 86_400_000;
const dateValue = (date: string) => Date.parse(date + "T00:00:00Z");
const dateText = (value: number) => new Date(value).toISOString().slice(0, 10);

/** The Monday of a trading date's week, by UTC date arithmetic on "YYYY-MM-DD". */
export function weekStart(tradingDate: string): string {
  const value = dateValue(tradingDate);
  return dateText(value - ((new Date(value).getUTCDay() + 6) % 7) * dayMilliseconds);
}

export function bucketKey(period: Period, tradingDate: string): string {
  return period === "day" ? tradingDate : period === "week" ? weekStart(tradingDate) : tradingDate.slice(0, 7);
}

// The calendar span a bucket stands for: the day, Monday–Friday, or the whole month.
function periodSpan(period: Period, key: string): { periodFrom: string; periodTo: string } {
  if (period === "day") return { periodFrom: key, periodTo: key };
  if (period === "week") return { periodFrom: key, periodTo: dateText(dateValue(key) + 4 * dayMilliseconds) };
  const [year, month] = key.split("-").map(Number);
  return { periodFrom: key + "-01", periodTo: dateText(Date.UTC(year, month, 0)) };
}

export type BucketStatus = "complete" | "partial" | "unknown" | "in_progress" | "pre_ledger";
export type PartialReason = "in_progress" | "pre_ledger" | "after_first_unknown" | "window_edge" | "not_ended";
/** metrics.first_unknown_trading_date, requested_from and requested_to of the performance read. */
export interface BucketContext { firstUnknown: string | null; from: string; to: string }
export interface PnlBucket {
  key: string;
  period: Period;
  /** The first and last included trading_date. */
  from: string;
  to: string;
  /** Monday–Friday, or the month's first and last calendar day. */
  periodFrom: string;
  periodTo: string;
  status: BucketStatus;
  partialReasons: PartialReason[];
  /** The sum over the known days; null unless complete or partial. */
  netPnlTwd: number | null;
  verifiedTrades: number | null;
  knownDays: number;
  unknownDays: number;
  inProgressDays: number;
  preLedgerDays: number;
  /** Trading days still to come inside the window (a custom range ending after today). */
  futureDays: number;
  afterUnknownDays: number;
  /** Distinct unknown_reason codes, in date order. */
  unknownReasons: string[];
}

export function pnlBuckets(daily: PerformancePoint[], period: Period, context: BucketContext): PnlBucket[] {
  const buckets = new Map<string, PnlBucket & { net: number; trades: number | null }>();
  const ordered = [...daily].sort((left, right) => (left.trading_date < right.trading_date ? -1 : left.trading_date > right.trading_date ? 1 : 0));
  for (const point of ordered) {
    const kind = dayKind(point);
    const key = bucketKey(period, point.trading_date);
    let bucket = buckets.get(key);
    // A day still to come opens no bucket, but a week or month it falls in has not ended
    // (on the current day the end-of-day marker can close it before the cycle turns).
    if (point.day_evidence === "future" && bucket) bucket.futureDays++;
    if (kind === "skip") continue;
    if (!bucket) {
      bucket = { key, period, from: point.trading_date, to: point.trading_date, ...periodSpan(period, key), status: "complete", partialReasons: [], netPnlTwd: null, verifiedTrades: null,
        knownDays: 0, unknownDays: 0, inProgressDays: 0, preLedgerDays: 0, futureDays: 0, afterUnknownDays: 0, unknownReasons: [], net: 0, trades: 0 };
      buckets.set(key, bucket);
    }
    bucket.to = point.trading_date;
    if (kind === "known") {
      bucket.knownDays++;
      bucket.net += point.net_realized_pnl_twd!;
      bucket.trades = bucket.trades === null || point.verified_trades === null ? null : bucket.trades + point.verified_trades;
      if (afterFirstUnknown(point, context.firstUnknown)) bucket.afterUnknownDays++;
    } else if (kind === "unknown") {
      bucket.unknownDays++;
      const reason = point.unknown_reason ?? "unknown_reason";
      if (!bucket.unknownReasons.includes(reason)) bucket.unknownReasons.push(reason);
    } else if (kind === "in_progress") bucket.inProgressDays++;
    else bucket.preLedgerDays++;
  }
  return [...buckets.values()].map(({ net, trades, ...bucket }): PnlBucket => {
    if (bucket.unknownDays > 0) return { ...bucket, status: "unknown" };
    if (bucket.knownDays === 0) return { ...bucket, status: bucket.inProgressDays > 0 ? "in_progress" : "pre_ledger" };
    const reasons: PartialReason[] = [];
    if (bucket.inProgressDays > 0) reasons.push("in_progress");
    if (bucket.preLedgerDays > 0) reasons.push("pre_ledger");
    if (bucket.afterUnknownDays > 0) reasons.push("after_first_unknown");
    if (period !== "day" && (bucket.periodFrom < context.from || bucket.periodTo > context.to)) reasons.push("window_edge");
    if (bucket.futureDays > 0) reasons.push("not_ended");
    return { ...bucket, status: reasons.length ? "partial" : "complete", partialReasons: reasons, netPnlTwd: net, verifiedTrades: trades };
  });
}

export type TradeExclusion = "not_portfolio" | "open" | "partial" | "no_net" | "day_not_known" | "after_first_unknown";
export interface TradeSelection {
  /** Newest first, as served. */
  counted: HistoricalTrade[];
  /** The rows left out, each with the first rule it fails (served order). */
  excludedTrades: Array<{ trade: HistoricalTrade; reason: TradeExclusion }>;
  excluded: Record<TradeExclusion, number>;
  /** metrics.known_through_trading_date */
  knownThrough: string | null;
  firstUnknown: string | null;
  loaded: number;
  total: number | null;
  /** total !== null && total > loaded */
  capped: boolean;
}

const noExclusions = (): Record<TradeExclusion, number> => ({ not_portfolio: 0, open: 0, partial: 0, no_net: 0, day_not_known: 0, after_first_unknown: 0 });

/**
 * The closed model-ledger trips left out whose result the figures therefore miss: an
 * incomplete record or net, or an exit on a day that is not a proven day of the known
 * prefix (an unknown or in-progress day, the first unknown day itself, or after it).
 * An open trip has no result yet, and old Paper and other-program rows are never counted.
 */
export const uncountedResults = (excluded: Record<TradeExclusion, number>): number =>
  excluded.partial + excluded.no_net + excluded.day_not_known + excluded.after_first_unknown;

/**
 * The trades the performance metrics count (history.go knownPrefixMetrics): closed,
 * complete Portfolio round trips exiting on a known day up to known_through_trading_date.
 * Each other row names the first rule it fails, in this order.
 */
export function countedTrades(trades: HistoricalTradesResponse, performance: HistoricalPerformanceResponse): TradeSelection {
  const days = new Map(performance.daily.map(point => [point.trading_date, point]));
  const knownThrough = performance.metrics.known_through_trading_date;
  const exclusion = (row: HistoricalTrade): TradeExclusion | null => {
    if (row.source !== "portfolio_ledger") return "not_portfolio";
    if (row.lifecycle !== "closed") return "open";
    if (row.completeness !== "complete") return "partial";
    if (row.net_pnl_twd === null) return "no_net";
    const day = row.exit_trading_date === null ? undefined : days.get(row.exit_trading_date);
    if (!day || dayKind(day) !== "known") return "day_not_known";
    if (knownThrough === null || row.exit_trading_date! > knownThrough) return "after_first_unknown";
    return null;
  };
  const selection: TradeSelection = { counted: [], excludedTrades: [], excluded: noExclusions(), knownThrough, firstUnknown: performance.metrics.first_unknown_trading_date,
    loaded: trades.trades.length, total: trades.total_records, capped: trades.total_records !== null && trades.total_records > trades.trades.length };
  for (const trade of trades.trades) {
    const reason = exclusion(trade);
    if (reason === null) selection.counted.push(trade);
    else {
      selection.excluded[reason]++;
      selection.excludedTrades.push({ trade, reason });
    }
  }
  return selection;
}

export interface HistogramBin { from: number; to: number; count: number; kind: "loss" | "flat" | "profit" }

/** A fixed TWD bin width: the smallest {1, 2, 5}×10^k of at least span/12, and at least 100. */
export function binWidth(values: number[]): number {
  const finite = values.filter(Number.isFinite);
  const span = Math.max(0, ...finite) - Math.min(0, ...finite);
  for (let scale = 100; ; scale *= 10) {
    for (const step of [1, 2, 5]) if (step * scale >= span / 12) return step * scale;
  }
}

/**
 * Contiguous bins anchored at 0 from the lowest to the highest occupied one, so no bin
 * straddles 0; a value of exactly 0 has its own flat bin, emitted only when one exists.
 * An empty bin in between counts 0 (a true count among the given values).
 */
export function histogramBins(values: number[]): HistogramBin[] {
  const finite = values.filter(Number.isFinite);
  if (!finite.length) return [];
  const width = binWidth(finite);
  // Positions: loss bin i (from −i·width) at −i, the flat bin at 0, profit bin j (from j·width) at j + 1.
  const counts = new Map<number, number>();
  for (const value of finite) {
    const position = value < 0 ? -Math.ceil(-value / width) : value === 0 ? 0 : Math.floor(value / width) + 1;
    counts.set(position, (counts.get(position) ?? 0) + 1);
  }
  const positions = [...counts.keys()];
  const bins: HistogramBin[] = [];
  for (let position = Math.min(...positions); position <= Math.max(...positions); position++) {
    const count = counts.get(position) ?? 0;
    if (position < 0) bins.push({ from: position * width, to: (position + 1) * width, count, kind: "loss" });
    else if (position === 0) { if (count > 0) bins.push({ from: 0, to: 0, count, kind: "flat" }); }
    else bins.push({ from: (position - 1) * width, to: position * width, count, kind: "profit" });
  }
  return bins;
}

const twd = new Intl.NumberFormat("zh-TW", { maximumFractionDigits: 0 });
const signedTWD = (value: number) => (value < 0 ? "−" + twd.format(-value) : value === 0 ? "0" : "+" + twd.format(value));

/** The bin's unique category label: "−1,000～−500", "= 0", "+0～+500". */
export function binLabel(bin: HistogramBin): string {
  if (bin.kind === "flat") return "= 0";
  if (bin.kind === "profit") return "+" + twd.format(bin.from) + "～+" + twd.format(bin.to);
  return signedTWD(bin.from) + "～" + signedTWD(bin.to);
}

/** The bin's range for the tooltip: "−1,000 ≤ 淨損益 < −500", "淨損益 = 0", "0 < 淨損益 < +500". */
export function binRange(bin: HistogramBin): string {
  if (bin.kind === "flat") return "淨損益 = 0";
  if (bin.kind === "profit" && bin.from === 0) return "0 < 淨損益 < " + signedTWD(bin.to);
  return signedTWD(bin.from) + " ≤ 淨損益 < " + signedTWD(bin.to);
}

export const strategyKey = (id: string | null, version: string | null) => (id ?? "unknown") + "@" + (version ?? "");
export interface StrategyStats {
  key: string;
  /** null when knownThrough is null: no proven prefix, so no count is 0. */
  trades: number | null;
  wins: number | null;
  losses: number | null;
  flats: number | null;
  netPnlTwd: number | null;
  winRate: number | null;
  profitFactor: number | null;
  averageWinTwd: number | null;
  averageLossTwd: number | null;
  maxRealizedDrawdownTwd: number | null;
  lastExitDate: string | null;
  /** The selection is capped, or this strategy has a closed trip the figures miss (uncountedResults). */
  partial: boolean;
  excluded: Record<TradeExclusion, number>;
}

/** Per strategy_id@strategy_version, from the counted trades (§3.5 of workspace/plans/2026-10-22-dashboard-phase-2b-design.md). */
export function strategyStats(selection: TradeSelection, performance: HistoricalPerformanceResponse): Map<string, StrategyStats> {
  const counted = new Map<string, HistoricalTrade[]>();
  const excluded = new Map<string, Record<TradeExclusion, number>>();
  for (const trade of selection.counted) {
    const key = strategyKey(trade.strategy_id, trade.strategy_version);
    counted.set(key, [...(counted.get(key) ?? []), trade]);
  }
  for (const { trade, reason } of selection.excludedTrades) {
    const key = strategyKey(trade.strategy_id, trade.strategy_version);
    const counts = excluded.get(key) ?? noExclusions();
    counts[reason]++;
    excluded.set(key, counts);
  }
  const knownThrough = selection.knownThrough;
  // The known days of the proven prefix, in order: a day without a strategy's trade adds 0.
  const prefixDays = knownThrough === null ? [] : performance.daily
    .filter(point => dayKind(point) === "known" && point.trading_date <= knownThrough)
    .map(point => point.trading_date).sort();
  const result = new Map<string, StrategyStats>();
  for (const key of new Set([...counted.keys(), ...excluded.keys()])) {
    const rows = counted.get(key) ?? [];
    const counts = excluded.get(key) ?? noExclusions();
    const stats: StrategyStats = { key, trades: null, wins: null, losses: null, flats: null, netPnlTwd: null, winRate: null, profitFactor: null, averageWinTwd: null, averageLossTwd: null,
      maxRealizedDrawdownTwd: null, lastExitDate: null, partial: selection.capped || uncountedResults(counts) > 0, excluded: counts };
    if (knownThrough !== null) {
      const nets = rows.map(row => row.net_pnl_twd!);
      const wins = nets.filter(value => value > 0);
      const losses = nets.filter(value => value < 0);
      const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
      Object.assign(stats, { trades: nets.length, wins: wins.length, losses: losses.length, flats: nets.length - wins.length - losses.length, netPnlTwd: sum(nets),
        winRate: nets.length ? wins.length / nets.length : null, profitFactor: losses.length ? sum(wins) / -sum(losses) : null,
        averageWinTwd: wins.length ? sum(wins) / wins.length : null, averageLossTwd: losses.length ? sum(losses) / losses.length : null });
      const byDay = new Map<string, number>();
      for (const row of rows) byDay.set(row.exit_trading_date!, (byDay.get(row.exit_trading_date!) ?? 0) + row.net_pnl_twd!);
      let peak = 0, running = 0, deepest = 0;
      for (const date of prefixDays) {
        running += byDay.get(date) ?? 0;
        peak = Math.max(peak, running);
        deepest = Math.max(deepest, peak - running);
      }
      stats.maxRealizedDrawdownTwd = deepest;
      stats.lastExitDate = rows.reduce<string | null>((latest, row) => (latest === null || row.exit_trading_date! > latest ? row.exit_trading_date : latest), null);
    }
    result.set(key, stats);
  }
  return result;
}

/** One strategy's counted net per proven day of the known prefix (0 on a day it did not exit a trade). */
export interface StrategyDailySeries {
  key: string;
  daily: number[];
  cumulative: number[];
}

/**
 * The strategies' daily and cumulative nets over the known prefix's proven days, from
 * the same counted trades as strategyStats, so each line ends at the strategy's net and
 * the lines add up to the account's known-prefix net. Days after the prefix are not
 * listed: they are unknown, never 0. Empty when there is no proven prefix.
 */
export function strategyDailySeries(selection: TradeSelection, performance: HistoricalPerformanceResponse, keys: string[]): { days: string[]; series: StrategyDailySeries[] } {
  const knownThrough = selection.knownThrough;
  if (knownThrough === null) return { days: [], series: [] };
  const days = performance.daily
    .filter(point => dayKind(point) === "known" && point.trading_date <= knownThrough)
    .map(point => point.trading_date).sort();
  const index = new Map(days.map((day, position) => [day, position]));
  const series = keys.map(key => ({ key, daily: days.map(() => 0), cumulative: days.map(() => 0) }));
  const byKey = new Map(series.map(item => [item.key, item]));
  for (const trade of selection.counted) {
    const item = byKey.get(strategyKey(trade.strategy_id, trade.strategy_version));
    const position = index.get(trade.exit_trading_date!);
    if (item && position !== undefined) item.daily[position] += trade.net_pnl_twd!;
  }
  for (const item of series) {
    let running = 0;
    item.cumulative = item.daily.map(value => (running += value));
  }
  return { days, series };
}
