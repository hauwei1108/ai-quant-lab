import { cumulativePnlOption } from "../src/charts/options/cumulative-pnl";
import { pnlTrendOption, recordedDays } from "../src/charts/options/pnl-trend";
import { sessionChartModel, sessionPriceOption, sessionTooltip, type SessionPriceInput } from "../src/charts/options/session-price";
import { currentZoom, keepZoom, zoomText } from "../src/charts/zoom";
import type { ChartOption } from "../src/charts/echarts";
import { formatEventTime } from "../src/format";
import type { HistoricalTrade, PerformancePoint, SessionOrderView } from "../src/types";
import { expect, readPaletteForTest, test } from "./support";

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

test("performance chart options: recorded days with grey count bars, and a dotted unrealized tail only while holding", () => {
  const palette = readPaletteForTest();
  const point = (trading_date: string, data_status: PerformancePoint["data_status"], net: number | null, trades: number | null, cumulative: number | null, day_evidence = evidenceOf(data_status)): PerformancePoint => ({
    trading_date, data_status, day_evidence, unknown_reason: null, realized_pnl_twd: net, fees_twd: null, net_realized_pnl_twd: net, cumulative_net_realized_pnl_twd: cumulative, verified_trades: trades, partial_records: null,
  });
  // v2 lists trading days only: Friday, Monday, Tuesday, and Wednesday still to come.
  const daily = [point("2026-08-21", "complete", 1200, 1, 1200), point("2026-08-24", "partial", null, null, null), point("2026-08-25", "complete", -400, 1, 800),
    point("2026-08-26", "empty", null, null, null, "future")];
  type Trend = { xAxis: { data: string[] }; yAxis: Array<{ position: string }>; series: Array<{ id: string; type: string; yAxisIndex?: number; data: Array<number | { value: number; itemStyle: { color: string } } | null>; itemStyle?: { color?: string } }> };
  const trend = pnlTrendOption(daily, palette) as unknown as Trend;
  // Only recorded days are on the axis; an unknown P&L and an unknown count stay blank, not 0.
  expect(trend.xAxis.data).toEqual(["2026-08-21", "2026-08-24", "2026-08-25"]);
  const [bars, line] = trend.series;
  expect([bars.type, bars.yAxisIndex, bars.itemStyle?.color]).toEqual(["bar", 1, palette.muted]);
  expect(bars.data).toEqual([1, null, 1]);
  expect(line.type).toBe("line");
  expect(line.data[1]).toBeNull();
  expect((line.data[0] as { itemStyle: { color: string } }).itemStyle.color).toBe(palette.pnlUp);
  expect((line.data[2] as { itemStyle: { color: string } }).itemStyle.color).toBe(palette.pnlDown);
  expect(trend.yAxis.map(axis => axis.position)).toEqual(["right", "left"]);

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
