import { formatClock, formatMoney, formatNumber, formatSignedNumber, formatTime, grossPoints, sideSign } from "../../format";
import type { DecisionSummary, HistoricalTrade, SessionOrderView, SessionPricePoint } from "../../types";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import {
  axisValueOf, legendFrame, markersOf, narrowMedia, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis, zoomControls,
  type LegendEntry,
} from "./frame";

// The session price chart, FreqUI's main chart for our evidence: 60-second broker
// marks while a position is held, the decision signal, the fills, the stop, the
// holding period and the exchange sessions, with the broker-reported unrealized
// P&L in a sub-chart on the same time axis. Nothing is interpolated or invented:
// a missed poll breaks the line and an unreported P&L stays blank.

export interface SessionPriceInput {
  points: SessionPricePoint[];
  stopPrice: number | null;
  holdingSince: string | null;
  /** The last reconciled position; null is unknown, never flat. */
  contracts: number | null;
  orders: SessionOrderView[];
  decision: DecisionSummary | null | undefined;
  trades: HistoricalTrade[];
}

type Direction = 1 | -1;
type Point = [number, number | null];

export interface Signal { at: number; direction: Direction }
export interface Fill { at: number; price: number; effect: "entry" | "exit"; direction: Direction | null; points: number | null }
export interface SessionBand { from: number; to: number; kind: "day" | "night" }

export interface SessionChartModel {
  /** Marks in time order; empty when no price was recorded. */
  prices: Array<[number, number]>;
  pnl: Point[];
  signals: Signal[];
  fills: Fill[];
  /** The protective stop, drawn from the entry (or the first mark of a carried position) until the exit or the chart's end. */
  stop: { price: number; from: number; to: number } | null;
  holding: Array<[number, number]>;
  sessions: SessionBand[];
  start: number;
  end: number;
}

const minute = 60_000;
/** Polls are 60 s apart; a longer silence than this is a gap, drawn as a break. */
export const priceGapMilliseconds = 2 * minute;
// A marker or a mark belongs to the crosshair position when it is this close.
const nearMilliseconds = 90_000;

const instant = (value: string | null | undefined) => {
  const parsed = value ? Date.parse(value) : Number.NaN;
  return Number.isFinite(parsed) ? parsed : null;
};

const directionLabel = (direction: Direction | null) => (direction === 1 ? "多單" : direction === -1 ? "空單" : "方向未確認");

// TAIFEX sessions in exchange time (UTC+8, no daylight saving): day 08:45-13:45,
// night 15:00-05:00. A band is drawn only where a mark was recorded inside it, so a
// closed day never gets one.
const hour = 3_600_000;
const taipeiOffset = 8 * hour;
const day = 24 * hour;
/** The night session runs 15:00 to 05:00 the next morning. */
const nightSessionLength = 14 * hour;
const exchangeDate = (at: number) => new Date(at + taipeiOffset).toISOString().slice(0, 10);
const exchangeTime = (date: string, clock: string) => Date.parse(`${date}T${clock}+08:00`);

function sessionBands(prices: Array<[number, number]>, start: number, end: number): SessionBand[] {
  const bands: SessionBand[] = [];
  const seen = new Set<number>();
  for (let cursor = start - day; cursor <= end + day; cursor += day) {
    const date = exchangeDate(cursor);
    for (const [kind, open, close] of [["day", "08:45:00", "13:45:00"], ["night", "15:00:00", null]] as const) {
      const from = exchangeTime(date, open);
      const to = close ? exchangeTime(date, close) : from + nightSessionLength;
      if (seen.has(from) || !prices.some(([at]) => at >= from && at < to)) continue;
      seen.add(from);
      bands.push({ from: Math.max(from, start), to: Math.min(to, end), kind });
    }
  }
  return bands.sort((left, right) => left.from - right.from);
}

function decisionSignals(decision: DecisionSummary | null | undefined): Signal[] {
  if (!decision || decision.action.toLowerCase() !== "enter") return [];
  const at = instant(decision.at);
  const direction = sideSign(decision.side);
  return at === null || direction === null ? [] : [{ at, direction }];
}

// Fills in time order. An exit's points (gross, before fees) come from the entry fill
// it closes, or from the day's round trip when the entry was on an earlier day.
function orderFills(orders: SessionOrderView[], trades: HistoricalTrade[]): Fill[] {
  const fills = orders.flatMap((order) => {
    const at = instant(order.confirmed_at);
    if (at === null || order.fill_price_twd === null || order.fill_price_twd === undefined) return [];
    return [{ at, price: order.fill_price_twd, effect: (order.effect === "exit" ? "exit" : "entry") as Fill["effect"], side: sideSign(order.side) }];
  }).sort((left, right) => left.at - right.at);
  let open: { price: number; direction: Direction | null } | null = null;
  return fills.map(({ at, price, effect, side }): Fill => {
    if (effect === "entry") {
      open = { price, direction: side };
      return { at, price, effect, direction: side, points: null };
    }
    const trade = open ? null : trades.find((row) => row.exit_price_twd === price && row.entry_price_twd !== null
      && Math.abs((instant(row.exit_at) ?? Number.NaN) - at) <= priceGapMilliseconds);
    const entryPrice = open?.price ?? trade?.entry_price_twd ?? null;
    const direction = (side === null ? null : (-side as Direction)) ?? open?.direction ?? sideSign(trade?.direction ?? trade?.side);
    open = null;
    return { at, price, effect, direction, points: grossPoints(direction, entryPrice, price) };
  });
}

// Holding periods from the fills; a position carried in from an earlier day (no entry
// fill today, contracts known and not zero) is held from the start of the chart.
function holdingPeriods(fills: Fill[], contracts: number | null, start: number, end: number): Array<[number, number]> {
  const periods: Array<[number, number]> = [];
  let openedAt: number | null = null;
  let entered = false;
  for (const fill of fills) {
    if (fill.effect === "entry") {
      entered = true;
      openedAt ??= fill.at;
    } else {
      periods.push([openedAt ?? start, fill.at]);
      openedAt = null;
    }
  }
  if (openedAt !== null) periods.push([openedAt, end]);
  if (!entered && contracts !== null && contracts !== 0) periods.push([start, end]);
  periods.sort((left, right) => left[0] - right[0]);
  return periods.reduce<Array<[number, number]>>((merged, period) => {
    const last = merged[merged.length - 1];
    if (last && period[0] <= last[1]) last[1] = Math.max(last[1], period[1]);
    else merged.push([...period]);
    return merged;
  }, []);
}

export function sessionChartModel(input: SessionPriceInput): SessionChartModel {
  const marks = input.points
    .map((point) => ({ at: instant(point.at), price: point.price_twd, pnl: point.unrealized_pnl_twd ?? null }))
    .filter((mark): mark is { at: number; price: number; pnl: number | null } => mark.at !== null && Number.isFinite(mark.price))
    .sort((left, right) => left.at - right.at);
  const prices = marks.map((mark): [number, number] => [mark.at, mark.price]);
  const signals = decisionSignals(input.decision);
  const fills = orderFills(input.orders, input.trades);
  const times = [...prices.map(([at]) => at), ...signals.map((signal) => signal.at), ...fills.map((fill) => fill.at)];
  const first = times.length ? Math.min(...times) : 0;
  const last = times.length ? Math.max(...times) : 0;
  // A little room at both ends, like FreqUI's scroll-past, so edge markers are not cut.
  const pad = Math.max((last - first) * 0.02, minute);
  const start = first - pad;
  const end = last + pad;
  let stop: SessionChartModel["stop"] = null;
  if (input.stopPrice !== null && prices.length) {
    const from = Math.max(instant(input.holdingSince) ?? prices[0][0], prices[0][0]);
    // A flat position's stop ends at the exit that closed it; an open or unknown one runs to the end.
    const exit = input.contracts === 0 ? fills.filter((fill) => fill.effect === "exit" && fill.at >= from).pop() : undefined;
    const to = input.contracts === 0 ? exit?.at ?? prices[prices.length - 1][0] : end;
    stop = { price: input.stopPrice, from, to: Math.max(to, from) };
  }
  return {
    prices,
    pnl: marks.map((mark): Point => [mark.at, mark.pnl]),
    signals,
    fills,
    stop,
    holding: prices.length ? holdingPeriods(fills, input.contracts, start, end) : [],
    sessions: prices.length ? sessionBands(prices, start, end) : [],
    start,
    end,
  };
}

// A null between two marks more than two minutes apart breaks the line instead of
// drawing a straight connection through the missed polls. A mark with no neighbour
// on either side gets a small dot, since a line cannot show a single point.
type LineItem = Point | { value: Point; symbol: string; symbolSize: number };

function lineData(series: Point[]): LineItem[] {
  const broken: Point[] = [];
  for (const [index, point] of series.entries()) {
    const previous = series[index - 1];
    if (previous && point[0] - previous[0] > priceGapMilliseconds) broken.push([(previous[0] + point[0]) / 2, null]);
    broken.push(point);
  }
  return broken.map((point, index) => {
    const isolated = point[1] !== null && (broken[index - 1]?.[1] ?? null) === null && (broken[index + 1]?.[1] ?? null) === null;
    return isolated ? { value: point, symbol: "circle", symbolSize: 4 } : point;
  });
}

// The unrealized P&L line in Taiwan colours: the part above zero red, below zero green.
// Where it crosses zero between two marks both halves meet at the crossing; a zero
// mark joins the half (or halves) of its neighbours, and a lone zero stays one dot.
function splitBySign(series: Point[]): { up: Point[]; down: Point[] } {
  const up: Point[] = [];
  const down: Point[] = [];
  for (const [index, [at, value]] of series.entries()) {
    const previous = series[index - 1];
    const next = series[index + 1];
    if (previous && previous[1] !== null && value !== null && previous[1] * value < 0 && at - previous[0] <= priceGapMilliseconds) {
      const crossing = previous[0] + ((at - previous[0]) * previous[1]) / (previous[1] - value);
      up.push([crossing, 0]);
      down.push([crossing, 0]);
    }
    if (value === 0) {
      // Neighbours across a gap are not joined (the line breaks there anyway).
      const neighbours = [previous && at - previous[0] <= priceGapMilliseconds ? previous[1] : null, next && next[0] - at <= priceGapMilliseconds ? next[1] : null]
        .filter((neighbour): neighbour is number => neighbour !== null);
      const toUp = neighbours.length === 0 || neighbours.some((neighbour) => neighbour >= 0);
      const toDown = neighbours.some((neighbour) => neighbour <= 0);
      up.push([at, toUp ? 0 : null]);
      down.push([at, toDown ? 0 : null]);
      continue;
    }
    up.push([at, value !== null && value > 0 ? value : null]);
    down.push([at, value !== null && value < 0 ? value : null]);
  }
  return { up, down };
}

function nearest<T>(items: T[], at: (item: T) => number, value: number): T | null {
  let best: T | null = null;
  for (const item of items) if (Math.abs(at(item) - value) <= nearMilliseconds && (best === null || Math.abs(at(item) - value) < Math.abs(at(best) - value))) best = item;
  return best;
}

const fillName = (fill: Fill) => (fill.effect === "entry" ? "進場" : "出場") + directionLabel(fill.direction);
const pointsText = (points: number) => formatSignedNumber(points) + " 點";

// The grouped tooltip at one crosshair position: the main chart's rows, then the
// sub-chart. Markers are the series' coloured dots from ECharts (by series id).
export function sessionTooltip(model: SessionChartModel, axisValue: number, markers: Record<string, string> = {}): string {
  const lines = [formatTime(new Date(axisValue).toISOString())];
  const price = nearest(model.prices, ([at]) => at, axisValue);
  lines.push(price ? tooltipRow(markers.price, "價格", formatNumber(price[1])) : tooltipRow(markers.price, "價格", "—", "此時沒有價格紀錄"));
  if (model.stop && axisValue >= model.stop.from && axisValue <= model.stop.to) lines.push(tooltipRow(markers.stop, "停損", formatNumber(model.stop.price)));
  for (const signal of model.signals.filter((item) => Math.abs(item.at - axisValue) <= nearMilliseconds)) {
    lines.push(tooltipRow(markers.signals, "決策訊號", (signal.direction === 1 ? "▲ 進場多單 " : "▼ 進場空單 ") + formatClock(signal.at)));
  }
  for (const fill of model.fills.filter((item) => Math.abs(item.at - axisValue) <= nearMilliseconds)) {
    const marker = markers[fillSeriesId(fill.direction)];
    lines.push(tooltipRow(marker, "成交", fillName(fill) + " " + formatNumber(fill.price) + " · " + formatClock(fill.at)));
    if (fill.effect === "exit") lines.push(tooltipRow(marker, "出場點數", fill.points === null ? "—" : pointsText(fill.points), fill.points === null ? "進場價未確認" : "扣費前"));
  }
  const pnl = nearest(model.pnl, ([at]) => at, axisValue);
  const pnlMarker = pnl?.[1] ? markers[pnl[1] > 0 ? "pnl-up" : "pnl-down"] : undefined;
  lines.push("");
  lines.push(!pnl ? tooltipRow(undefined, "券商回報未實現", "—", "此時沒有紀錄")
    : pnl[1] === null ? tooltipRow(undefined, "券商回報未實現", "—", "券商沒有回報")
    : tooltipRow(pnlMarker, "券商回報未實現", formatMoney(pnl[1]), pnl[1] === 0 ? "0 可能是券商沒有回報" : undefined));
  return lines.join("\n");
}

const fillSeriesId = (direction: Direction | null) => (direction === 1 ? "fills-long" : direction === -1 ? "fills-short" : "fills-unknown");

// The canvas is not readable by assistive technology, so the label carries the same facts.
export function describeSessionPrice(model: SessionChartModel): string {
  if (!model.prices.length) return "當日沒有持倉期間的價格紀錄";
  const parts = ["當日價格、決策訊號、成交與停損位置，最近價格 " + formatNumber(model.prices[model.prices.length - 1][1])];
  if (model.stop) parts.push("停損 " + formatNumber(model.stop.price));
  for (const signal of model.signals) parts.push("決策訊號 進場" + directionLabel(signal.direction) + "（" + formatClock(signal.at) + "）");
  for (const fill of model.fills) {
    parts.push((fill.effect === "entry" ? "進場 " : "出場 ") + formatNumber(fill.price) + "（" + formatClock(fill.at) + "）" + (fill.effect === "exit" && fill.points !== null ? " " + pointsText(fill.points) : ""));
  }
  const reported = [...model.pnl].reverse().find(([, value]) => value !== null);
  parts.push(reported ? "券商回報未實現最近 " + formatMoney(reported[1]) : "券商沒有回報未實現損益");
  return parts.join("，");
}

const legendOrder = ["價格", "決策訊號", "成交（多單）", "成交（空單）", "成交（方向未確認）", "停損", "持倉期間", "券商回報未實現"];

// The pane's vertical layout in pixels: the legend, the main chart, the P&L sub-chart
// (a strip under the main chart, as FreqUI's volume and indicator rows) and the slider.
const layout = { mainTop: 58, subHeight: 90, subGap: 26, sliderSpace: 42 };
const narrowLayout = { mainTop: 76, subHeight: 60, subGap: 24, sliderSpace: 42 };
const grids = ({ mainTop, subHeight, subGap, sliderSpace }: typeof layout) => [
  { top: mainTop, bottom: sliderSpace + subHeight + subGap },
  { height: subHeight, bottom: sliderSpace },
];

// Time axis labels, the crosshair and the tooltip follow the display time zone via formatClock.
export function sessionPriceOption(model: SessionChartModel, palette: ChartPalette): ChartOption {
  const { start, end } = model;
  const fillSeries = ([[1, "成交（多單）", palette.fillLong], [-1, "成交（空單）", palette.fillShort], [null, "成交（方向未確認）", palette.muted]] as const)
    .map(([direction, name, color]) => ({ id: fillSeriesId(direction), name, color, fills: model.fills.filter((fill) => fill.direction === direction) }))
    .filter((group) => group.fills.length > 0);
  const pnl = splitBySign(model.pnl);
  const stopLabel = model.stop ? "停損 " + formatNumber(model.stop.price) : "";
  // The stop line repeats its price at every mark so a zoomed (filtered) window still draws it.
  const stop = model.stop;
  const stopData: Point[] = stop
    ? [[stop.from, stop.price], ...model.prices.filter(([at]) => at > stop.from && at < stop.to).map(([at]): Point => [at, stop.price]), [stop.to, stop.price]]
    : [];
  // The label sits on the side away from the price: under a long's stop, over a short's.
  const lastPrice = model.prices.length ? model.prices[model.prices.length - 1][1] : null;
  const stopLabelBelow = stop !== null && lastPrice !== null && stop.price < lastPrice;
  const present = new Set(["價格", "券商回報未實現", ...(model.signals.length ? ["決策訊號"] : []), ...fillSeries.map((group) => group.name),
    ...(model.stop ? ["停損"] : []), ...(model.holding.length ? ["持倉期間"] : [])]);
  const legend: LegendEntry[] = legendOrder.filter((name) => present.has(name)).map((name) =>
    name === "持倉期間" ? { name, icon: "rect", itemStyle: { color: palette.holding, borderColor: palette.accent, borderWidth: 1 } }
    : name === "券商回報未實現" ? { name, lineStyle: { color: palette.muted }, itemStyle: { color: palette.muted } }
    : name);
  const timeLabel = (value: number | string) => formatClock(Number(value));
  const pnlLine = (id: string, data: Point[], color: string) => ({
    id, name: "券商回報未實現", type: "line" as const, xAxisIndex: 1, yAxisIndex: 1, data: lineData(data), connectNulls: false,
    symbol: "none", showSymbol: true, lineStyle: { color, width: 1.5 }, itemStyle: { color }, emphasis: { disabled: true },
  });
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, legend),
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    grid: grids(layout).map((grid) => ({ left: plotLeft, right: plotRight, ...grid })),
    tooltip: tooltipFrame(palette, (params) => {
      const value = Number(axisValueOf(params));
      return Number.isFinite(value) ? sessionTooltip(model, value, markersOf(params)) : "";
    }),
    xAxis: [
      topAxis(palette, { type: "time", min: start, max: end, axisLabel: { formatter: timeLabel } }, (value) => formatTime(new Date(Number(value)).toISOString())),
      { type: "time", gridIndex: 1, min: start, max: end, axisLine: { lineStyle: { color: palette.lineStrong } }, axisTick: { show: false }, axisLabel: { show: false },
        splitLine: { show: false }, axisPointer: { label: { show: false } } },
    ],
    yAxis: [
      // ECharts picks round bounds around the prices and the stop (scale: true does not force zero).
      rightValueAxis(palette, { scale: true, boundaryGap: ["6%", "6%"] }),
      // P&L keeps zero in range, so the sign of the line is never ambiguous.
      rightValueAxis(palette, { gridIndex: 1, scale: false, splitNumber: 2, name: "未實現 TWD", nameLocation: "end", nameGap: 6,
        nameTextStyle: { color: palette.muted, fontSize: 11, align: "right" } }, (value) => formatSignedNumber(Math.round(value))),
    ],
    dataZoom: zoomControls(palette, [0, 1], (value) => formatClock(value)),
    series: [
      // The price comes first: the slider draws its shadow from the first line series.
      { id: "price", name: "價格", type: "line", data: lineData(model.prices), connectNulls: false, symbol: "none", showSymbol: true, z: 3,
        lineStyle: { color: palette.price, width: 1.5 }, itemStyle: { color: palette.price }, emphasis: { disabled: true } },
      // Exchange sessions behind everything; an invisible carrier series as in FreqUI.
      { id: "sessions", type: "scatter", symbol: "none", silent: true, data: [], tooltip: { show: false },
        markArea: { silent: true, z: 0, label: { position: "insideTop", color: palette.muted, fontSize: 11, fontFamily: palette.font },
          data: model.sessions.map((band) => [
            { xAxis: band.from, name: band.kind === "day" ? "日盤" : "夜盤", itemStyle: { color: band.kind === "day" ? palette.bandDay : palette.bandNight } },
            { xAxis: band.to }]) } },
      ...(model.holding.length ? [{ id: "holding", name: "持倉期間", type: "scatter" as const, symbol: "none", silent: true, data: [], itemStyle: { color: palette.holding },
        tooltip: { show: false }, markArea: { silent: true, z: 1, itemStyle: { color: palette.holding }, data: model.holding.map(([from, to]) => [{ xAxis: from }, { xAxis: to }]) } }] : []),
      ...(model.stop ? [{
        id: "stop", name: "停損", type: "line" as const, data: stopData, symbol: "none", z: 4, silent: true,
        lineStyle: { color: palette.warn, width: 1.5, type: "solid" as const }, itemStyle: { color: palette.warn }, emphasis: { disabled: true },
        // The label rides the visible end of the line, so it stays on screen when zoomed.
        endLabel: { show: true, formatter: stopLabel, distance: -6, align: "right" as const, verticalAlign: stopLabelBelow ? "top" as const : "bottom" as const,
          padding: [3, 0], color: palette.warn, fontWeight: 700, fontSize: 12, fontFamily: palette.font },
      }] : []),
      ...(model.signals.length ? [{
        id: "signals", name: "決策訊號", type: "scatter" as const, symbol: "triangle", symbolSize: 12, z: 6, itemStyle: { color: palette.accent },
        data: model.signals.map((signal) => {
          const anchor = model.prices.reduce((best, mark) => (Math.abs(mark[0] - signal.at) < Math.abs(best[0] - signal.at) ? mark : best), model.prices[0]);
          // ▲ under the price for a long entry, ▼ above it for a short one, as in FreqUI.
          return { value: [signal.at, anchor[1]], symbolRotate: signal.direction === 1 ? 0 : 180, symbolOffset: [0, signal.direction === 1 ? 14 : -14] };
        }),
      }] : []),
      ...fillSeries.map((group) => ({
        id: group.id, name: group.name, type: "scatter" as const, symbol: "pin", symbolSize: 22, z: 7, itemStyle: { color: group.color, opacity: 0.95 },
        data: group.fills.map((fill) => ({
          value: [fill.at, fill.price],
          // Entry pins stand above the fill price, exit pins hang below it; the tip is the price.
          symbolRotate: fill.effect === "entry" ? 0 : 180,
          symbolOffset: [0, fill.effect === "entry" ? "-50%" : "50%"],
          label: fill.effect === "exit" && fill.points !== null
            // The label sits beside the hanging pin, below the price line, on the side
            // with room (left of an exit late in the chart), on the panel colour with a
            // frame in the P&L colour so the line behind it never runs through the text.
            ? { show: true, position: (fill.at > (start + end) / 2 ? "left" : "right") as "left" | "right", distance: 4, offset: [0, 16],
              formatter: pointsText(fill.points), fontWeight: 700, fontSize: 12, fontFamily: palette.font,
              color: pnlColor(palette, fill.points), backgroundColor: palette.panel, borderColor: pnlColor(palette, fill.points), borderWidth: 1, borderRadius: 2, padding: [2, 5] }
            : { show: false },
        })),
      })),
      pnlLine("pnl-up", pnl.up, palette.pnlUp),
      pnlLine("pnl-down", pnl.down, palette.pnlDown),
    ],
    media: narrowMedia({ grid: grids(narrowLayout) }),
  } as ChartOption;
}
