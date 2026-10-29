import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterFirstUnknown, binLabel, binRange, binWidth, bucketKey, countedTrades, dayKind, histogramBins, pnlBuckets, strategyDailySeries, strategyKey, strategyStats, weekStart, type BucketContext } from "../src/charts/aggregate";
import { recordedDays } from "../src/charts/options/pnl-trend";
import { assertHistoricalPerformanceResponse, assertHistoricalTradesResponse } from "../src/contract";
import { codeLabel, dataStatusLabel, dayEvidenceLabel, dayEvidenceNote, formatDigest, formatDuration, formatPercent, formatPercentValue, formatTime, laneLabel } from "../src/format";
import { markReasonText, markTimeNote, type MarkBasis } from "../src/mark-reason";
import type { APIDataStatus, DayEvidence, HistoricalPerformanceResponse, HistoricalTrade, HistoricalTradesResponse, LogRow, LogsResponse, PerformancePoint, StatusCommand, StatusResponse } from "../src/types";
import { joinLogPages, joinOlderPage, noLogJoin } from "../src/workspace/log-pages";
import { apiStatus } from "../src/workspace/page-primitives";
import { tradeChartEmpty } from "../src/workspace/pages/performance-page";
import { paperView, strategyEntries, strategyFigures } from "../src/workspace/pages/strategies-page";
import { pickRuntimeCommand, runtimeSummary } from "../src/workspace/runtime-status";
import type { StrategiesData } from "../src/workspace/use-dashboard-data";
import { random } from "../preview/market";
import { scenarioWorld } from "../preview/scenarios";
import { expect, test } from "./support";

// The pure aggregation behind the performance and strategies pages, the Logs paging, the
// Runtime summary and the shared formatters: no page is opened.

// The Go server's /history/performance?range=all and /history/trades?range=all&limit=500
// on a ledger fixture (internal/dashboard/client_aggregate_golden_test.go).
const goHistory = JSON.parse(readFileSync(fileURLToPath(new URL("./fixtures/go-history.json", import.meta.url)), "utf8")) as { performance: HistoricalPerformanceResponse; trades: HistoricalTradesResponse };

const statusOf = (evidence: DayEvidence): PerformancePoint["data_status"] =>
  evidence === "in_progress" ? "partial" : evidence === "unknown" ? "unknown" : evidence === "pre_ledger" ? "unavailable" : evidence === "future" ? "empty" : "complete";
const point = (trading_date: string, day_evidence: DayEvidence, net: number | null = null, extra: Partial<PerformancePoint> = {}): PerformancePoint => ({
  trading_date, day_evidence, data_status: statusOf(day_evidence), unknown_reason: day_evidence === "unknown" ? "day_not_closed" : null, realized_pnl_twd: net, fees_twd: net === null ? null : 0,
  net_realized_pnl_twd: net, cumulative_net_realized_pnl_twd: null, verified_trades: net === null ? null : net === 0 ? 0 : 1, partial_records: null, ...extra,
});
const context = (from: string, to: string, firstUnknown: string | null = null): BucketContext => ({ firstUnknown, from, to });

test("dayKind classifies every day class, a pre-ledger day by its evidence, and a known day after the cascade", () => {
  expect(dayKind(point("2026-08-03", "closed", 340))).toBe("known");
  expect(dayKind(point("2026-08-04", "idle_flat", 0))).toBe("known");
  expect(dayKind(point("2026-08-05", "proven_without_marker", -360))).toBe("known");
  expect(dayKind(point("2026-08-06", "in_progress"))).toBe("in_progress");
  expect(dayKind(point("2026-08-07", "unknown"))).toBe("unknown");
  expect(dayKind(point("2026-07-06", "pre_ledger"))).toBe("pre_ledger");
  expect(dayKind(point("2026-07-07", "pre_ledger", null, { data_status: "empty" }))).toBe("skip");
  expect(dayKind(point("2026-08-31", "future"))).toBe("skip");
  // A proven day without its net is not proven.
  expect(dayKind(point("2026-08-10", "closed", null))).toBe("unknown");
  const cascaded = point("2026-08-14", "closed", 200, { data_status: "partial" });
  expect([dayKind(cascaded), afterFirstUnknown(cascaded, "2026-08-12")]).toEqual(["known", true]);
  expect(afterFirstUnknown(point("2026-08-11", "closed", 200), "2026-08-12")).toBe(false);
  expect(afterFirstUnknown(point("2026-08-13", "unknown"), "2026-08-12")).toBe(false);
  expect(afterFirstUnknown(point("2026-08-13", "closed", 100), null)).toBe(false);
});

test("weeks start on Monday by date arithmetic, also across New Year, and months are calendar months", () => {
  expect(weekStart("2026-08-24")).toBe("2026-08-24");
  expect(weekStart("2026-08-28")).toBe("2026-08-24");
  expect(weekStart("2026-12-31")).toBe("2026-12-28");
  expect(weekStart("2027-01-01")).toBe("2026-12-28");
  expect(bucketKey("week", "2026-08-26")).toBe("2026-08-24");
  expect(bucketKey("month", "2026-08-26")).toBe("2026-08");
  expect(bucketKey("month", "2026-12-31")).toBe("2026-12");
  expect(bucketKey("day", "2026-08-26")).toBe("2026-08-26");
});

test("a bucket with an unknown day is wholly unknown and lists its reasons", () => {
  const daily = [point("2026-08-03", "closed", 100), point("2026-08-04", "unknown"), point("2026-08-05", "unknown", null, { unknown_reason: "non_portfolio_trading_evidence" }),
    point("2026-08-06", "unknown"), point("2026-08-07", "closed", 50, { data_status: "partial" })];
  const [week] = pnlBuckets(daily, "week", context("2026-08-03", "2026-08-07", "2026-08-04"));
  expect(week).toMatchObject({ key: "2026-08-03", status: "unknown", netPnlTwd: null, verifiedTrades: null, unknownDays: 3, knownDays: 2,
    unknownReasons: ["day_not_closed", "non_portfolio_trading_evidence"], partialReasons: [] });
});

test("an in-progress day, pre-ledger days, the days after the first unknown one and the window edges make a bucket partial; only proven days are summed", () => {
  // Known days and today in progress.
  const current = pnlBuckets([point("2026-08-24", "closed", 300), point("2026-08-25", "idle_flat", 0), point("2026-08-26", "in_progress"), point("2026-08-27", "future"), point("2026-08-28", "future")],
    "week", context("2026-08-03", "2026-08-28"));
  expect(current).toHaveLength(1);
  expect(current[0]).toMatchObject({ status: "partial", partialReasons: ["in_progress", "not_ended"], netPnlTwd: 300, verifiedTrades: 1, knownDays: 2, inProgressDays: 1, futureDays: 2, from: "2026-08-24", to: "2026-08-26" });
  // A new week holding only today.
  expect(pnlBuckets([point("2026-08-31", "in_progress"), point("2026-09-01", "future")], "week", context("2026-08-03", "2026-09-04"))[0])
    .toMatchObject({ status: "in_progress", netPnlTwd: null, verifiedTrades: null });
  // Pre-ledger days only.
  expect(pnlBuckets([point("2026-07-06", "pre_ledger"), point("2026-07-07", "pre_ledger"), point("2026-07-08", "pre_ledger", null, { data_status: "empty" })], "week", context("2026-07-06", "2026-07-10"))[0])
    .toMatchObject({ status: "pre_ledger", netPnlTwd: null, preLedgerDays: 2 });
  // Known days after the first unknown day.
  const after = pnlBuckets(["2026-08-17", "2026-08-18", "2026-08-19", "2026-08-20", "2026-08-21"].map(date => point(date, "closed", 100, { data_status: "partial" })), "week", context("2026-08-03", "2026-08-28", "2026-08-12"));
  expect(after[0]).toMatchObject({ status: "partial", partialReasons: ["after_first_unknown"], netPnlTwd: 500, afterUnknownDays: 5 });
  // A 7d window starting on a Wednesday, and a 1m window starting mid-month.
  const week = pnlBuckets(["2026-08-19", "2026-08-20", "2026-08-21", "2026-08-24", "2026-08-25"].map(date => point(date, "closed", 100)), "week", context("2026-08-19", "2026-08-25"));
  expect(week.map(bucket => [bucket.key, bucket.status, bucket.partialReasons])).toEqual([["2026-08-17", "partial", ["window_edge"]], ["2026-08-24", "partial", ["window_edge"]]]);
  const month = pnlBuckets([point("2026-07-27", "closed", 100), point("2026-07-31", "closed", 100), point("2026-08-03", "closed", 100)], "month", context("2026-07-27", "2026-08-26"));
  expect(month.map(bucket => [bucket.key, bucket.status, bucket.partialReasons, bucket.periodFrom, bucket.periodTo])).toEqual([
    ["2026-07", "partial", ["window_edge"], "2026-07-01", "2026-07-31"], ["2026-08", "partial", ["window_edge"], "2026-08-01", "2026-08-31"]]);
  // The day period has no window edge.
  expect(pnlBuckets([point("2026-08-19", "closed", 100)], "day", context("2026-08-19", "2026-08-25"))[0].status).toBe("complete");
});

test("a week or month with days still to come has not ended, also when today is already closed", () => {
  // Wednesday after the end-of-day marker, before the cycle turns: today is closed, Thursday and Friday are to come.
  const daily = [point("2026-10-19", "closed", 100), point("2026-10-20", "closed", 200), point("2026-10-21", "closed", -50), point("2026-10-22", "future"), point("2026-10-23", "future")];
  const summary = (bucket: ReturnType<typeof pnlBuckets>[number]) => [bucket.status, bucket.netPnlTwd, bucket.partialReasons, bucket.knownDays, bucket.futureDays, bucket.to];
  expect(pnlBuckets(daily, "week", context("2026-10-19", "2026-10-23")).map(summary)).toEqual([["partial", 250, ["not_ended"], 3, 2, "2026-10-21"]]);
  expect(pnlBuckets(daily, "month", context("2026-10-01", "2026-10-31")).map(summary)).toEqual([["partial", 250, ["not_ended"], 3, 2, "2026-10-21"]]);
  // A window ending today has no day to come: the window edge says it.
  expect(pnlBuckets(daily.slice(0, 3), "week", context("2026-10-19", "2026-10-21")).map(summary)).toEqual([["partial", 250, ["window_edge"], 3, 0, "2026-10-21"]]);
  // A day to come is no bar of its own, and a week holding only days to come is no bucket.
  expect(pnlBuckets(daily, "day", context("2026-10-19", "2026-10-23")).map(bucket => bucket.to)).toEqual(["2026-10-19", "2026-10-20", "2026-10-21"]);
  expect(pnlBuckets([...daily, point("2026-10-26", "future")], "week", context("2026-10-19", "2026-10-30"))).toHaveLength(1);
});

test("an idle-flat day adds 0, future days add no value, months follow the calendar and the day period lists exactly the recorded days", () => {
  const [week] = pnlBuckets([point("2026-08-03", "idle_flat", 0), point("2026-08-04", "closed", 100), point("2026-08-05", "closed", -40), point("2026-08-06", "idle_flat", 0), point("2026-08-07", "closed", 60)],
    "week", context("2026-08-03", "2026-08-07"));
  expect(week).toMatchObject({ status: "complete", netPnlTwd: 120, verifiedTrades: 3, knownDays: 5 });
  const daily = [point("2026-07-06", "pre_ledger", null, { data_status: "empty" }), point("2026-07-07", "pre_ledger"), point("2026-07-30", "closed", 100), point("2026-07-31", "unknown"),
    point("2026-08-03", "closed", 200, { data_status: "partial" }), point("2026-08-04", "in_progress"), point("2026-08-05", "future")];
  const days = pnlBuckets(daily, "day", context("2026-07-06", "2026-08-05", "2026-07-31"));
  expect(days.map(bucket => bucket.key)).toEqual(recordedDays(daily).map(day => day.trading_date));
  expect(days.map(bucket => bucket.status)).toEqual(["pre_ledger", "complete", "unknown", "partial", "in_progress"]);
  const months = pnlBuckets(daily, "month", context("2026-07-01", "2026-08-31", "2026-07-31"));
  expect(months.map(bucket => [bucket.key, bucket.status, bucket.from, bucket.to])).toEqual([["2026-07", "unknown", "2026-07-07", "2026-07-31"], ["2026-08", "partial", "2026-08-03", "2026-08-04"]]);
  expect(months[1].partialReasons).toEqual(["in_progress", "after_first_unknown", "not_ended"]);
});

const baseTrade = goHistory.trades.trades.find(row => row.source === "portfolio_ledger" && row.lifecycle === "closed")!;
const trade = (id: string, exitDate: string | null, extra: Partial<HistoricalTrade> = {}): HistoricalTrade => ({
  ...baseTrade, id, trading_date: exitDate ?? "2026-08-03", exit_trading_date: exitDate, entry_trading_date: exitDate, strategy_id: "s-one", strategy_version: "1.0.0", ...extra,
});
const performanceOf = (daily: PerformancePoint[], knownThrough: string | null, firstUnknown: string | null): HistoricalPerformanceResponse =>
  ({ ...goHistory.performance, daily, metrics: { ...goHistory.performance.metrics, known_through_trading_date: knownThrough, first_unknown_trading_date: firstUnknown } });
const tradesOf = (rows: HistoricalTrade[], total: number | null = rows.length): HistoricalTradesResponse => ({ ...goHistory.trades, trades: rows, total_records: total });

const exclusionDays = [point("2026-08-03", "closed", 340), point("2026-08-04", "unknown"), point("2026-08-05", "closed", 100, { data_status: "partial" }), point("2026-08-06", "in_progress")];
// Each row fails exactly at its own rule, and every rule after it as well, so the order is tested.
const exclusionRows = [
  trade("not-portfolio", "2026-08-03", { source: "observation", lifecycle: "observation", completeness: "partial", net_pnl_twd: null }),
  trade("open", null, { lifecycle: "open", completeness: "partial", net_pnl_twd: null }),
  trade("partial", "2026-08-04", { completeness: "partial", net_pnl_twd: null }),
  trade("no-net", "2026-08-04", { net_pnl_twd: null }),
  trade("unknown-day", "2026-08-04"),
  trade("in-progress-day", "2026-08-06"),
  trade("missing-day", "2026-08-10"),
  trade("after-unknown", "2026-08-05"),
  trade("counted", "2026-08-03"),
];

test("countedTrades names the first rule each row fails, in the documented order, and keeps only the server's known prefix", () => {
  const selection = countedTrades(tradesOf(exclusionRows), performanceOf(exclusionDays, "2026-08-03", "2026-08-04"));
  expect(selection.counted.map(row => row.id)).toEqual(["counted"]);
  expect(selection.excludedTrades.map(({ trade, reason }) => [trade.id, reason])).toEqual([
    ["not-portfolio", "not_portfolio"], ["open", "open"], ["partial", "partial"], ["no-net", "no_net"], ["unknown-day", "day_not_known"], ["in-progress-day", "day_not_known"],
    ["missing-day", "day_not_known"], ["after-unknown", "after_first_unknown"]]);
  expect(selection.excluded).toEqual({ not_portfolio: 1, open: 1, partial: 1, no_net: 1, day_not_known: 3, after_first_unknown: 1 });
  expect([selection.knownThrough, selection.firstUnknown, selection.loaded, selection.total, selection.capped]).toEqual(["2026-08-03", "2026-08-04", 9, 9, false]);
  // Without a known prefix (the window's first day is unknown) a trip on a later known day is after it.
  const none = countedTrades(tradesOf([trade("later", "2026-08-05")]), performanceOf(exclusionDays, null, "2026-08-04"));
  expect([none.counted.length, none.excluded.after_first_unknown]).toEqual([0, 1]);
  // Capped only when the server counted more rows than it sent.
  expect(countedTrades(tradesOf(exclusionRows, 20), performanceOf(exclusionDays, "2026-08-03", "2026-08-04")).capped).toBe(true);
  expect(countedTrades(tradesOf(exclusionRows, null), performanceOf(exclusionDays, "2026-08-03", "2026-08-04")).capped).toBe(false);
});

test("histogram bins have a fixed width anchored at 0, a flat bin for exact zeros, unique labels and true zero counts between occupied bins", () => {
  // Equal values: width 100, no NaN.
  expect(binWidth([250, 250, 250])).toBe(100);
  expect(histogramBins([250, 250, 250])).toEqual([{ from: 200, to: 300, count: 3, kind: "profit" }]);
  expect(binWidth([])).toBe(100);
  expect(histogramBins([])).toEqual([]);
  // −500 with width 500 lands in [−500, 0).
  expect(binWidth([-500, 3000])).toBe(500);
  expect(histogramBins([-500, 3000])[0]).toEqual({ from: -500, to: 0, count: 1, kind: "loss" });
  // 0 has its own bin; the first profit bin holds 0 < v < width.
  const bins = histogramBins([0, 120, -80]);
  expect(bins.map(binLabel)).toEqual(["−100～0", "= 0", "+0～+100", "+100～+200"]);
  expect(bins.map(binRange)).toEqual(["−100 ≤ 淨損益 < 0", "淨損益 = 0", "0 < 淨損益 < +100", "+100 ≤ 淨損益 < +200"]);
  expect(bins.map(bin => bin.count)).toEqual([1, 1, 0, 1]);
  expect(histogramBins([-1000, 1000]).map(binLabel)).toEqual(["−1,000～−800", "−800～−600", "−600～−400", "−400～−200", "−200～0", "+0～+200", "+200～+400", "+400～+600", "+600～+800", "+800～+1,000", "+1,000～+1,200"]);
  // Seeded random inputs: at most 14 bins, every value in its one bin, no bin across 0, contiguous.
  const next = random("aggregate-bins");
  const problems: string[] = [];
  for (let run = 0; run < 300; run++) {
    const span = [100, 900, 4000, 25_000, 160_000][run % 5];
    const values = Array.from({ length: 1 + Math.floor(next() * 40) }, () => (next() < 0.1 ? 0 : Math.round((next() - 0.3) * span)));
    const width = binWidth(values);
    const result = histogramBins(values);
    const ranged = result.filter(bin => bin.kind !== "flat");
    const holds = (bin: (typeof result)[number], value: number) => (bin.kind === "flat" ? value === 0 : bin.kind === "profit" && bin.from === 0 ? value > 0 && value < bin.to : value >= bin.from && value < bin.to);
    const checks = {
      width: width >= 100 && [1, 2, 5].some(step => Number.isInteger(Math.log10(width / step))),
      bins: result.length <= 14,
      labels: new Set(result.map(binLabel)).size === result.length,
      sides: result.every(bin => (bin.from >= 0 || bin.to <= 0) && bin.kind === (bin.from === 0 && bin.to === 0 ? "flat" : bin.from < 0 ? "loss" : "profit")),
      counts: result.every(bin => values.filter(value => holds(bin, value)).length === bin.count) && values.every(value => result.filter(bin => holds(bin, value)).length === 1),
      contiguous: ranged.every((bin, index) => index === 0 || bin.from === ranged[index - 1].to),
    };
    for (const [name, ok] of Object.entries(checks)) if (!ok) problems.push(name + " " + JSON.stringify(values));
  }
  expect(problems).toEqual([]);
});

test("strategy statistics are null without a known prefix, partial when capped or after the first unknown day, and count drawdown only over proven days", () => {
  const performance = performanceOf([...exclusionDays.slice(0, 2), point("2026-08-05", "closed", 300, { data_status: "partial" })], "2026-08-03", "2026-08-04");
  const rows = [trade("a-loss", "2026-08-03", { net_pnl_twd: -100 }), trade("a-win", "2026-08-03", { net_pnl_twd: 300 }), trade("a-after", "2026-08-05", { net_pnl_twd: -1000 }),
    trade("b-win", "2026-08-03", { strategy_id: "s-two", net_pnl_twd: 200 })];
  const stats = strategyStats(countedTrades(tradesOf(rows), performance), performance);
  expect(stats.get(strategyKey("s-one", "1.0.0"))).toMatchObject({ trades: 2, wins: 1, losses: 1, flats: 0, netPnlTwd: 200, winRate: 0.5, profitFactor: 3, averageWinTwd: 300, averageLossTwd: -100,
    maxRealizedDrawdownTwd: 0, lastExitDate: "2026-08-03", partial: true });
  expect(stats.get(strategyKey("s-one", "1.0.0"))!.excluded.after_first_unknown).toBe(1);
  // Profit factor needs a loss; a strategy without later rows is not partial.
  expect(stats.get(strategyKey("s-two", "1.0.0"))).toMatchObject({ trades: 1, profitFactor: null, averageLossTwd: null, partial: false });
  // Capped: every strategy is partial.
  for (const value of strategyStats(countedTrades(tradesOf(rows, 40), performance), performance).values()) expect(value.partial).toBe(true);
  // A known prefix of two days: the second day's loss is a drawdown from the first day's peak; the later −1,000 is not counted.
  const twoDays = performanceOf([point("2026-08-03", "closed", 500), point("2026-08-04", "closed", -300), point("2026-08-05", "unknown"), point("2026-08-06", "closed", -1000, { data_status: "partial" })], "2026-08-04", "2026-08-05");
  const drawdown = strategyStats(countedTrades(tradesOf([trade("up", "2026-08-03", { net_pnl_twd: 500 }), trade("down", "2026-08-04", { net_pnl_twd: -300 }), trade("later", "2026-08-06", { net_pnl_twd: -1000 })]), twoDays), twoDays);
  expect(drawdown.get(strategyKey("s-one", "1.0.0"))).toMatchObject({ trades: 2, netPnlTwd: 200, maxRealizedDrawdownTwd: 300 });
  // Without a known prefix nothing is a count or an amount.
  const unknownStart = performanceOf(exclusionDays, null, "2026-08-03");
  const empty = strategyStats(countedTrades(tradesOf(rows), unknownStart), unknownStart).get(strategyKey("s-one", "1.0.0"))!;
  for (const key of ["trades", "wins", "losses", "flats", "netPnlTwd", "winRate", "profitFactor", "averageWinTwd", "averageLossTwd", "maxRealizedDrawdownTwd", "lastExitDate"] as const) expect(empty[key], key).toBeNull();
});

test("strategyDailySeries: each strategy's net per proven prefix day adds up to its figures, and later days are not listed", () => {
  const performance = performanceOf([point("2026-08-03", "closed", 500), point("2026-08-04", "idle_flat", 0), point("2026-08-05", "closed", -100), point("2026-08-06", "unknown"), point("2026-08-07", "closed", -1000, { data_status: "partial" })], "2026-08-05", "2026-08-06");
  const rows = [trade("a-up", "2026-08-03", { net_pnl_twd: 300 }), trade("b-up", "2026-08-03", { strategy_id: "s-two", net_pnl_twd: 200 }), trade("a-down", "2026-08-05", { net_pnl_twd: -100 }),
    trade("a-later", "2026-08-07", { net_pnl_twd: -1000 })];
  const selection = countedTrades(tradesOf(rows), performance);
  const one = strategyKey("s-one", "1.0.0"), two = strategyKey("s-two", "1.0.0"), none = strategyKey("s-none", "1.0.0");
  const { days, series } = strategyDailySeries(selection, performance, [one, two, none]);
  expect(days).toEqual(["2026-08-03", "2026-08-04", "2026-08-05"]);
  expect(series.map(item => item.daily)).toEqual([[300, 0, -100], [200, 0, 0], [0, 0, 0]]);
  expect(series.map(item => item.cumulative.at(-1))).toEqual([200, 200, 0]);
  const stats = strategyStats(selection, performance);
  expect(series[0].cumulative.at(-1)).toBe(stats.get(one)!.netPnlTwd);
  // Without a proven prefix nothing is drawn.
  expect(strategyDailySeries(countedTrades(tradesOf(rows), performanceOf(exclusionDays, null, "2026-08-03")), performanceOf(exclusionDays, null, "2026-08-03"), [one])).toEqual({ days: [], series: [] });
});

test("a strategy with a closed trip the figures miss is partial and proves no 0, also when the trip exits on the first unknown day", () => {
  const key = strategyKey("s-one", "1.0.0");
  const viewOf = (performance: HistoricalPerformanceResponse, rows: HistoricalTrade[]) => {
    const selection = countedTrades(tradesOf(rows), performance);
    return { selection, stats: strategyStats(selection, performance) };
  };
  const figures = (view: ReturnType<typeof viewOf>) => {
    const value = strategyFigures(view, key);
    return [value.trades, value.netPnlTwd, value.maxRealizedDrawdownTwd, value.partial];
  };
  // 10/19 idle flat, 10/20 the first unknown day, 10/21 in progress: the strategy's only trip exits on 10/20.
  const window = performanceOf([point("2026-10-19", "idle_flat", 0), point("2026-10-20", "unknown"), point("2026-10-21", "in_progress")], "2026-10-19", "2026-10-20");
  const onFirstUnknown = viewOf(window, [trade("loss", "2026-10-20", { net_pnl_twd: -5000 })]);
  expect(onFirstUnknown.selection.excluded.day_not_known).toBe(1);
  expect(figures(onFirstUnknown)).toEqual([null, null, null, true]);
  // A trip closed today (in progress) and an incomplete record are not in the figures either.
  expect(figures(viewOf(window, [trade("today", "2026-10-21", { net_pnl_twd: -5000 })]))).toEqual([null, null, null, true]);
  expect(figures(viewOf(window, [trade("partial", "2026-10-19", { completeness: "partial", net_pnl_twd: null })]))).toEqual([null, null, null, true]);
  // An open trip has no result yet, so the proven days still show 0 for it.
  expect(figures(viewOf(window, [trade("open", null, { lifecycle: "open", completeness: "partial", net_pnl_twd: null })]))).toEqual([0, 0, 0, false]);
  // Counted trips and a loss on a later unknown day: the prefix figures stay, marked partial, as for a known day after the cascade.
  const later = performanceOf([point("2026-10-16", "closed", 3000), point("2026-10-19", "unknown"), point("2026-10-20", "closed", 0, { data_status: "partial" }), point("2026-10-21", "unknown")], "2026-10-16", "2026-10-19");
  for (const exit of ["2026-10-21", "2026-10-20"]) {
    const view = viewOf(later, [trade("win", "2026-10-16", { net_pnl_twd: 3000 }), trade("loss", exit, { net_pnl_twd: -5000 })]);
    expect(figures(view), exit).toEqual([1, 3000, 0, true]);
  }
});

test("without a counted trade the trade charts claim nothing of the period when the newest-first read was capped", () => {
  const performance = performanceOf([point("2026-10-01", "closed", 100), point("2026-10-02", "unknown"), point("2026-10-05", "closed", 50, { data_status: "partial" })], "2026-10-01", "2026-10-02");
  const later = [trade("after", "2026-10-05"), trade("legacy", "2026-10-01", { source: "observation", lifecycle: "observation", completeness: "partial", net_pnl_twd: null })];
  const empty = (total: number) => tradeChartEmpty(tradesOf(later, total), performance, countedTrades(tradesOf(later, total), performance), "分布");
  expect(empty(650)).toBe("只載入最近 2 筆，其中沒有可計入的交易；較早的交易未載入，分布未知");
  expect(empty(2)).toBe("這段期間沒有可計入的完整交易");
});

// The reconciliation invariant: the per-strategy totals and the histogram cover exactly the
// trades of the server's metrics when the selection is not capped.
function expectReconciled(performance: HistoricalPerformanceResponse, trades: HistoricalTradesResponse) {
  const selection = countedTrades(trades, performance);
  expect(selection.capped).toBe(false);
  const stats = [...strategyStats(selection, performance).values()];
  const metrics = performance.metrics;
  expect(stats.reduce((sum, value) => sum + (value.netPnlTwd ?? 0), 0)).toBe(metrics.net_realized_pnl_twd);
  expect(stats.reduce((sum, value) => sum + (value.trades ?? 0), 0)).toBe(metrics.verified_trades);
  expect(histogramBins(selection.counted.map(row => row.net_pnl_twd!)).reduce((sum, bin) => sum + bin.count, 0)).toBe(metrics.verified_trades);
  return { selection, stats };
}

test("the client aggregation reconciles with the Go server's metrics on the Go-produced history", () => {
  assertHistoricalPerformanceResponse(goHistory.performance);
  assertHistoricalTradesResponse(goHistory.trades);
  expect(goHistory.performance.metrics.first_unknown_trading_date).toBe("2026-09-17");
  const { selection } = expectReconciled(goHistory.performance, goHistory.trades);
  expect(selection.excluded).toEqual({ not_portfolio: 1, open: 1, partial: 0, no_net: 0, day_not_known: 1, after_first_unknown: 2 });
  const stats = strategyStats(selection, goHistory.performance);
  expect(stats.get(strategyKey("tmf-golden-alpha", "1.0.0"))).toMatchObject({ trades: 2, wins: 1, flats: 1, losses: 0, netPnlTwd: 340, profitFactor: null, maxRealizedDrawdownTwd: 0, partial: true });
  expect(stats.get(strategyKey("tmf-golden-beta", "1.0.0"))).toMatchObject({ trades: 2, wins: 1, losses: 1, netPnlTwd: -320, maxRealizedDrawdownTwd: 360, partial: true });
  expect(stats.get(strategyKey(null, null))!.excluded.not_portfolio).toBe(1);
  // The histogram has its flat bin for the 0 trip.
  expect(histogramBins(selection.counted.map(row => row.net_pnl_twd!)).filter(bin => bin.kind === "flat").map(bin => bin.count)).toEqual([1]);
});

for (const scenario of ["completed", "unknown-day"] as const) {
  test(`the client aggregation reconciles with the preview's metrics (${scenario})`, () => {
    const world = scenarioWorld(scenario);
    const query = { range: "all", limit: 500 };
    const { selection } = expectReconciled(world.performance(query), world.trades(query));
    if (scenario === "unknown-day") {
      expect(selection.firstUnknown).toBe("2026-08-12");
      expect(selection.excluded.day_not_known).toBeGreaterThan(0);
      expect(selection.excluded.after_first_unknown).toBeGreaterThan(0);
      expect(selection.excluded.not_portfolio).toBeGreaterThan(1);
    }
  });
}

// The strategies page's rows: every counted trade is under one row, so the rows' net and
// counts add up to the performance metrics, and a row without a counted trade adds nothing.
function expectRowsReconciled(data: StrategiesData) {
  const view = paperView(data)!;
  const rows = strategyEntries(data.strategies, view).map(entry => strategyFigures(view, entry.key));
  const metrics = data.performance!.metrics;
  expect(rows.reduce((sum, row) => sum + (row.netPnlTwd ?? 0), 0)).toBe(metrics.net_realized_pnl_twd);
  expect(rows.reduce((sum, row) => sum + (row.trades ?? 0), 0)).toBe(metrics.verified_trades);
  return new Map(rows.map(row => [row.key, row]));
}

for (const scenario of ["holding", "completed", "unknown-day"] as const) {
  test(`the strategies page's rows reconcile with the preview's metrics (${scenario})`, () => {
    const world = scenarioWorld(scenario);
    const query = { range: "all", limit: 500 };
    const rows = expectRowsReconciled({ strategies: world.strategies(query), performance: world.performance(query), trades: world.trades(query) });
    const swing = rows.get(strategyKey("fixture-strategy-swing", "1.0.0"))!;
    // Without a counted trade: 0 on the proven days while the trip is open, — once it exited after the first unknown day.
    if (scenario === "holding") expect([swing.trades, swing.netPnlTwd, swing.partial]).toEqual([0, 0, false]);
    if (scenario === "unknown-day") expect([swing.trades, swing.netPnlTwd, swing.partial]).toEqual([null, null, true]);
  });
}

test("the strategies page's rows reconcile with the Go server's metrics, also for strategies only the trades name", () => {
  const strategies = { ...scenarioWorld("completed").strategies({ range: "all" }), library: [], strategies: [] };
  const rows = expectRowsReconciled({ strategies, performance: goHistory.performance, trades: goHistory.trades });
  expect(rows.get(strategyKey("tmf-golden-alpha", "1.0.0"))).toMatchObject({ trades: 2, netPnlTwd: 340 });
  // Without the performance or the trades no row has a figure, and the trades add no row.
  expect(paperView({ strategies, performance: goHistory.performance, trades: null })).toBeNull();
  expect(strategyEntries(strategies, null).some(entry => entry.id === "tmf-golden-alpha")).toBe(false);
});

test("the unknown-day preview has pre-ledger days, an unknown week and month, and a partial week after it", () => {
  const performance = scenarioWorld("unknown-day").performance({ range: "all" });
  const ledgerStart = { firstUnknown: performance.metrics.first_unknown_trading_date, from: performance.requested_from, to: performance.requested_to };
  const weeks = new Map(pnlBuckets(performance.daily, "week", ledgerStart).map(bucket => [bucket.key, bucket]));
  expect(weeks.get("2026-07-06")).toMatchObject({ status: "partial", partialReasons: ["pre_ledger"], preLedgerDays: 2 });
  expect(weeks.get("2026-08-10")).toMatchObject({ status: "unknown", unknownReasons: ["day_not_closed"] });
  expect(weeks.get("2026-08-17")).toMatchObject({ status: "partial", partialReasons: ["after_first_unknown"] });
  expect(pnlBuckets(performance.daily, "month", ledgerStart).find(bucket => bucket.key === "2026-08")!.status).toBe("unknown");
  expect(scenarioWorld("unknown-day").day("2026-08-25").session.price_series).toEqual([]);
});

const logBase = scenarioWorld("completed").logs(1);
const logRow = (sequence: number): LogRow => ({ ...logBase.rows[0], sequence, event_id: "row-" + sequence });
// A newest-first page of the given sequences; tail is the log's last sequence when it was read.
const logPage = (sequences: number[], next: number | null, tail = Math.max(0, ...sequences)): LogsResponse =>
  ({ ...logBase, source: { status: "available", tail_sequence: tail }, rows: sequences.map(logRow), next_before_sequence: next });
const run = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, index) => to - index);
const sequencesOf = (rows: LogRow[]) => rows.map(row => row.sequence);

test("log pages join oldest first without duplicates, and a newest page read again keeps the one it replaces", () => {
  // Pages of 5: the newest page 6..10 (next 6), then 載入更早 read 1..5 before 6.
  const shown = logPage(run(6, 10), 6);
  const joined = joinOlderPage(noLogJoin, logPage(run(1, 5), 1), shown, 6);
  const first = joinLogPages(shown, joined);
  expect([sequencesOf(first.rows), first.join, first.reset]).toEqual([run(1, 10).reverse(), joined, false]);
  // One new row: the newest page 7..11 no longer holds 6, which stays loaded from the page it replaced.
  const one = joinLogPages(logPage(run(7, 11), 7), first.join);
  expect([sequencesOf(one.rows), one.reset, sequencesOf(one.join.carried)]).toEqual([run(1, 11).reverse(), false, [6]]);
  // Two ticks in a row carry both rows that left the newest page.
  const two = joinLogPages(logPage(run(8, 12), 8), one.join);
  expect([sequencesOf(two.rows), sequencesOf(two.join.carried)]).toEqual([run(1, 12).reverse(), [7, 6]]);
  // A page of new rows still touches the tail the replaced page was read at (10 + 1).
  expect(joinLogPages(logPage(run(11, 15), 11), first.join)).toMatchObject({ reset: false });
  expect(joinLogPages(logPage(run(11, 15), 11), first.join).rows).toHaveLength(15);
  // More than a page of new rows (row 11 in neither page) starts over from the newest page.
  const reset = joinLogPages(logPage(run(12, 16), 12), first.join);
  expect([sequencesOf(reset.rows), reset.join, reset.reset]).toEqual([run(12, 16).reverse(), noLogJoin, true]);
  // A newest page the server could not read changes nothing; the next readable page is joined to the last one shown.
  const unavailable = { ...logPage([], null), source: { status: "unavailable" as const, tail_sequence: null } };
  const held = joinLogPages(unavailable, first.join);
  expect([held.join, held.reset, held.rows.length]).toEqual([first.join, false, 10]);
  expect(joinLogPages(logPage(run(7, 11), 7), held.join).rows).toHaveLength(11);
  // A newest page that reaches the first row, and no older pages, never reset.
  expect(joinLogPages(logPage([4, 3, 2, 1], null), joined).reset).toBe(false);
  expect(joinLogPages(logPage([20, 19], 19), noLogJoin)).toMatchObject({ join: noLogJoin, reset: false });
});

test("a day's log pages join by the tail, not the top row, since other days' rows fall in between", () => {
  // 交易日 pages: the day's rows are every other sequence; the log's tail was 12 when 6..10 was read.
  const shown = logPage([10, 8, 6], 6, 12);
  const joined = joinOlderPage(noLogJoin, logPage([4, 2], null), shown, 6);
  // The day's next rows 14 (tail 15): the new page reaches 8, below the old tail + 1.
  const ticked = joinLogPages(logPage([14, 10, 8], 8, 15), joinLogPages(shown, joined).join);
  expect([sequencesOf(ticked.rows), ticked.reset]).toEqual([[2, 4, 6, 8, 10, 14], false]);
});

const today = "2026-08-26";
const at = (clock: string, date = today) => `${date}T${clock}+08:00`;
const now = Date.parse(at("14:00:00"));
const command = (stage: string, result: StatusCommand["last_process_result"], started: string | null, terminal: string | null, date = today): StatusCommand => ({
  stage: "paper-portfolio." + stage, cycle_id: "agent-paper-" + date.replaceAll("-", ""), trading_date: date, date_basis: "cycle", last_process_result: result, last_started_at: started,
  last_terminal_at: terminal, started_sequence: null, terminal_sequence: null, error_code: result === "exit_failed" ? "action_failed" : null, exit_code: result === "exit_failed" ? 1 : result === "exit_ok" ? 0 : null,
  last_outcome: "unknown",
});
const baseStatus = scenarioWorld("completed").status();
const withItems = (items: StatusCommand[], patch: Partial<StatusResponse["commands"]> = {}): StatusResponse => ({ ...baseStatus, commands: { ...baseStatus.commands, items, ...patch } });
const settled = (data: StatusResponse) => ({ data, loading: false, error: null, fetchedAt: now });

test("the Runtime summary says loading, failure, a missing or unreadable command log, and no command, without claiming the Runtime is online", () => {
  expect(runtimeSummary({ data: null, loading: true, error: null, fetchedAt: null }, now).short).toBe("Runtime 讀取中");
  const failed = runtimeSummary({ data: null, loading: false, error: "status_unavailable", fetchedAt: null }, now);
  expect([failed.short, failed.line, failed.hostUnknown]).toEqual(["Runtime —", "伺服器狀態讀取失敗", true]);
  expect(runtimeSummary(settled(withItems([], { status: "not_configured" })), now).short).toBe("Runtime 未設定指令紀錄");
  expect(runtimeSummary(settled(withItems([], { status: "unavailable" })), now).short).toBe("Runtime 指令紀錄無法讀取");
  const other = withItems([{ ...command("x", "exit_ok", at("13:00:00"), at("13:00:01")), stage: "paper-day.session" }]);
  expect(pickRuntimeCommand(other, now)).toBeNull();
  expect(runtimeSummary(settled(other), now).short).toBe("Runtime 尚無指令紀錄");
  const done = runtimeSummary(settled(baseStatus), now);
  expect(done.short).toMatch(/^Runtime \d{2}:\d{2} 完成$/);
  expect(done.line).toBe("最近指令 時段收盤處理 完成 · 13:45");
  expect(done.detail).toContain("指令紀錄可能不完整");
  expect([done.hostUnknown, done.cacheOnly]).toEqual([true, false]);
  expect(done.detail).toContain("主機是否在線 UNKNOWN");
  for (const summary of [done, failed]) expect(summary.short + summary.line + summary.detail).not.toMatch(/在線：|online|正常運作/);
});

test("the Runtime pick names each result by the time it refers to", () => {
  const pick = (items: StatusCommand[], at = now) => pickRuntimeCommand(withItems(items), at);
  expect(pick([command("poll-risk", "exit_ok", at("13:41:59"), at("13:42:00"))])).toMatchObject({ word: "完成", at: at("13:42:00"), basis: "newest" });
  expect(pick([command("poll-risk", "exit_failed", at("13:41:59"), at("13:42:00"))])).toMatchObject({ word: "失敗", at: at("13:42:00"), basis: "failed_today" });
  expect(pick([command("poll-risk", null, null, at("13:42:00"))])).toMatchObject({ word: "結果未知", at: at("13:42:00") });
  // An in-flight run: 2 minutes is 已開始, 12 minutes 未見結束, both at its start.
  expect(pick([command("poll-risk", "started_without_terminal", at("13:58:00"), at("13:30:00"))])).toMatchObject({ word: "已開始", at: at("13:58:00"), basis: "newest" });
  expect(pick([command("poll-risk", "started_without_terminal", at("13:48:00"), at("13:30:00"))])).toMatchObject({ word: "未見結束", at: at("13:48:00"), basis: "unfinished" });
  const started = runtimeSummary(settled(withItems([command("poll-risk", "started_without_terminal", at("13:58:00"), at("13:30:00"))])), now);
  expect([started.short, started.line]).toEqual(["Runtime 13:58 已開始", "最近指令 盤中風控輪詢 已開始 · 13:58"]);
  expect(started.detail).toContain("已開始不代表正在正常執行");
  // A failed open this morning wins over a later clean poll.
  const failedOpen = runtimeSummary(settled(withItems([command("open-daily", "exit_failed", at("08:46:58"), at("08:47:00")), command("poll-risk", "exit_ok", at("13:41:59"), at("13:42:00"))])), now);
  expect([failedOpen.short, failedOpen.line]).toEqual(["Runtime 08:47 失敗", "今日 每日選擇開倉流程 失敗 · 08:47"]);
  // An unfinished run whose previous end is older than another stage's end is ranked and printed by its start.
  const recent = [command("poll-risk", "started_without_terminal", at("13:55:00"), at("12:00:00")), command("close-session", "exit_ok", at("13:44:59"), at("13:45:00"))];
  expect(pick(recent)).toMatchObject({ item: { stage: "paper-portfolio.poll-risk" }, word: "已開始", at: at("13:55:00") });
  expect(runtimeSummary(settled(withItems(recent)), now).line).not.toContain("12:00");
  const stuck = [command("poll-risk", "started_without_terminal", at("13:30:00"), at("12:00:00")), command("close-session", "exit_ok", at("13:44:59"), at("13:45:00"))];
  expect(pick(stuck)).toMatchObject({ item: { stage: "paper-portfolio.poll-risk" }, word: "未見結束", at: at("13:30:00"), basis: "unfinished" });
  // An unfinished run with no earlier end.
  expect(pick([command("open-daily", "started_without_terminal", at("13:40:00"), null)])).toMatchObject({ word: "未見結束", at: at("13:40:00") });
  // An unlabelled stage shows its code.
  expect(runtimeSummary(settled(withItems([command("tick", "exit_ok", at("13:59:00"), at("13:59:01"))])), now).line).toBe("最近指令 paper-portfolio.tick 完成 · 13:59");
});

test("a command of an earlier day is dated, and commands read from the cache say so", () => {
  const stale = runtimeSummary(settled(withItems([command("close-session", "exit_ok", at("13:44:59", "2026-08-21"), at("13:45:00", "2026-08-21"), "2026-08-21")])), now);
  expect(stale.short).toBe("Runtime 08/21 完成");
  expect(stale.line).toBe("最近指令 時段收盤處理 完成 · " + formatTime(at("13:45:00", "2026-08-21")));
  // A stale command never outranks today's.
  expect(pickRuntimeCommand(withItems([command("close-session", "exit_ok", null, at("13:45:00", "2026-08-25"), "2026-08-25"), command("open-daily", "exit_ok", null, at("08:47:00"))]), now)!.item.stage)
    .toBe("paper-portfolio.open-daily");
  const cached = runtimeSummary(settled(scenarioWorld("stopped-cache").status()), now);
  expect(cached.cacheOnly).toBe(true);
  expect(cached.line).toContain("指令紀錄來自快取，可能不是最新");
  expect(cached.detail).toContain("指令紀錄來自快取，可能不是最新");
  const stopped = runtimeSummary(settled(scenarioWorld("stopped").status()), now);
  expect([stopped.short, stopped.cacheOnly]).toEqual(["Runtime 指令紀錄無法讀取", true]);
  expect(stopped.line + stopped.detail).not.toContain("來自快取");
  expect(stopped.detail).toContain("這不代表 Paper 已停止或仍在執行");
});

test("a withheld mark names its reason and the kind and time of its evidence; a known value names its mark", () => {
  const captured = "2026-08-26T12:35:00+08:00";
  const words: Record<string, string> = { account_snapshot: "帳戶快照", observation: "觀測", none: "紀錄" };
  for (const basis of ["account_snapshot", "observation", null] as Array<MarkBasis | null>) {
    for (const time of [captured, null]) {
      const mark = words[basis ?? "none"] + " " + (time ? formatTime(time) : "時間未知");
      expect(markReasonText(null, time, basis)).toBeNull();
      expect(markReasonText("pending_order", time, basis)).toBe("有未完成委託，部位可能正在變動");
      expect(markReasonText("no_snapshot", time, basis)).toBe(basis === "account_snapshot" ? "部位變動後尚無帳戶快照" : basis === "observation" ? "沒有可用的部位觀測時間" : "沒有可用的帳戶快照或部位觀測");
      expect(markReasonText("snapshot_after_now", time, basis)).toBe(mark + " 晚於目前時間，不能當成目前損益");
      expect(markReasonText("snapshot_stale", time, basis)).toBe(mark + " 已過期，不是目前損益");
      expect(markReasonText("session_close_not_covered", time, basis)).toBe(mark + " 未涵蓋該時段收盤");
      expect(markReasonText("calendar_unavailable", time, basis)).toBe("交易日曆無法判斷時段");
      expect(markTimeNote(time, basis)).toBe(time && basis ? mark : null);
    }
  }
});

test("dayEvidenceLabel words every day class, a proven day without its net, and a known day after the first unknown one", () => {
  const firstUnknown = "2026-08-12";
  expect([
    dayEvidenceLabel(point("2026-08-03", "closed", 340), firstUnknown), dayEvidenceLabel(point("2026-08-04", "idle_flat", 0), firstUnknown),
    dayEvidenceLabel(point("2026-08-05", "proven_without_marker", -360), firstUnknown), dayEvidenceLabel(point("2026-08-26", "in_progress"), firstUnknown),
    dayEvidenceLabel(point("2026-08-12", "unknown"), firstUnknown), dayEvidenceLabel(point("2026-07-06", "pre_ledger"), firstUnknown),
    dayEvidenceLabel(point("2026-08-31", "future"), firstUnknown),
  ]).toEqual(["已結算", "帳本證明空手", "無標記已證明", "進行中", "未知（交易日未結算）", "帳本前", "尚未到來"]);
  // The cascade marks only known days after the first unknown one, as 部分 with the reason in the note.
  expect(dayEvidenceLabel(point("2026-08-13", "closed", 120, { data_status: "partial" }), firstUnknown)).toBe("已結算（部分）");
  expect(dayEvidenceLabel(point("2026-08-14", "idle_flat", 0, { data_status: "partial" }), firstUnknown)).toBe("帳本證明空手（部分）");
  expect(dayEvidenceNote(point("2026-08-13", "closed", 120, { data_status: "partial" }), firstUnknown)).toBe("第一個未知日（2026-08-12）之後：只有當日淨損益，不計入累計");
  expect([dayEvidenceNote(point("2026-08-11", "closed", 120), firstUnknown), dayEvidenceNote(point("2026-08-14", "unknown"), firstUnknown)]).toEqual([null, null]);
  expect(dayEvidenceLabel(point("2026-08-14", "unknown"), firstUnknown)).toBe("未知（交易日未結算）");
  expect(dayEvidenceLabel(point("2026-08-26", "in_progress"), firstUnknown)).toBe("進行中");
  // A proven day without its net is not shown as proven, after the cascade either.
  expect(dayEvidenceLabel(point("2026-08-10", "closed", null), null)).toBe("未知（沒有淨損益）");
  expect(dayEvidenceLabel(point("2026-08-13", "proven_without_marker", null), firstUnknown)).toBe("未知（沒有淨損益）");
  // Every reason performance_days.go names has its words; an unnamed one stays a code.
  for (const reason of ["day_not_closed", "non_portfolio_trading_evidence", "exit_attribution_conflict", "ledger_untrusted", "portfolio_ledger_unavailable", "mode_has_no_portfolio_ledger", "calendar_unavailable"]) {
    expect(dayEvidenceLabel(point("2026-08-12", "unknown", null, { unknown_reason: reason }), firstUnknown)).toBe("未知（" + codeLabel(reason) + "）");
    expect(codeLabel(reason)).not.toContain("_");
  }
  expect(dayEvidenceLabel(point("2026-08-12", "unknown", null, { unknown_reason: null }), firstUnknown)).toBe("未知（原因不明）");
  expect(dayEvidenceLabel(point("2026-08-12", "unknown", null, { unknown_reason: "new_reason" }), firstUnknown)).toBe("未知（new_reason）");
});

test("percent values are not multiplied, digests and durations are shortened or —, and lanes have words", () => {
  // The equity *_pct are already percents (0.39 is 0.39%); win_rate is a fraction.
  expect([formatPercentValue(0.39), formatPercentValue(0.399), formatPercent(0.39), formatPercentValue(1.25, true), formatPercentValue(-0.5, true), formatPercentValue(0, true), formatPercentValue(null)])
    .toEqual(["0.39%", "0.4%", "39%", "+1.25%", "-0.5%", "0%", "—"]);
  const digest = "sha256:" + "0123456789abcdef".repeat(4);
  expect(formatDigest(digest)).toBe("sha256:0123456789ab…");
  for (const malformed of [null, undefined, "", "0123456789abcdef".repeat(4), "sha256:" + "0123456789ABCDEF".repeat(4), "sha256:abc", digest + "0", "sha1:" + "0123456789abcdef".repeat(4)]) {
    expect(formatDigest(malformed)).toBe("—");
  }
  expect([formatDuration(850), formatDuration(0), formatDuration(1000), formatDuration(1200), formatDuration(null), formatDuration(-1), formatDuration(Number.NaN)])
    .toEqual(["850 毫秒", "0 毫秒", "1 秒", "1.2 秒", "—", "—", "—"]);
  expect([laneLabel("day"), laneLabel("multi_day"), laneLabel(null), laneLabel("")]).toEqual(["日內", "跨日", "—", "—"]);
});

test("an /api read's status is toned by its data status and names its newest record, or nothing", () => {
  expect(apiStatus(null)).toBeUndefined();
  const newest = "2026-08-26T10:29:28+08:00";
  expect(apiStatus({ data_status: "complete", evidence_as_of: newest })).toEqual({ tone: "ok", label: dataStatusLabel("complete"), eventLabel: "最新紀錄", eventText: formatTime(newest) });
  const tones = (["partial", "unknown", "unavailable", "empty"] as APIDataStatus[]).map(status => apiStatus({ data_status: status, evidence_as_of: null }));
  expect(tones.map(status => [status!.tone, status!.label, status!.eventText])).toEqual([
    ["warn", "部分資料", null], ["warn", "無法確認", null], ["unknown", "無法取得", null], ["unknown", "沒有資料", null],
  ]);
});
