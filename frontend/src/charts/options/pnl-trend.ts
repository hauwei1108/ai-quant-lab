import { dataStatusLabel, formatAxisNumber, formatMoney, formatNumber, formatShortDate, formatSignedNumber } from "../../format";
import type { PerformancePoint } from "../../types";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import { compactMedia, legendFrame, longDay, markersOf, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

export const trendSeriesName = "淨損益";
export const countSeriesName = "完整交易筆數";

/** The recorded trading days in date order; days without evidence or still to come are not on this axis. A day before the model ledger with evidence stays, as a gap. */
export function recordedDays(points: PerformancePoint[]): PerformancePoint[] {
  return points.filter((point) => point.data_status !== "empty" && point.day_evidence !== "future");
}

const known = (value: number | null | undefined): value is number => value !== null && value !== undefined;
/** Room on the left for the trade-count axis labels. */
const countAxisWidth = 34;

// FreqUI's profit-over-time chart for the recorded days: the net P&L line (dots in the
// Taiwan colours) over grey bars of the day's complete trades on a second axis. A day
// without reliable P&L is a gap in the line, and a day without a trade count has no
// bar; neither is drawn as 0.
export function pnlTrendOption(points: PerformancePoint[], palette: ChartPalette): ChartOption {
  const days = recordedDays(points);
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, [trendSeriesName, { name: countSeriesName, icon: "rect" }]),
    grid: { left: countAxisWidth, right: plotRight, top: 54, bottom: 14 },
    tooltip: tooltipFrame(palette, (params: unknown) => {
      const first = Array.isArray(params) ? params[0] : params;
      const day = days[(first as { dataIndex?: number } | undefined)?.dataIndex ?? -1];
      if (!day) return "";
      const markers = markersOf(params);
      return [
        longDay(day.trading_date),
        tooltipRow(known(day.net_realized_pnl_twd) ? markers.net : undefined, trendSeriesName, known(day.net_realized_pnl_twd) ? formatMoney(day.net_realized_pnl_twd) : "— (無可靠資料)"),
        tooltipRow(markers.count, countSeriesName, known(day.verified_trades) ? formatNumber(day.verified_trades) + " 筆" : "—",
          day.partial_records ? "另有部分紀錄 " + formatNumber(day.partial_records) + " 筆" : undefined),
        tooltipRow(undefined, "資料狀態", dataStatusLabel(day.data_status)),
      ].join("\n");
    }),
    xAxis: topAxis(palette, { type: "category", data: days.map((day) => day.trading_date), axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } },
      axisLabel: { formatter: (value: string) => formatShortDate(value) } }, (value) => longDay(String(value))),
    yAxis: [
      rightValueAxis(palette, {}, (value) => formatSignedNumber(Math.round(value))),
      {
        type: "value", position: "left", minInterval: 1, min: 0,
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: palette.muted, formatter: (value: number) => formatAxisNumber(value) },
        axisPointer: { show: false },
      },
    ],
    media: compactMedia(),
    series: [
      {
        id: "count",
        name: countSeriesName,
        type: "bar",
        yAxisIndex: 1,
        barMaxWidth: 12,
        data: days.map((day) => (known(day.verified_trades) ? day.verified_trades : null)),
        itemStyle: { color: palette.muted, opacity: 0.35 },
      },
      {
        id: "net",
        name: trendSeriesName,
        type: "line",
        data: days.map((day) => (known(day.net_realized_pnl_twd) ? { value: day.net_realized_pnl_twd, itemStyle: { color: pnlColor(palette, day.net_realized_pnl_twd) } } : null)),
        connectNulls: false,
        // Every dot is drawn: a reliable day between two unknown ones is only a dot.
        showAllSymbol: true,
        symbol: "circle",
        symbolSize: 6,
        lineStyle: { color: palette.price, width: 1.5 },
        itemStyle: { color: palette.price },
      },
    ],
  };
}
