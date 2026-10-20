import { formatMoney, formatShortDate, formatSignedNumber } from "../../format";
import type { PerformancePoint } from "../../types";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { chartFont, compactMedia, legendFrame, longDay, markersOf, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

export function hasKnownCumulative(points: PerformancePoint[]): boolean {
  return points.some((point) => known(point.cumulative_net_realized_pnl_twd));
}

function known(value: number | null | undefined): value is number {
  return value !== null && value !== undefined;
}

export const cumulativeSeriesName = "累計已實現淨損益";
export const unrealizedTailName = "含券商回報未實現";
/** The category after the last date that the unrealized tail ends on (FreqUI ends it "tomorrow"). */
export const nowCategory = "現在";

/** Where the dotted tail starts and ends; null when there is no open position to project. */
export function unrealizedTail(points: PerformancePoint[], unrealized: number | null | undefined) {
  // A flat position reports 0, so 0 (or no report) draws no tail: the tail is "while holding".
  if (!known(unrealized) || unrealized === 0) return null;
  for (let index = points.length - 1; index >= 0; index -= 1) {
    const value = points[index].cumulative_net_realized_pnl_twd;
    if (known(value)) return { fromIndex: index, from: value, unrealized, to: value + unrealized };
  }
  return null;
}

// FreqUI's cumulative profit: a grey step line over the trading dates. Unknown days stay
// null so the line breaks; they are never drawn as zero, and no zero series is added (the
// grid line at the value-axis 0 tick is the reference). While a position is open, a dotted
// tail runs from the last reliable value to "現在" at that value plus the broker-reported
// unrealized P&L, in the colour of the unrealized P&L.
export function cumulativePnlOption(points: PerformancePoint[], palette: ChartPalette, unrealized: number | null = null): ChartOption {
  const tail = unrealizedTail(points, unrealized);
  const categories = [...points.map((point) => point.trading_date), ...(tail ? [nowCategory] : [])];
  const values = points.map((point) => point.cumulative_net_realized_pnl_twd);
  const tone = (value: number) => (value > 0 ? palette.pnlUp : value < 0 ? palette.pnlDown : palette.muted);
  const label = (category: string | number) => (category === nowCategory ? nowCategory : formatShortDate(String(category)));
  return {
    animation: false,
    textStyle: { fontFamily: chartFont, color: palette.muted },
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
      // The dot takes the point's colour: red for a cumulative profit, green for a loss.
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
        data: values.map((value) => (known(value) ? { value, itemStyle: { color: tone(value) } } : null)),
        connectNulls: false,
        // Every dot is drawn: a reliable day between two unknown ones is only a dot.
        showAllSymbol: true,
        symbol: "circle",
        symbolSize: 5,
        lineStyle: { color: palette.price, width: 1.5 },
        itemStyle: { color: palette.price },
      },
      ...(tail ? [{
        id: "tail",
        name: unrealizedTailName,
        type: "line" as const,
        // Only the two ends are set; the dotted line joins them across the unknown days between.
        data: categories.map((_, index) => (index === tail.fromIndex ? tail.from : index === points.length ? tail.to : null)),
        connectNulls: true,
        symbol: "circle",
        symbolSize: 5,
        lineStyle: { color: tone(tail.unrealized), width: 1.5, type: "dotted" as const },
        itemStyle: { color: tone(tail.unrealized) },
      }] : []),
    ],
  };
}
