import { formatAxisNumber, formatDate, formatMoney } from "../../format";
import type { PerformancePoint } from "../../types";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";

// The page's sans-serif stack (no web fonts under the CSP); numbers use tabular figures there.
export const chartFont = 'system-ui, -apple-system, "Segoe UI", "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", Roboto, Arial, sans-serif';

export function hasKnownCumulative(points: PerformancePoint[]): boolean {
  return points.some((point) => point.cumulative_net_realized_pnl_twd !== null && point.cumulative_net_realized_pnl_twd !== undefined);
}

function known(value: number | null | undefined): value is number {
  return value !== null && value !== undefined;
}

// Unknown days stay null so the line breaks; they are never drawn as zero, and no
// zero series is added (the dashed split line at the value-axis 0 tick is the reference).
export function cumulativePnlOption(points: PerformancePoint[], palette: ChartPalette): ChartOption {
  const dates = points.map((point) => formatDate(point.trading_date));
  const values = points.map((point) => point.cumulative_net_realized_pnl_twd);
  const tone = (value: number) => (value > 0 ? palette.pnlUp : value < 0 ? palette.pnlDown : palette.muted);
  return {
    animation: false,
    textStyle: { fontFamily: chartFont, color: palette.muted },
    grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
    tooltip: {
      trigger: "axis",
      renderMode: "richText",
      confine: true,
      backgroundColor: palette.surface,
      borderColor: palette.lineStrong,
      textStyle: { color: palette.ink, fontSize: 12 },
      axisPointer: { type: "line", lineStyle: { color: palette.lineStrong } },
      formatter: (params: unknown) => {
        const first = Array.isArray(params) ? params[0] : params;
        const index = (first as { dataIndex?: number } | undefined)?.dataIndex ?? -1;
        const point = points[index];
        if (!point) return "";
        return [
          dates[index],
          "累計已實現淨損益 " + (known(values[index]) ? formatMoney(values[index]) : "— (無可靠資料)"),
          "當日淨損益 " + formatMoney(point.net_realized_pnl_twd),
        ].join("\n");
      },
    },
    xAxis: {
      type: "category",
      data: dates,
      axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } },
      axisTick: { show: false },
      axisLabel: { color: palette.muted, hideOverlap: true },
    },
    yAxis: {
      type: "value",
      // Whole TWD ticks: a small range must not produce 0.5 steps.
      minInterval: 1,
      axisLabel: { color: palette.muted, formatter: (value: number) => formatAxisNumber(value) },
      splitLine: { lineStyle: { color: palette.line, type: "dashed" } },
    },
    series: [
      {
        name: "cumulative",
        type: "line",
        data: values.map((value) => (known(value) ? { value, itemStyle: { color: tone(value) } } : null)),
        connectNulls: false,
        symbol: "circle",
        symbolSize: 8,
        lineStyle: { color: palette.accent, width: 2.5 },
      },
    ],
  };
}
