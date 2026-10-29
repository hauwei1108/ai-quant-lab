import { formatMoney, formatShortDate, formatSignedNumber } from "../../format";
import type { StrategyDailySeries } from "../aggregate";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { legendFrame, longDay, markersOf, narrowChartWidth, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

// FreqUI's multi-bot Dashboard charts: one colour per strategy (bot) over the proven
// trading days of the known prefix. Only those days are on the axis, so no unknown day
// is drawn as 0; the caller says where the prefix ends.

export interface StrategyLine {
  series: StrategyDailySeries;
  name: string;
  color: string;
}

export const accountSeriesName = "帳戶合計";

// Several strategy names wrap the legend on phones, so the plot moves down under it.
const legendMedia = () => [{ query: { maxWidth: narrowChartWidth }, option: { legend: { itemGap: 8, textStyle: { fontSize: 11 } }, grid: { top: 84 } } }];

function axes(palette: ChartPalette, days: string[]) {
  return {
    xAxis: topAxis(palette, { type: "category", data: days, axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } }, axisLabel: { formatter: (value: string | number) => formatShortDate(String(value)) } },
      (value) => longDay(String(value))),
    yAxis: rightValueAxis(palette, {}, (value) => formatSignedNumber(Math.round(value))),
  };
}

function dataIndexOf(params: unknown): number {
  const first = Array.isArray(params) ? params[0] : params;
  return (first as { dataIndex?: number } | undefined)?.dataIndex ?? -1;
}

function tooltip(palette: ChartPalette, days: string[], lines: StrategyLine[], pick: (series: StrategyDailySeries) => number[]) {
  return tooltipFrame(palette, (params: unknown) => {
    const index = dataIndexOf(params);
    const day = days[index];
    if (day === undefined) return "";
    const markers = markersOf(params);
    const total = lines.reduce((sum, line) => sum + pick(line.series)[index], 0);
    return [
      longDay(day),
      ...lines.map(line => tooltipRow(markers[line.series.key], line.name, formatMoney(pick(line.series)[index]))),
      tooltipRow(markers.account, accountSeriesName, formatMoney(total)),
    ].join("\n");
  });
}

/** Each strategy's cumulative net as a step line, plus the account (their sum) as a thicker neutral line. */
export function strategyCumulativeOption(days: string[], lines: StrategyLine[], palette: ChartPalette): ChartOption {
  const total = days.map((_, index) => lines.reduce((sum, line) => sum + line.series.cumulative[index], 0));
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, [...lines.map(line => line.name), accountSeriesName]),
    grid: { left: plotLeft, right: plotRight, top: 54, bottom: 14 },
    tooltip: tooltip(palette, days, lines, series => series.cumulative),
    ...axes(palette, days),
    media: legendMedia(),
    series: [
      ...lines.map(line => ({
        id: line.series.key, name: line.name, type: "line" as const, step: "end" as const, data: line.series.cumulative,
        symbol: days.length === 1 ? "circle" : "none", symbolSize: 5,
        lineStyle: { color: line.color, width: 1.5 }, itemStyle: { color: line.color }, emphasis: { disabled: true },
      })),
      {
        id: "account", name: accountSeriesName, type: "line" as const, step: "end" as const, data: total,
        symbol: days.length === 1 ? "circle" : "none", symbolSize: 6,
        lineStyle: { color: palette.price, width: 2.5 }, itemStyle: { color: palette.price }, emphasis: { disabled: true },
      },
    ],
  };
}

/** Each day's net per strategy, stacked: the bars of a day add up to the account's net that day. */
export function strategyDailyOption(days: string[], lines: StrategyLine[], palette: ChartPalette): ChartOption {
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, lines.map(line => line.name)),
    grid: { left: plotLeft, right: plotRight, top: 54, bottom: 14 },
    tooltip: tooltip(palette, days, lines, series => series.daily),
    ...axes(palette, days),
    media: legendMedia(),
    series: [
      ...lines.map(line => ({
        id: line.series.key, name: line.name, type: "bar" as const, stack: "net", data: line.series.daily,
        barMaxWidth: 22, itemStyle: { color: line.color }, emphasis: { disabled: true },
      })),
      // The account's daily net is the tooltip's last row; this invisible series gives it a dot.
      { id: "account", name: accountSeriesName, type: "line" as const, data: days.map((_, index) => lines.reduce((sum, line) => sum + line.series.daily[index], 0)),
        symbol: "none", lineStyle: { opacity: 0 }, itemStyle: { color: palette.price }, emphasis: { disabled: true }, tooltip: { show: true } },
    ],
  };
}
