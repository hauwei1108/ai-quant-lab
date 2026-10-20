import { formatMoney, formatShortDate, formatSignedNumber } from "../../format";
import type { PerformancePoint } from "../../types";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import { compactMedia, legendFrame, longDay, markersOf, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

const known = (value: number | null | undefined): value is number => value !== null && value !== undefined;

export function hasKnownCumulative(points: PerformancePoint[]): boolean {
  return points.some((point) => known(point.cumulative_net_realized_pnl_twd));
}

// TAIFEX never trades on a Saturday or Sunday, so a weekend date without any record is
// not missing evidence: it is left off the axis and the step line runs across it. A
// weekday without a record (a closure or a missing day) and a day whose P&L is unknown
// stay on the axis as a break; neither is drawn flat.
const isWeekend = (date: string) => [0, 6].includes(new Date(date + "T00:00:00Z").getUTCDay());

/** The dates on the cumulative chart's axis: every date except record-less weekend days. */
export function cumulativeDays(points: PerformancePoint[]): PerformancePoint[] {
  return points.filter((point) => !(point.data_status === "empty" && isWeekend(point.trading_date)));
}

export const cumulativeSeriesName = "累計已實現淨損益";
export const unrealizedTailName = "含券商回報未實現";
/** The category after the last date that the unrealized tail ends on (FreqUI ends it "tomorrow"). */
export const nowCategory = "現在";

/** Where the dotted tail starts and ends; null without a reported unrealized P&L to add. */
export function unrealizedTail(points: PerformancePoint[], unrealized: number | null | undefined) {
  // No report, or a report of 0, draws no tail: there is nothing unrealized to add.
  if (!known(unrealized) || unrealized === 0) return null;
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const value = points[index].cumulative_net_realized_pnl_twd;
    if (known(value)) return { fromIndex: index, from: value, unrealized, to: value + unrealized };
  }
  return null;
}

const dot = { symbol: "circle", symbolSize: 5 };

// FreqUI's cumulative profit: a grey step line without dots over the trading dates.
// Unknown days stay null so the line breaks; they are never drawn as zero, and no zero
// series is added (the grid line at the value-axis 0 tick is the reference). A reliable
// day between two breaks gets a dot, since a line cannot show a single value. When the
// broker reports an unrealized P&L, a dotted tail in its colour runs from the last
// reliable value to "現在" at that value plus the unrealized P&L, with a dot at its end.
export function cumulativePnlOption(daily: PerformancePoint[], palette: ChartPalette, unrealized: number | null = null): ChartOption {
  const points = cumulativeDays(daily);
  const tail = unrealizedTail(points, unrealized);
  const categories = [...points.map((point) => point.trading_date), ...(tail ? [nowCategory] : [])];
  const values = points.map((point) => point.cumulative_net_realized_pnl_twd);
  const label = (category: string | number) => (category === nowCategory ? nowCategory : formatShortDate(String(category)));
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, [cumulativeSeriesName, ...(tail ? [{ name: unrealizedTailName, lineStyle: { type: "dotted" } }] : [])]),
    grid: { left: plotLeft, right: plotRight, top: 54, bottom: 14 },
    tooltip: tooltipFrame(palette, (params: unknown) => {
      const first = Array.isArray(params) ? params[0] : params;
      const index = (first as { dataIndex?: number } | undefined)?.dataIndex ?? -1;
      const markers = markersOf(params);
      if (tail && index === points.length) {
        return [
          nowCategory,
          tooltipRow(markers.tail, unrealizedTailName, formatMoney(tail.to)),
          tooltipRow(undefined, "最近可靠累計", formatMoney(tail.from), formatShortDate(points[tail.fromIndex].trading_date)),
          tooltipRow(undefined, "券商回報未實現", formatMoney(tail.unrealized), "未實現不是已實現"),
        ].join("\n");
      }
      const point = points[index];
      if (!point) return "";
      const value = values[index];
      return [
        longDay(point.trading_date),
        tooltipRow(known(value) ? markers.cumulative : undefined, cumulativeSeriesName, known(value) ? formatMoney(value) : "— (無可靠資料)"),
        tooltipRow(undefined, "當日淨損益", formatMoney(point.net_realized_pnl_twd)),
      ].join("\n");
    }),
    xAxis: topAxis(palette, { type: "category", data: categories, axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } }, axisLabel: { formatter: label } },
      (value) => (value === nowCategory ? nowCategory : longDay(String(value)))),
    yAxis: rightValueAxis(palette, {}, (value) => formatSignedNumber(Math.round(value))),
    media: compactMedia(),
    series: [
      {
        id: "cumulative",
        name: cumulativeSeriesName,
        type: "line",
        step: "end",
        data: values.map((value, index) => {
          if (!known(value)) return null;
          const isolated = !known(values[index - 1]) && !known(values[index + 1]);
          return isolated ? { value, ...dot, itemStyle: { color: pnlColor(palette, value) } } : value;
        }),
        connectNulls: false,
        symbol: "none",
        showSymbol: true,
        lineStyle: { color: palette.price, width: 1.5 },
        itemStyle: { color: palette.price },
        emphasis: { disabled: true },
      },
      ...(tail ? [{
        id: "tail",
        name: unrealizedTailName,
        type: "line" as const,
        // Only the two ends are set; the dotted line joins them across the unknown days between.
        data: categories.map((_, index) => (index === tail.fromIndex ? tail.from : index === points.length ? { value: tail.to, ...dot } : null)),
        connectNulls: true,
        symbol: "none",
        showSymbol: true,
        lineStyle: { color: pnlColor(palette, tail.unrealized), width: 1.5, type: "dotted" as const },
        itemStyle: { color: pnlColor(palette, tail.unrealized) },
        emphasis: { disabled: true },
      }] : []),
    ],
  };
}
