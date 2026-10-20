import { formatClock, formatNumber } from "../../format";
import type { SessionOrderView, SessionPricePoint } from "../../types";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { chartFont } from "./cumulative-pnl";

export interface SessionPriceInput {
  points: SessionPricePoint[];
  stopPrice: number | null;
  orders: SessionOrderView[];
}

function fill(orders: SessionOrderView[], effect: "entry" | "exit"): [number, number] | null {
  const order = orders.find((candidate) => candidate.effect === effect && candidate.fill_price_twd !== null && candidate.confirmed_at);
  if (!order) return null;
  const at = new Date(order.confirmed_at as string).getTime();
  return Number.isFinite(at) ? [at, order.fill_price_twd as number] : null;
}

// The canvas is not readable by assistive technology, so the label carries the same facts.
export function describeSessionPrice({ points, stopPrice, orders }: SessionPriceInput): string {
  const parts = ["當日價格、進出場與停損位置，最近價格 " + formatNumber(points[points.length - 1].price_twd)];
  const entry = fill(orders, "entry");
  const exit = fill(orders, "exit");
  if (entry) parts.push("進場 " + formatNumber(entry[1]) + "（" + formatClock(entry[0]) + "）");
  if (exit) parts.push("出場 " + formatNumber(exit[1]) + "（" + formatClock(exit[0]) + "）");
  if (stopPrice !== null) parts.push("停損 " + formatNumber(stopPrice));
  return parts.join("，");
}

// Time axis labels and tooltips follow the display time zone via formatClock.
export function sessionPriceOption({ points, stopPrice, orders }: SessionPriceInput, palette: ChartPalette): ChartOption {
  const series = points.map((point): [number, number] => [new Date(point.at).getTime(), point.price_twd]);
  const entry = fill(orders, "entry");
  const exit = fill(orders, "exit");
  const prices = [...series.map(([, price]) => price), ...(stopPrice === null ? [] : [stopPrice])];
  const times = [...series.map(([time]) => time), ...(entry ? [entry[0]] : []), ...(exit ? [exit[0]] : [])];
  const minimum = Math.min(...prices);
  const maximum = Math.max(...prices);
  const spread = Math.max(maximum - minimum, Math.abs(maximum) * 0.002, 1);
  const start = Math.min(...times);
  const end = Math.max(...times);
  const last = series[series.length - 1];
  const marker = (name: string, value: [number, number], color: string) => ({
    name,
    value,
    itemStyle: { color: palette.surface, borderColor: color, borderWidth: 3 },
  });
  return {
    animation: false,
    textStyle: { fontFamily: chartFont, color: palette.muted },
    grid: { left: 8, right: stopPrice === null ? 16 : 56, top: 24, bottom: 8, containLabel: true },
    tooltip: {
      trigger: "axis",
      renderMode: "richText",
      confine: true,
      backgroundColor: palette.surface,
      borderColor: palette.lineStrong,
      textStyle: { color: palette.ink, fontSize: 12 },
      axisPointer: { type: "line", lineStyle: { color: palette.lineStrong } },
      formatter: (params: unknown) => {
        const list = Array.isArray(params) ? params : [params];
        const price = list.find((item) => (item as { seriesName?: string }).seriesName === "price") as { value?: [number, number] } | undefined;
        if (!price?.value) return "";
        return formatClock(price.value[0], true) + "\n價格 " + formatNumber(price.value[1]);
      },
    },
    xAxis: {
      type: "time",
      min: start,
      max: end,
      axisLine: { lineStyle: { color: palette.lineStrong } },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: { color: palette.muted, hideOverlap: true, formatter: (value: number) => formatClock(value) },
    },
    yAxis: {
      type: "value",
      min: minimum - spread * 0.12,
      max: maximum + spread * 0.12,
      axisLabel: { color: palette.muted, formatter: (value: number) => formatNumber(value) },
      splitLine: { lineStyle: { color: palette.line, type: "dashed" } },
    },
    series: [
      { name: "price", type: "line", data: series, symbol: "none", lineStyle: { color: palette.accent, width: 2.5 } },
      ...(stopPrice === null ? [] : [{
        name: "stop",
        type: "line" as const,
        silent: true,
        symbol: "none",
        data: [[start, stopPrice], [end, stopPrice]],
        lineStyle: { color: palette.warn, width: 1.5, type: "dashed" as const },
        endLabel: { show: true, formatter: "STOP", color: palette.warn, fontWeight: 700, fontSize: 10 },
      }]),
      {
        name: "fills",
        type: "scatter",
        symbolSize: 12,
        silent: true,
        label: { show: true, position: "top", color: palette.muted, fontSize: 10, fontWeight: 700, formatter: (item: { name: string }) => item.name },
        data: [
          ...(entry ? [marker("ENTRY", entry, palette.accent)] : []),
          ...(exit ? [marker("EXIT", exit, palette.paper)] : []),
        ],
      },
      {
        name: "current",
        type: "scatter",
        symbolSize: 10,
        silent: true,
        itemStyle: { color: palette.surface, borderColor: palette.accent, borderWidth: 3 },
        data: [last],
      },
    ],
  };
}
