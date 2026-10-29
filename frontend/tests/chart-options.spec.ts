import { use } from "echarts/core";
import { SVGRenderer } from "echarts/renderers";
import { binLabel, histogramBins, pnlBuckets, type BucketContext } from "../src/charts/aggregate";
import { cumulativePnlOption } from "../src/charts/options/cumulative-pnl";
import { describeModelEquity, modelEquityOption } from "../src/charts/options/model-equity";
import { describePnlDistribution, pnlDistributionOption } from "../src/charts/options/pnl-distribution";
import { bucketStatusText, bucketTooltip, describePnlTrend, pnlTrendOption, recordedDays } from "../src/charts/options/pnl-trend";
import { sessionChartModel, sessionPriceOption, sessionTooltip, type SessionPriceInput } from "../src/charts/options/session-price";
import { describeTradeLevels, levelTooltip, tradeLevelsModel, tradeLevelsOption } from "../src/charts/options/trade-levels";
import { describeTradeScatter, tradeScatterOption } from "../src/charts/options/trade-scatter";
import { currentZoom, keepZoom, zoomText } from "../src/charts/zoom";
import { init, type ChartOption } from "../src/charts/echarts";
import { formatEventTime } from "../src/format";
import type { EquityPoint, EquitySummary, HistoricalTrade, PerformancePoint, PortfolioEquityResponse, SessionOrderView } from "../src/types";
import { expect, readPaletteForTest, test } from "./support";

// The band test renders an option to SVG in Node (ECharts SSR); the page uses the canvas.
use([SVGRenderer]);

// Pure option builders and helpers: no page is opened.

// The day class a point of a given status has in these synthetic series.
const evidenceOf = (status: PerformancePoint["data_status"]): PerformancePoint["day_evidence"] =>
  status === "complete" ? "closed" : status === "partial" || status === "unknown" ? "unknown" : "pre_ledger";

test("the cumulative chart option breaks the line at unknown days and adds no zero series", () => {
  const point = (trading_date: string, cumulative: number | null): PerformancePoint => ({
    trading_date, data_status: cumulative === null ? "empty" : "complete", day_evidence: cumulative === null ? "unknown" : "closed", unknown_reason: null, realized_pnl_twd: cumulative, fees_twd: null,
    net_realized_pnl_twd: cumulative, cumulative_net_realized_pnl_twd: cumulative, verified_trades: null, partial_records: null,
  });
  const daily = [point("2026-08-24", 1200), point("2026-08-25", null), point("2026-08-26", null)];
  const unknown = daily.map((point, index) => (point.cumulative_net_realized_pnl_twd === null ? index : -1)).filter(index => index >= 0);
  expect(unknown.length).toBeGreaterThan(0);
  const option = cumulativePnlOption(daily, readPaletteForTest()) as unknown as {
    series: Array<{ name: string; connectNulls: boolean; data: Array<{ value: number } | null> }>;
    tooltip: { formatter: (params: unknown) => string };
  };
  // A solid zero line through unknown days would read as a flat result.
  expect(option.series.map(series => series.name)).toEqual(["累計已實現淨損益"]);
  expect(option.series[0].connectNulls).toBe(false);
  for (const index of unknown) {
    expect(option.series[0].data[index]).toBeNull();
    expect(option.tooltip.formatter([{ dataIndex: index }])).toContain("— (無可靠資料)");
  }
});

test("the cumulative step line runs over the trading days without dots, breaks only at a day without reliable P&L, and ends before the days to come", () => {
  const point = (trading_date: string, data_status: PerformancePoint["data_status"], cumulative: number | null, day_evidence = evidenceOf(data_status)): PerformancePoint => ({
    trading_date, data_status, day_evidence, unknown_reason: null, realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_net_realized_pnl_twd: cumulative, verified_trades: null, partial_records: null,
  });
  // v2 lists trading days only: Fri, Mon, an unknown Tuesday, a partial Wednesday, Thursday, then two days to come.
  const daily = [point("2026-08-21", "complete", 1200), point("2026-08-24", "complete", 900), point("2026-08-25", "unknown", null),
    point("2026-08-26", "partial", null), point("2026-08-27", "complete", 1500), point("2026-08-28", "empty", null, "future"), point("2026-08-31", "empty", null, "future")];
  type Cumulative = { xAxis: { data: string[] }; series: Array<{ id: string; symbol: string; showAllSymbol?: boolean; data: Array<number | { value: number; symbol: string } | null> }> };
  const option = cumulativePnlOption(daily, readPaletteForTest()) as unknown as Cumulative;
  // Friday steps straight to Monday; the unknown days stay breaks; the days to come are off the axis.
  expect(option.xAxis.data).toEqual(["2026-08-21", "2026-08-24", "2026-08-25", "2026-08-26", "2026-08-27"]);
  const [line] = option.series;
  expect(line.symbol).toBe("none");
  expect(line.showAllSymbol).toBeUndefined();
  expect(line.data.slice(0, 4)).toEqual([1200, 900, null, null]);
  // A value with a break on both sides is the only one drawn as a dot (a line cannot show it).
  expect(line.data[4]).toMatchObject({ value: 1500, symbol: "circle" });
  // The unrealized tail's 「現在」 comes right after the last day that has happened.
  const holding = cumulativePnlOption(daily, readPaletteForTest(), 300) as unknown as Cumulative;
  expect(holding.xAxis.data).toEqual(["2026-08-21", "2026-08-24", "2026-08-25", "2026-08-26", "2026-08-27", "現在"]);
  const tail = holding.series.find(series => series.id === "tail")!;
  expect(tail.data[4]).toBe(1500);
  expect(tail.data[5]).toMatchObject({ value: 1800 });
});

// A synthetic session for the price chart option: marks every minute with a missed
// poll, a long entry signal, fills, a stop and broker-reported P&L.
const taipei = (clock: string) => `2026-08-26T${clock}:00+08:00`;
const order = (effect: "entry" | "exit", side: string, clock: string, price: number): SessionOrderView => ({
  client_order_id: "test-" + effect, effect, side, quantity: 1, price_type: "MKT", limit_price_twd: null, status: "filled",
  submitted_at: taipei(clock), confirmed_at: taipei(clock), fill_price_twd: price, exit_reason: null,
});
function sessionInput(overrides: Partial<SessionPriceInput> = {}): SessionPriceInput {
  const marks: Array<[string, number, number | null]> = [
    ["08:47", 44800, 0], ["08:48", 44810, 50], ["08:49", 44790, -50], ["08:50", 44830, null],
    // 08:51-08:54 were not polled: a four-minute silence.
    ["08:55", 44900, 500], ["08:56", 45040, 1200],
  ];
  return {
    points: marks.map(([clock, price, pnl]) => ({ at: taipei(clock), price_twd: price, unrealized_pnl_twd: pnl })),
    stopPrice: 44608,
    holdingSince: taipei("08:47"),
    contracts: 0,
    orders: [order("entry", "Buy", "08:47", 44800), order("exit", "Sell", "08:56", 45040)],
    decision: { action: "enter", side: "buy", at: taipei("08:46"), source: "test" },
    trades: [],
    ...overrides,
  };
}
type SeriesForTest = {
  id: string; name?: string; type: string; xAxisIndex?: number; connectNulls?: boolean; symbol?: string; data: unknown[];
  itemStyle?: { color?: string }; lineStyle?: { color?: string; type?: string }; endLabel?: { show?: boolean; formatter?: string };
  markArea?: { data: Array<Array<{ xAxis: number; name?: string }>> };
};
type OptionForTest = {
  xAxis: Array<{ type: string; position?: string; gridIndex?: number }>;
  yAxis: Array<{ position: string; minInterval: number; splitLine: { lineStyle: { type: string } }; axisLabel: { formatter: (value: number) => string } }>;
  grid: unknown[];
  tooltip: { trigger: string; renderMode: string; axisPointer: { type: string } };
  axisPointer: { link: unknown };
  legend: { type: string; top: number; right: number; data: Array<string | { name: string }> };
  dataZoom: Array<{ type: string; xAxisIndex: number[]; zoomOnMouseWheel?: boolean }>;
  series: SeriesForTest[];
};
const seriesById = (option: OptionForTest, id: string) => option.series.find(series => series.id === id);
const pointsOf = (series: SeriesForTest | undefined) => (series?.data ?? []).map(item => (Array.isArray(item) ? item : (item as { value: [number, number | null] }).value) as [number, number | null]);

test("the session price option has FreqUI's frame: top time axis, right integer axis, crosshair, zoom, legend", () => {
  const palette = readPaletteForTest();
  const option = sessionPriceOption(sessionChartModel(sessionInput()), palette) as unknown as OptionForTest;
  // Main chart and the P&L sub-chart share one time axis: two grids, the top axis labelled.
  expect(option.grid).toHaveLength(2);
  expect(option.xAxis.map(axis => [axis.type, axis.position ?? "bottom"])).toEqual([["time", "top"], ["time", "bottom"]]);
  expect(option.axisPointer.link).toEqual([{ xAxisIndex: "all" }]);
  for (const axis of option.yAxis) {
    expect(axis.position).toBe("right");
    expect(axis.minInterval).toBe(1);
    expect(axis.splitLine.lineStyle.type).toBe("solid");
  }
  expect(option.yAxis[0].axisLabel.formatter(44850)).toBe("44,850");
  expect(option.tooltip).toMatchObject({ trigger: "axis", renderMode: "richText", axisPointer: { type: "cross" } });
  expect(option.dataZoom.map(zoom => zoom.type)).toEqual(["inside", "slider"]);
  expect(option.dataZoom[0]).toMatchObject({ zoomOnMouseWheel: true, xAxisIndex: [0, 1] });
  expect(option.dataZoom[1].xAxisIndex).toEqual([0, 1]);
  expect(option.legend).toMatchObject({ type: "plain", top: 6, right: 12 });
  expect(option.legend.data.map(item => (typeof item === "string" ? item : item.name))).toEqual(["價格", "決策訊號", "成交（多單）", "停損", "持倉期間", "券商回報未實現"]);
});

test("the session price option marks signals, fills, stop, holding and sessions, and breaks the line at missed polls", () => {
  const palette = readPaletteForTest();
  const model = sessionChartModel(sessionInput());
  const option = sessionPriceOption(model, palette) as unknown as OptionForTest;

  // A four-minute silence is a break, not a straight connection; 60-second steps stay joined.
  const price = seriesById(option, "price")!;
  expect(price.connectNulls).toBe(false);
  const values = pointsOf(price).map(([, value]) => value);
  expect(values).toEqual([44800, 44810, 44790, 44830, null, 44900, 45040]);

  // The decision signal: a teal ▲ at the decision time (a long entry).
  const signals = seriesById(option, "signals")!;
  expect(signals).toMatchObject({ type: "scatter", symbol: "triangle", itemStyle: { color: palette.accent } });
  expect(signals.data).toEqual([expect.objectContaining({ value: [Date.parse(taipei("08:46")), 44800], symbolRotate: 0 })]);

  // Fills are blue pins for a long trade; the exit carries its points with the sign, in the profit colour.
  const fills = seriesById(option, "fills-long")!;
  expect(fills).toMatchObject({ symbol: "pin", itemStyle: { color: palette.fillLong } });
  const [entry, exit] = fills.data as Array<{ value: [number, number]; label: { show: boolean; formatter?: string; color?: string } }>;
  expect(entry.value).toEqual([Date.parse(taipei("08:47")), 44800]);
  expect(entry.label.show).toBe(false);
  expect(exit.value).toEqual([Date.parse(taipei("08:56")), 45040]);
  expect(exit.label).toMatchObject({ show: true, formatter: "+240 點", color: palette.pnlUp });

  // The stop: an amber solid line from the entry to the exit that closed the position, labelled with its price.
  const stop = seriesById(option, "stop")!;
  expect(stop.lineStyle).toMatchObject({ color: palette.warn, type: "solid" });
  expect(stop.endLabel).toMatchObject({ show: true, formatter: "停損 44,608" });
  const stopPoints = pointsOf(stop);
  expect(stopPoints[0]).toEqual([Date.parse(taipei("08:47")), 44608]);
  expect(stopPoints[stopPoints.length - 1]).toEqual([Date.parse(taipei("08:56")), 44608]);

  // Holding period and the day session are shaded behind the line.
  expect(seriesById(option, "holding")!.markArea!.data).toEqual([[{ xAxis: Date.parse(taipei("08:47")) }, { xAxis: Date.parse(taipei("08:56")) }]]);
  const bands = seriesById(option, "sessions")!.markArea!.data;
  expect(bands.map(([from]) => from.name)).toEqual(["日盤"]);

  // Broker-reported unrealized P&L is a sub-chart on the second grid; an unreported mark stays blank.
  const up = seriesById(option, "pnl-up")!;
  const down = seriesById(option, "pnl-down")!;
  expect([up.xAxisIndex, down.xAxisIndex]).toEqual([1, 1]);
  expect([up.lineStyle?.color, down.lineStyle?.color]).toEqual([palette.pnlUp, palette.pnlDown]);
  const at0850 = Date.parse(taipei("08:50"));
  expect(pointsOf(up).find(([at]) => at === at0850)?.[1]).toBeNull();
  expect(pointsOf(down).find(([at]) => at === at0850)?.[1]).toBeNull();

  // The grouped tooltip: price, stop, the signal and the fill, then the sub-chart; 0 is flagged as possibly unreported.
  const atEntry = sessionTooltip(model, Date.parse(taipei("08:47")));
  expect(atEntry).toContain("價格");
  expect(atEntry).toContain("停損");
  expect(atEntry).toContain("▲ 進場多單");
  expect(atEntry).toContain("進場多單 44,800");
  expect(atEntry).toContain("0 可能是券商沒有回報");
  expect(sessionTooltip(model, Date.parse(taipei("08:50")))).toContain("券商沒有回報");
  expect(sessionTooltip(model, Date.parse(taipei("08:53")))).toContain("此時沒有價格紀錄");
  expect(sessionTooltip(model, Date.parse(taipei("08:56")))).toContain("+240 點");
});

test("a short trade gets a ▼ signal and purple pins, and an open position's stop runs to the end", () => {
  const palette = readPaletteForTest();
  const model = sessionChartModel(sessionInput({
    contracts: -1,
    stopPrice: 45100,
    orders: [order("entry", "Sell", "08:47", 44800)],
    decision: { action: "enter", side: "sell", at: taipei("08:46"), source: "test" },
  }));
  const option = sessionPriceOption(model, palette) as unknown as OptionForTest;
  expect(seriesById(option, "signals")!.data).toEqual([expect.objectContaining({ symbolRotate: 180 })]);
  expect(seriesById(option, "fills-short")).toMatchObject({ name: "成交（空單）", symbol: "pin", itemStyle: { color: palette.fillShort } });
  expect(seriesById(option, "fills-long")).toBeUndefined();
  expect(model.stop).toEqual({ price: 45100, from: Date.parse(taipei("08:47")), to: model.end });
  // A loss on a short shows its minus sign in the loss colour.
  const closed = sessionPriceOption(sessionChartModel(sessionInput({
    orders: [order("entry", "Sell", "08:47", 44800), order("exit", "Buy", "08:56", 45040)],
    decision: null,
  })), palette) as unknown as OptionForTest;
  const exit = (seriesById(closed, "fills-short")!.data as Array<{ label: { formatter?: string; color?: string } }>)[1];
  expect(exit.label.formatter).toMatch(/^[-−]240 點$/);
  expect(exit.label.color).toBe(palette.pnlDown);
});

test("the cumulative chart option draws a dotted unrealized tail only while holding", () => {
  const palette = readPaletteForTest();
  const point = (trading_date: string, data_status: PerformancePoint["data_status"], net: number | null, trades: number | null, cumulative: number | null, day_evidence = evidenceOf(data_status)): PerformancePoint => ({
    trading_date, data_status, day_evidence, unknown_reason: null, realized_pnl_twd: net, fees_twd: null, net_realized_pnl_twd: net, cumulative_net_realized_pnl_twd: cumulative, verified_trades: trades, partial_records: null,
  });
  // v2 lists trading days only: Friday, Monday, Tuesday, and Wednesday still to come.
  const daily = [point("2026-08-21", "complete", 1200, 1, 1200), point("2026-08-24", "partial", null, null, null), point("2026-08-25", "complete", -400, 1, 800),
    point("2026-08-26", "empty", null, null, null, "future")];
  type Cumulative = { xAxis: { data: string[] }; series: Array<{ id: string; step?: string; connectNulls: boolean; lineStyle: { color: string; type?: string }; data: unknown[] }>; tooltip: { formatter: (params: unknown) => string } };
  const flat = cumulativePnlOption(daily, palette, 0) as unknown as Cumulative;
  expect(flat.series.map(series => series.id)).toEqual(["cumulative"]);
  expect(flat.series[0]).toMatchObject({ step: "end", lineStyle: { color: palette.price } });
  const holding = cumulativePnlOption(daily, palette, 3680) as unknown as Cumulative;
  expect(holding.xAxis.data.at(-1)).toBe("現在");
  const tail = holding.series.find(series => series.id === "tail")!;
  expect(tail).toMatchObject({ connectNulls: true, lineStyle: { type: "dotted", color: palette.pnlUp } });
  // From the last reliable value (08/25, +800) to 現在 at +800 + 3,680 (the day still to come
  // is off the axis); only the tail's end has a dot.
  expect(holding.xAxis.data).toEqual(["2026-08-21", "2026-08-24", "2026-08-25", "現在"]);
  expect(tail.data).toEqual([null, null, 800, expect.objectContaining({ value: 4480, symbol: "circle" })]);
  expect(holding.tooltip.formatter([{ dataIndex: 3, seriesId: "tail" }])).toContain("未實現不是已實現");
});

test("the unrealized sub-chart is red above zero and green below, the two meeting at each zero crossing", () => {
  const palette = readPaletteForTest();
  const marks: Array<[string, number | null]> = [["09:00", 300], ["09:01", -100], ["09:02", -500], ["09:03", 0], ["09:04", 200], ["09:05", null], ["09:06", -50]];
  const option = sessionPriceOption(sessionChartModel(sessionInput({
    points: marks.map(([clock, pnl]) => ({ at: taipei(clock), price_twd: 45000, unrealized_pnl_twd: pnl })),
  })), palette) as unknown as OptionForTest;
  const up = pointsOf(seriesById(option, "pnl-up"));
  const down = pointsOf(seriesById(option, "pnl-down"));
  expect(seriesById(option, "pnl-up")!.lineStyle!.color).toBe(palette.pnlUp);
  expect(seriesById(option, "pnl-down")!.lineStyle!.color).toBe(palette.pnlDown);
  expect(up.every(([, value]) => value === null || value >= 0)).toBe(true);
  expect(down.every(([, value]) => value === null || value <= 0)).toBe(true);
  // +300 at 09:00 to −100 at 09:01 crosses zero three quarters of the way: both halves end there.
  const crossing = Date.parse(taipei("09:00")) + 45_000;
  expect(up).toContainEqual([crossing, 0]);
  expect(down).toContainEqual([crossing, 0]);
  // The zero mark at 09:03 joins the green half before it and the red half after it.
  expect(up).toContainEqual([Date.parse(taipei("09:03")), 0]);
  expect(down).toContainEqual([Date.parse(taipei("09:03")), 0]);
  // An unreported mark is blank in both halves, never 0.
  const at0905 = Date.parse(taipei("09:05"));
  expect(up.find(([at]) => at === at0905)?.[1]).toBeNull();
  expect(down.find(([at]) => at === at0905)?.[1]).toBeNull();
});

test("an exit of a position entered on an earlier day takes its points from the trade record, in the profit colour", () => {
  const palette = readPaletteForTest();
  const trade = { id: "swing", trading_date: "2026-08-26", direction: "long", side: "buy", entry_at: "2026-08-21T10:05:00+08:00", entry_price_twd: 44868,
    exit_at: taipei("13:15"), exit_price_twd: 45280 } as HistoricalTrade;
  const option = sessionPriceOption(sessionChartModel(sessionInput({
    orders: [order("exit", "Sell", "13:15", 45280)], decision: null, trades: [trade], holdingSince: "2026-08-21T10:05:00+08:00",
  })), palette) as unknown as OptionForTest;
  const [exit] = seriesById(option, "fills-long")!.data as Array<{ label: { formatter?: string; color?: string; backgroundColor?: string } }>;
  expect(exit.label).toMatchObject({ formatter: "+412 點", color: palette.pnlUp, backgroundColor: palette.panel });
});

test("zoom keeping: the viewer's window survives a redraw of the same date; the full view is not a window", () => {
  expect(currentZoom([{ start: 0, end: 100 }, { start: 0, end: 100 }])).toBeNull();
  expect(currentZoom(undefined)).toBeNull();
  expect(currentZoom([{ start: 20, end: 55.5 }])).toEqual({ start: 20, end: 55.5 });
  const option = { series: [], dataZoom: [{ type: "inside" }, { type: "slider" }], media: [] } as unknown as ChartOption;
  const kept = keepZoom(option, { start: 20, end: 55.5 }) as { dataZoom: Array<{ type: string; start: number; end: number }>; media: unknown };
  expect(kept.dataZoom).toEqual([{ type: "inside", start: 20, end: 55.5 }, { type: "slider", start: 20, end: 55.5 }]);
  // A copy: ECharts consumes `media` from the object it is given.
  expect(kept).not.toBe(option);
  expect(kept.media).toBe(option.media);
  expect(keepZoom(option, null).dataZoom).toBe(option.dataZoom);
  expect([zoomText(null), zoomText({ start: 20, end: 55.5 })]).toEqual(["full", "20.00-55.50"]);
});

test("an event time is the clock alone on the same day, otherwise the full date", () => {
  const now = Date.parse("2026-08-26T15:00:00+08:00");
  expect(formatEventTime("2026-08-26T09:04:00+08:00", now)).toBe("09:04");
  expect(formatEventTime("2026-08-25T09:04:00+08:00", now)).toBe("2026/08/25 09:04");
  // 23:30 the evening before in Taipei is another day, even though it is the same UTC date.
  expect(formatEventTime("2026-08-25T23:30:00+08:00", Date.parse("2026-08-26T00:10:00+08:00"))).toBe("2026/08/25 23:30");
  expect(formatEventTime(null, now)).toBe("—");
});

test("the trend axis lists recorded trading days: a day before the model ledger with evidence stays, a day still to come does not", () => {
  const point = (trading_date: string, data_status: PerformancePoint["data_status"], day_evidence: PerformancePoint["day_evidence"]): PerformancePoint => ({
    trading_date, data_status, day_evidence, unknown_reason: day_evidence === "unknown" ? "day_not_closed" : null, realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null,
    cumulative_net_realized_pnl_twd: null, verified_trades: null, partial_records: null,
  });
  const daily = [point("2026-08-19", "empty", "pre_ledger"), point("2026-08-20", "unavailable", "pre_ledger"), point("2026-08-21", "complete", "idle_flat"),
    point("2026-08-24", "unknown", "unknown"), point("2026-08-25", "partial", "in_progress"), point("2026-08-26", "empty", "future")];
  expect(recordedDays(daily).map(day => day.trading_date)).toEqual(["2026-08-20", "2026-08-21", "2026-08-24", "2026-08-25"]);
});

// Performance days for the bucket charts: a class, a net and a trade count.
const performanceDay = (trading_date: string, day_evidence: PerformancePoint["day_evidence"], net: number | null, trades: number | null = null,
  data_status: PerformancePoint["data_status"] = "complete", unknown_reason: string | null = null): PerformancePoint => ({
  trading_date, data_status, day_evidence, unknown_reason, realized_pnl_twd: net, fees_twd: null, net_realized_pnl_twd: net, cumulative_net_realized_pnl_twd: null,
  verified_trades: trades, partial_records: null,
});
// Six weeks: a flat week, a profit, a loss, two unknown weeks (the first unknown day starts the
// cascade) and a week of a known day after it with today in progress, cut by the window end.
const weekDays = [
  ...["2026-07-27", "2026-07-28", "2026-07-29", "2026-07-30", "2026-07-31"].map(date => performanceDay(date, "idle_flat", 0, 0)),
  performanceDay("2026-08-03", "closed", 1200, 1), performanceDay("2026-08-04", "closed", -400, 1),
  performanceDay("2026-08-10", "closed", -900, 1),
  performanceDay("2026-08-17", "unknown", null, null, "unknown", "day_not_closed"),
  performanceDay("2026-08-24", "unknown", null, null, "unknown", "non_portfolio_trading_evidence"),
  performanceDay("2026-08-31", "closed", 500, 1, "partial"), performanceDay("2026-09-01", "in_progress", null, null, "partial"),
];
const weekContext: BucketContext = { firstUnknown: "2026-08-17", from: "2026-07-27", to: "2026-09-01" };
type TrendForTest = {
  xAxis: { data: string[] };
  tooltip: { formatter: (params: unknown) => string };
  series: Array<{ id: string; type: string; symbol?: string; yAxisIndex?: number; label?: { show?: boolean }; data: unknown[];
    markArea?: { data: Array<[{ xAxis: string; name?: string }, { xAxis: string }]> } }>;
};

test("the P&L bars: Taiwan colours by value, no bar for an unknown bucket, a light dashed partial bucket and one grey band per run of unknown buckets", () => {
  const palette = readPaletteForTest();
  const buckets = pnlBuckets(weekDays, "week", weekContext);
  expect(buckets.map(bucket => bucket.status)).toEqual(["complete", "complete", "complete", "unknown", "unknown", "partial"]);
  const option = pnlTrendOption(buckets, "week", palette) as unknown as TrendForTest;
  expect(option.xAxis.data).toEqual(["2026-07-27", "2026-08-03", "2026-08-10", "2026-08-17", "2026-08-24", "2026-08-31"]);
  const net = option.series.find(series => series.id === "net")!;
  expect(net.type).toBe("bar");
  const items = net.data as Array<{ value: number; itemStyle: Record<string, unknown> } | null>;
  // A known 0 is drawn as 0 in the neutral colour; an unknown week draws nothing.
  expect(items.map(item => item?.itemStyle.color ?? null)).toEqual([palette.muted, palette.pnlUp, palette.pnlDown, null, null, palette.pnlUp]);
  expect(items.map(item => item?.value ?? null)).toEqual([0, 800, -900, null, null, 500]);
  expect(items[5]!.itemStyle).toMatchObject({ opacity: 0.45, borderType: "dashed", borderColor: palette.pnlUp });
  expect(items[1]!.itemStyle.opacity).toBeUndefined();
  // The two unknown weeks are one band on the bar series, so it spans whole categories.
  expect(net.markArea!.data).toEqual([[expect.objectContaining({ xAxis: "2026-08-17", name: "未知" }), { xAxis: "2026-08-24" }]]);
  // No bar labels: the values are in the tooltip, the label and the table.
  expect(option.series.every(series => !series.label?.show)).toBe(true);
  // Complete trades are grey dots on the left axis; an unknown count is blank, not 0.
  const count = option.series.find(series => series.id === "count")!;
  expect(count).toMatchObject({ type: "scatter", symbol: "rect", yAxisIndex: 1 });
  expect(count.data).toEqual([0, 2, 1, null, null, 1]);
  expect(describePnlTrend(buckets, "week")).toBe("每週淨損益，共 6 個期間：已確認 3、部分 1、未知 2；最近 08/31–09/04 部分 +500 TWD");
});

test("the P&L bar tooltip names each status and partial reason", () => {
  const palette = readPaletteForTest();
  const buckets = pnlBuckets(weekDays, "week", weekContext);
  const option = pnlTrendOption(buckets, "week", palette) as unknown as TrendForTest;
  const tooltip = (index: number) => option.tooltip.formatter([{ dataIndex: index }]);
  expect(tooltip(1)).toContain("2026/08/03–08/07");
  expect(tooltip(1)).toContain("+800 TWD");
  expect(tooltip(1)).toContain("已確認 2/2 日");
  expect(tooltip(3)).toContain("未知");
  expect(tooltip(3)).toContain("— (無可靠資料)");
  expect(tooltip(3)).toContain("含無法確認日：交易日未結算");
  expect(tooltip(4)).toContain("含無法確認日：當日有模型帳本以外的交易");
  for (const text of ["部分", "已確認 1/2 日", "今日進行中不計", "第一個未知日之後（部分）", "區間只含 08/31–09/01"]) expect(tooltip(5)).toContain(text);
  // Pre-ledger days in a week with known days, and buckets of in-progress or pre-ledger days only.
  const [ledgerStart, inProgress] = pnlBuckets([performanceDay("2026-07-06", "pre_ledger", null, null, "unavailable"), performanceDay("2026-07-07", "closed", 300, 1),
    performanceDay("2026-07-13", "in_progress", null, null, "partial")], "week", { firstUnknown: null, from: "2026-07-06", to: "2026-07-17" });
  expect(bucketTooltip(ledgerStart)).toContain("帳本開始前 1 日不計");
  expect(bucketTooltip(inProgress)).toContain("進行中");
  const [preLedger] = pnlBuckets([performanceDay("2026-07-06", "pre_ledger", null, null, "unavailable")], "month", { firstUnknown: null, from: "2026-07-01", to: "2026-07-31" });
  expect(preLedger.status).toBe("pre_ledger");
  expect(bucketTooltip(preLedger)).toContain("2026 年 7 月");
  expect(bucketTooltip(preLedger)).toContain("帳本前");
  // A custom range past today: the week's days to come count in its days and name why it is partial.
  const [running] = pnlBuckets([performanceDay("2026-10-19", "closed", 100, 1), performanceDay("2026-10-20", "closed", 200, 1), performanceDay("2026-10-21", "closed", -50, 1),
    performanceDay("2026-10-22", "future", null, null, "empty"), performanceDay("2026-10-23", "future", null, null, "empty")], "week", { firstUnknown: null, from: "2026-10-19", to: "2026-10-23" });
  expect(bucketStatusText(running)).toBe("部分（期間尚未結束）");
  for (const text of ["部分", "已確認 3/5 日", "尚未到的 2 日不計"]) expect(bucketTooltip(running)).toContain(text);
});

test("rendered on a thinned day axis, a one-day band spans its own category and a band never reaches into its neighbour", () => {
  const palette = readPaletteForTest();
  // 37 weekdays from 07/06, as in the 1440px 日 view: two before the ledger, one unknown day (index 26) among known days.
  const dates = Array.from({ length: 60 }, (_, index) => new Date(Date.UTC(2026, 6, 6) + index * 86_400_000).toISOString().slice(0, 10))
    .filter(date => ![0, 6].includes(new Date(date + "T00:00:00Z").getUTCDay())).slice(0, 37);
  const days = dates.map((date, index) => index < 2 ? performanceDay(date, "pre_ledger", null, null, "unavailable")
    : index === 26 ? performanceDay(date, "unknown", null, null, "unknown", "day_not_closed") : performanceDay(date, "closed", index % 3 === 0 ? 0 : index % 2 ? 300 : -400, 1));
  const buckets = pnlBuckets(days, "day", { firstUnknown: dates[26], from: dates[0], to: dates[36] });
  expect(buckets.map(bucket => bucket.status).filter(status => status !== "complete" && status !== "partial")).toEqual(["pre_ledger", "pre_ledger", "unknown"]);
  const width = 472;
  const chart = init(null, null, { renderer: "svg", ssr: true, width, height: 300 });
  chart.setOption(pnlTrendOption(buckets, "day", palette));
  const svg = chart.renderToSVGString();
  chart.dispose();
  const bands = [...svg.matchAll(new RegExp('<polygon points="([^"]+)" fill="' + palette.line + '"', "g"))].map(match => {
    const xs = match[1].split(" ").map(Number).filter((_, index) => index % 2 === 0);
    return [Math.min(...xs), Math.max(...xs)];
  }).sort((left, right) => left[0] - right[0]);
  const category = (width - 34 - 68) / buckets.length;
  expect(bands).toHaveLength(2);
  // The pre-ledger band ends where the first known day's category starts.
  expect(Math.abs(bands[0][0] - 34)).toBeLessThanOrEqual(1);
  expect(Math.abs(bands[0][1] - (34 + 2 * category))).toBeLessThanOrEqual(1);
  // The unknown day's band covers exactly its own category.
  expect(Math.abs(bands[1][0] - (34 + 26 * category))).toBeLessThanOrEqual(1);
  expect(Math.abs(bands[1][1] - bands[1][0] - category)).toBeLessThanOrEqual(1);
});

test("rendered, an unknown bucket's grey band spans its whole category", () => {
  const palette = readPaletteForTest();
  // One unknown week among five (the 08-24 week is left out).
  const buckets = pnlBuckets(weekDays.filter(day => day.trading_date !== "2026-08-24"), "week", weekContext);
  expect(buckets.map(bucket => bucket.status)).toEqual(["complete", "complete", "complete", "unknown", "partial"]);
  const chart = init(null, null, { renderer: "svg", ssr: true, width: 400, height: 300 });
  chart.setOption(pnlTrendOption(buckets, "week", palette));
  const svg = chart.renderToSVGString();
  chart.dispose();
  const band = new RegExp('<polygon points="([^"]+)" fill="' + palette.line + '"').exec(svg);
  expect(band).not.toBeNull();
  const xs = band![1].split(" ").map(Number).filter((_, index) => index % 2 === 0);
  // The plot is 400 px less the count axis (34) and the value axis (68), split into five categories.
  const category = (400 - 34 - 68) / buckets.length;
  expect(Math.abs(Math.max(...xs) - Math.min(...xs) - category)).toBeLessThanOrEqual(1);
  // It covers the fourth category, where the unknown week would stand.
  expect(Math.abs(Math.min(...xs) - (34 + 3 * category))).toBeLessThanOrEqual(1);
});

// A model equity window of five points with one missed observation.
const at0826 = (clock: string) => Date.parse(`2026-08-26T${clock}:00+08:00`);
function equityResponse(): PortfolioEquityResponse {
  const point = (clock: string, equity: number | null, drawdown: number | null, pct: number | null, basis: EquityPoint["basis"] = "verified_snapshot"): EquityPoint => ({
    at: new Date(at0826(clock)).toISOString(), trading_date: "2026-08-26", kind: equity === null ? "gap" : "observation", basis: equity === null ? null : basis,
    equity_twd: equity, drawdown_twd: drawdown, drawdown_pct: pct,
  });
  const points = [point("09:00", 201000, 0, 0), point("09:01", 200500, 500, 0.25), point("09:04", null, null, null), point("09:10", 200800, 200, 0.1, "flat_realized"), point("09:11", 201200, 0, 0)];
  const summary = { end_equity_twd: 201200, end_at: points[4].at, end_status: "current", max_drawdown_twd: 500, max_drawdown_status: "lower_bound", observation_count: 4, missed_gap_count: 1 } as Partial<EquitySummary>;
  return {
    schema_version: 2, mode: "paper", generated_at: points[4].at, evidence_as_of: points[4].at, data_status: "partial", unknown_fields: ["equity.missed_observation_gap"],
    integrity: { chain: "verified", ledger: "verified", evidence_tail_sequence: 1, untrusted_from_sequence: null, reason: null },
    basis: "model_320k", model_capital_twd: 320000,
    window: { range: "today", from: "2026-08-26", to: "2026-08-26", ledger_start_trading_date: "2026-07-06", date_basis: "cycle_trading_day" },
    summary: summary as EquitySummary, points,
    downsampling: { method: "m4_with_drawdown", status: "within_budget", source_points: 5, returned_points: 5, max_points: 500, applied: false },
  };
}

test("the model equity option breaks both lines at a gap, draws the drawdown below zero in the loss colour and the capital line at 320,000, without zoom", () => {
  const palette = readPaletteForTest();
  const equity = equityResponse();
  const option = modelEquityOption(equity, palette) as unknown as OptionForTest & { dataZoom?: unknown };
  expect(option.grid).toHaveLength(2);
  expect(option.axisPointer.link).toEqual([{ xAxisIndex: "all" }]);
  const line = pointsOf(seriesById(option, "equity"));
  const drawdown = pointsOf(seriesById(option, "drawdown"));
  expect(line.map(([, value]) => value)).toEqual([201000, 200500, null, 200800, 201200]);
  expect(drawdown[2]).toEqual([at0826("09:04"), null]);
  expect(seriesById(option, "equity")!.connectNulls).toBe(false);
  expect(seriesById(option, "drawdown")!.connectNulls).toBe(false);
  expect(seriesById(option, "drawdown")!.xAxisIndex).toBe(1);
  expect(drawdown.every(([, value]) => value === null || value <= 0)).toBe(true);
  expect(drawdown[1]).toEqual([at0826("09:01"), -500]);
  const drawdownSeries = seriesById(option, "drawdown") as SeriesForTest & { areaStyle?: { color?: string } };
  expect([drawdownSeries.lineStyle?.color, drawdownSeries.areaStyle?.color]).toEqual([palette.pnlDown, palette.pnlDown]);
  const capital = seriesById(option, "capital")!;
  expect(capital.data).toEqual([[at0826("09:00"), 320000], [at0826("09:11"), 320000]]);
  expect(capital.lineStyle?.type).toBe("dashed");
  expect(capital.endLabel).toMatchObject({ show: true, formatter: "模型資金 320,000" });
  expect(option.dataZoom).toBeUndefined();
  const tooltip = (option as unknown as { tooltip: { formatter: (params: unknown) => string } }).tooltip.formatter;
  expect(tooltip([{ axisValue: at0826("09:04") }])).toContain("漏觀測（斷線）");
  const atPoint = tooltip([{ axisValue: at0826("09:01") }]);
  for (const text of ["200,500 TWD", "帳戶快照", "500 TWD · 0.25%"]) expect(atPoint).toContain(text);
  expect(tooltip([{ axisValue: at0826("09:10") }])).toContain("空手·帳本已實現");
  expect(describeModelEquity(equity)).toBe("模型權益 2026-08-26 至 2026-08-26：4 個觀測，期末 201,200 TWD（目前），本區間最大回撤 至少 500 TWD（下限），漏觀測 1 段");
});

test("the P&L distribution colours each bin by its side of 0, labels every bin uniquely and gives each bin's range and share", () => {
  const palette = readPaletteForTest();
  const bins = histogramBins([-1500, -200, 0, 0, 300, 2600]);
  type DistributionForTest = { xAxis: { data: string[] }; tooltip: { formatter: (params: unknown) => string }; series: Array<{ id: string; type: string; data: Array<{ value: number; itemStyle: { color: string } }> }> };
  const option = pnlDistributionOption(bins, palette) as unknown as DistributionForTest;
  expect(option.xAxis.data).toEqual(bins.map(binLabel));
  expect(new Set(option.xAxis.data).size).toBe(bins.length);
  const [bars] = option.series;
  expect(bars).toMatchObject({ id: "count", type: "bar" });
  expect(bars.data.map(item => item.itemStyle.color)).toEqual(bins.map(bin => (bin.kind === "loss" ? palette.pnlDown : bin.kind === "profit" ? palette.pnlUp : palette.muted)));
  expect(bars.data.map(item => item.value)).toEqual(bins.map(bin => bin.count));
  const flat = bins.findIndex(bin => bin.kind === "flat");
  expect(option.tooltip.formatter([{ dataIndex: flat }])).toMatch(/淨損益 = 0[\s\S]*2 筆[\s\S]*占 33.33%/);
  expect(option.tooltip.formatter([{ dataIndex: flat + 1 }])).toContain("0 < 淨損益 < +500");
  expect(option.tooltip.formatter([{ dataIndex: 0 }])).toContain("−1,500 ≤ 淨損益 < −1,000");
  expect(describePnlDistribution(bins)).toBe("逐筆淨損益分布，每格 500 TWD：虧損 2 筆、= 0 2 筆、獲利 2 筆；最多的一格 淨損益 = 0，2 筆");
});

test("the trade scatter draws a long as a circle and a short as a diamond in the Taiwan colours, with item tooltips", () => {
  const palette = readPaletteForTest();
  const trade = (id: string, direction: string, exit: string | null, net: number) => ({ id, direction, side: null, exit_at: exit === null ? null : taipei(exit), net_pnl_twd: net,
    strategy_id: "fixture-strategy", strategy_version: "1.0.0", contract: "TMF202609", exit_reason: "protective_stop", holding_trading_days: 1 }) as unknown as HistoricalTrade;
  const trades = [trade("a", "long", "10:00", 500), trade("b", "short", "11:00", -300), trade("c", "long", "12:00", 0), trade("d", "short", null, 900)];
  type ScatterForTest = { tooltip: { trigger: string; formatter: (params: unknown) => string }; series: Array<{ id: string; symbol: string; data: Array<{ value: [number, number]; itemStyle: { color: string } }> }> };
  const option = tradeScatterOption(trades, palette) as unknown as ScatterForTest;
  expect(option.series.map(series => [series.id, series.symbol])).toEqual([["long", "circle"], ["short", "diamond"]]);
  expect(option.series.some(series => series.symbol === "triangle")).toBe(false);
  const [long, short] = option.series;
  expect(long.data.map(item => item.itemStyle.color)).toEqual([palette.pnlUp, palette.muted]);
  expect(short.data.map(item => item.itemStyle.color)).toEqual([palette.pnlDown]);
  // A trade without an exit time is not drawn.
  expect(short.data).toHaveLength(1);
  expect(short.data[0].value).toEqual([Date.parse(taipei("11:00")), -300]);
  expect(option.tooltip.trigger).toBe("item");
  const text = option.tooltip.formatter({ seriesId: "short", dataIndex: 0 });
  for (const part of ["空單", "TMF202609", "-300 TWD", "保護性停損", "1 日"]) expect(text).toContain(part);
  expect(describeTradeScatter(trades)).toBe("逐筆交易的出場時間與扣費後淨損益，共 3 筆：獲利 1 筆、虧損 1 筆，最佳 +500 TWD，最差 -300 TWD");
});

test("trade levels: pins at the ledger's recorded times, the exit labelled by its net, a stop segment only between two pins, and no price or entry-price line", () => {
  const palette = readPaletteForTest();
  const trade = (id: string, fields: Partial<HistoricalTrade>) => ({ id, source: "portfolio_ledger", lifecycle: "closed", direction: "long", side: "Buy",
    entry_trading_date: "2026-08-26", exit_trading_date: "2026-08-26", entry_recorded_at: null, entry_authorized_at: null, entry_price_twd: 45000,
    exit_at: null, exit_price_twd: null, stop_price_twd: 44600, net_pnl_twd: null, ...fields }) as unknown as HistoricalTrade;
  const trades = [
    // Opened and closed today: entry confirmed, exit filled, so the stop is a segment.
    trade("round", { entry_recorded_at: taipei("09:01"), entry_authorized_at: taipei("09:00"), exit_at: taipei("10:30"), exit_price_twd: 45120, net_pnl_twd: 1040 }),
    // Only authorized (no confirmation time), still open: an authorized entry pin and a stop tick.
    trade("authorized", { lifecycle: "open", direction: "short", side: "Sell", entry_authorized_at: taipei("11:00"), entry_price_twd: 45200, stop_price_twd: 45600, exit_trading_date: null }),
    // Carried in from an earlier day and closed at a loss: no entry pin, a stop tick at the exit.
    trade("carried", { entry_trading_date: "2026-08-25", entry_recorded_at: "2026-08-25T10:00:00+08:00", exit_at: taipei("12:00"), exit_price_twd: 44700, net_pnl_twd: -3160 }),
    // Not a model-ledger row: never drawn.
    trade("legacy", { source: "runtime_evidence", entry_recorded_at: taipei("09:30"), exit_at: taipei("09:40"), exit_price_twd: 45100, net_pnl_twd: 900 }),
  ];
  const model = tradeLevelsModel(trades, "2026-08-26");
  expect(model.pins.map(pin => [pin.tradeId, pin.kind, pin.at, pin.price])).toEqual([
    ["round", "entry_confirmed", at0826("09:01"), 45000], ["round", "exit", at0826("10:30"), 45120],
    ["authorized", "entry_authorized", at0826("11:00"), 45200], ["carried", "exit", at0826("12:00"), 44700],
  ]);
  expect(model.pins.find(pin => pin.tradeId === "carried")).toMatchObject({ points: -300, netTwd: -3160 });
  expect(model.stops).toEqual([
    { from: at0826("09:01"), to: at0826("10:30"), price: 44600, tradeId: "round" },
    { from: at0826("11:00"), to: null, price: 45600, tradeId: "authorized" },
    { from: at0826("12:00"), to: null, price: 44600, tradeId: "carried" },
  ]);
  // The axis frames the pins with at least 30 minutes on each side; nothing is drawn across it.
  expect([model.start, model.end]).toEqual([at0826("08:31"), at0826("12:30")]);

  type LevelsForTest = { dataZoom?: unknown; tooltip: { trigger: string; formatter: (params: unknown) => string };
    series: Array<{ id: string; type: string; symbol?: string; data: Array<[number, number] | { value: [number, number]; label?: { formatter: string; color: string; borderColor: string } }>; endLabel?: { show: boolean; formatter: string }; lineStyle?: { type: string; color: string } }> };
  const option = tradeLevelsOption(model, palette) as unknown as LevelsForTest;
  expect(option.series.map(series => series.id)).toEqual(["entries-long", "entries-short", "exits", "stop-round", "stop-ticks"]);
  expect(option.series.some(series => /price|entry-level/.test(series.id))).toBe(false);
  const lines = option.series.filter(series => series.type === "line");
  expect(lines.map(series => series.id)).toEqual(["stop-round"]);
  for (const line of lines) {
    expect(line.endLabel).toMatchObject({ show: true, formatter: "停損 44,600" });
    expect(line.data.filter(point => Array.isArray(point) && point[1] !== null)).toHaveLength(2);
    expect(line.lineStyle).toMatchObject({ type: "dashed", color: palette.warn });
  }
  const exits = option.series.find(series => series.id === "exits")!.data as Array<{ value: [number, number]; label: { formatter: string; color: string; borderColor: string } }>;
  expect(exits.map(item => item.label.formatter)).toEqual(["+1,040 TWD", "-3,160 TWD"]);
  expect(exits.map(item => [item.label.color, item.label.borderColor])).toEqual([[palette.pnlUp, palette.pnlUp], [palette.pnlDown, palette.pnlDown]]);
  const ticks = option.series.find(series => series.id === "stop-ticks")!;
  expect(ticks.symbol).toBe("rect");
  expect(option.dataZoom).toBeUndefined();
  expect(option.tooltip.trigger).toBe("item");
  expect(option.tooltip.formatter({ seriesId: "entries-long", dataIndex: 0 })).toMatch(/^開倉確認 09:01 · 多單 · 45,000 點（成交時間未保存）$/);
  expect(option.tooltip.formatter({ seriesId: "entries-short", dataIndex: 0 })).toMatch(/^授權時間 11:00（非確認、非成交） · 空單 · 45,200 點$/);
  expect(option.tooltip.formatter({ seriesId: "exits", dataIndex: 1 })).toBe("出場成交 12:00 · 44,700 點 · 毛 -300 點 · 淨 -3,160 TWD");
  expect(levelTooltip(model.pins[1])).toBe("出場成交 10:30 · 45,120 點 · 毛 +120 點 · 淨 +1,040 TWD");
  const label = describeTradeLevels(model);
  for (const part of ["不畫價格線", "出場 45,120（10:30） 毛 +120 點 淨 +1,040 TWD", "停損 44,600（09:01–10:30）", "停損 44,600（12:00）"]) expect(label).toContain(part);

  // A day whose only trade is not on the model ledger has nothing to draw.
  expect(tradeLevelsModel([trades[3]], "2026-08-26").pins).toEqual([]);

  // A trade whose direction is not recorded: a neutral entry pin of its own, never long or short, and no gross points.
  const unknown = tradeLevelsModel([trade("unknown", { direction: null, side: null, entry_recorded_at: taipei("09:05"), exit_at: taipei("09:50"), exit_price_twd: 45080, net_pnl_twd: 640 })], "2026-08-26");
  expect(unknown.pins.map(pin => [pin.kind, pin.direction, pin.points])).toEqual([["entry_confirmed", null, null], ["exit", null, null]]);
  const neutral = tradeLevelsOption(unknown, palette) as unknown as LevelsForTest & { series: Array<{ name: string; itemStyle?: { color: string } }> };
  expect(neutral.series.map(series => series.id)).toEqual(["entries-unknown", "exits", "stop-unknown"]);
  expect(neutral.series[0]).toMatchObject({ name: "進場（方向未確認）", itemStyle: { color: palette.muted } });
  expect(neutral.tooltip.formatter({ seriesId: "entries-unknown", dataIndex: 0 })).toBe("開倉確認 09:05 · 方向未確認 · 45,000 點（成交時間未保存）");
  expect(neutral.tooltip.formatter({ seriesId: "exits", dataIndex: 0 })).toBe("出場成交 09:50 · 45,080 點 · 毛 — 點 · 淨 +640 TWD");
  expect(describeTradeLevels(unknown)).toContain("進場方向未確認 45,000（開倉確認 09:05）");
});
