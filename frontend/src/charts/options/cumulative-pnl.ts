import { formatDate, formatMoney, formatSignedNumber } from "../../format";
import type { PerformancePoint } from "../../types";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { chartFont, legendFrame, markersOf, narrowMedia, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis, zoomControls } from "./frame";

export function hasKnownCumulative(points: PerformancePoint[]): boolean {
  return points.some((point) => point.cumulative_net_realized_pnl_twd !== null && point.cumulative_net_realized_pnl_twd !== undefined);
}

function known(value: number | null | undefined): value is number {
  return value !== null && value !== undefined;
}

const seriesName = "累計已實現淨損益";

// Unknown days stay null so the line breaks; they are never drawn as zero, and no
// zero series is added (the grid line at the value-axis 0 tick is the reference).
export function cumulativePnlOption(points: PerformancePoint[], palette: ChartPalette): ChartOption {
  const dates = points.map((point) => formatDate(point.trading_date));
  const values = points.map((point) => point.cumulative_net_realized_pnl_twd);
  const tone = (value: number) => (value > 0 ? palette.pnlUp : value < 0 ? palette.pnlDown : palette.muted);
  return {
    animation: false,
    textStyle: { fontFamily: chartFont, color: palette.muted },
    legend: legendFrame(palette, [seriesName]),
    grid: { left: plotLeft, right: plotRight, top: 58, bottom: 40 },
    tooltip: tooltipFrame(palette, (params: unknown) => {
      const first = Array.isArray(params) ? params[0] : params;
      const index = (first as { dataIndex?: number } | undefined)?.dataIndex ?? -1;
      const point = points[index];
      if (!point) return "";
      const value = values[index];
      // The dot takes the point's colour: red for a cumulative profit, green for a loss.
      const marker = known(value) ? markersOf(params).cumulative : undefined;
      return [
        dates[index],
        tooltipRow(marker, seriesName, known(value) ? formatMoney(value) : "— (無可靠資料)"),
        tooltipRow(undefined, "當日淨損益", formatMoney(point.net_realized_pnl_twd)),
      ].join("\n");
    }),
    xAxis: topAxis(palette, { type: "category", data: dates, axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } } }, (value) => String(value)),
    yAxis: rightValueAxis(palette, {}, (value) => formatSignedNumber(Math.round(value))),
    dataZoom: zoomControls(palette, 0, (_index, date) => date),
    media: narrowMedia(),
    series: [
      {
        id: "cumulative",
        name: seriesName,
        type: "line",
        data: values.map((value) => (known(value) ? { value, itemStyle: { color: tone(value) } } : null)),
        connectNulls: false,
        symbol: "circle",
        symbolSize: 7,
        lineStyle: { color: palette.accent, width: 2 },
        itemStyle: { color: palette.accent },
      },
    ],
  };
}
