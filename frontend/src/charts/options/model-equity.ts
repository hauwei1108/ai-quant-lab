import { formatMoney, formatNumber, formatPercentValue, formatSignedNumber, formatTime } from "../../format";
import type { EquityPoint, EquitySummary, PortfolioEquityResponse } from "../../types";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { axisValueOf, compactMedia, legendFrame, markersOf, plotLeft, plotRight, rightValueAxis, timeTopAxis, tooltipFrame, tooltipRow } from "./frame";

// The model account's equity on 200,000 TWD of model capital (/api/portfolio/equity):
// the equity line over the dashed capital line, and the drawdown from the ledger's high
// water as a green area below zero on a strip under it, on one time axis. A missed
// observation is a gap point: both lines break there and nothing is drawn across it.

type Point = [number, number | null];
type LineItem = Point | { value: Point; symbol: string; symbolSize: number };

export const equitySeriesName = "模型權益";
export const drawdownSeriesName = "回撤";
const basisWords: Record<NonNullable<EquityPoint["basis"]>, string> = { verified_snapshot: "帳戶快照", flat_realized: "空手·帳本已實現" };
export const endStatusWords: Record<EquitySummary["end_status"], string> = { current: "目前", last_session_mark: "上個時段收盤", stale: "已過期", unknown: "未知" };
const drawdownStatusWords: Record<EquitySummary["max_drawdown_status"], string> = { observed_complete: "完整觀測", lower_bound: "下限", unknown: "未知" };

const instant = (point: EquityPoint) => Date.parse(point.at);
const timed = (points: EquityPoint[]) => points.filter((point) => Number.isFinite(instant(point))).sort((left, right) => instant(left) - instant(right));

// A value with a break on both sides gets a dot, since a line cannot show a single point.
function lineData(series: Point[]): LineItem[] {
  return series.map((point, index) => {
    const isolated = point[1] !== null && (series[index - 1]?.[1] ?? null) === null && (series[index + 1]?.[1] ?? null) === null;
    return isolated ? { value: point, symbol: "circle", symbolSize: 4 } : point;
  });
}

/** The observation (or gap) at a crosshair position: the point nearest to it. */
export function equityPointAt(equity: PortfolioEquityResponse, at: number): EquityPoint | null {
  let best: EquityPoint | null = null;
  for (const point of timed(equity.points)) if (best === null || Math.abs(instant(point) - at) < Math.abs(instant(best) - at)) best = point;
  return best;
}

export function equityTooltip(equity: PortfolioEquityResponse, at: number, markers: Record<string, string> = {}): string {
  const point = equityPointAt(equity, at);
  if (!point) return "";
  const lines = [formatTime(point.at)];
  if (point.kind === "gap") {
    lines.push(tooltipRow(undefined, equitySeriesName, "—", "漏觀測（斷線）"));
    return lines.join("\n");
  }
  lines.push(tooltipRow(point.equity_twd === null ? undefined : markers.equity, "權益", formatMoney(point.equity_twd, false), point.basis ? basisWords[point.basis] : undefined));
  lines.push(tooltipRow(point.drawdown_twd === null ? undefined : markers.drawdown, drawdownSeriesName,
    point.drawdown_twd === null ? "—" : formatMoney(point.drawdown_twd, false) + " · " + formatPercentValue(point.drawdown_pct)));
  return lines.join("\n");
}

// The equity strip and the drawdown strip under it, sharing one time axis.
const grids = [{ top: 54, bottom: "36%" }, { top: "70%", bottom: 14 }];
const hour = 3_600_000;

export function modelEquityOption(equity: PortfolioEquityResponse, palette: ChartPalette): ChartOption {
  const points = timed(equity.points);
  const first = points.length ? instant(points[0]) : 0;
  const last = points.length ? instant(points[points.length - 1]) : 0;
  // A single observation still needs an axis with a width.
  const [from, to] = first === last ? [first - hour, last + hour] : [first, last];
  const capital = equity.model_capital_twd;
  const capitalLabel = "模型資金 " + formatNumber(capital);
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, [equitySeriesName, { name: drawdownSeriesName, icon: "rect", itemStyle: { color: palette.pnlDown } }]),
    axisPointer: { link: [{ xAxisIndex: "all" }] },
    grid: grids.map((grid) => ({ left: plotLeft, right: plotRight, ...grid })),
    tooltip: tooltipFrame(palette, (params) => {
      const value = Number(axisValueOf(params));
      return Number.isFinite(value) ? equityTooltip(equity, value, markersOf(params)) : "";
    }),
    xAxis: [
      timeTopAxis(palette, from, to),
      { type: "time", gridIndex: 1, min: from, max: to, axisLine: { lineStyle: { color: palette.lineStrong } }, axisTick: { show: false }, axisLabel: { show: false },
        splitLine: { show: false }, axisPointer: { label: { show: false } } },
    ],
    yAxis: [
      // Round bounds around the equity and the capital line (scale: true does not force zero).
      rightValueAxis(palette, { scale: true, boundaryGap: ["6%", "6%"] }),
      rightValueAxis(palette, { gridIndex: 1, max: 0, splitNumber: 2, name: "回撤 TWD", nameLocation: "start", nameGap: 6,
        nameTextStyle: { color: palette.muted, fontSize: 11, align: "right" } }, (value) => formatSignedNumber(Math.round(value))),
    ],
    media: compactMedia(),
    series: [
      {
        id: "equity", name: equitySeriesName, type: "line", z: 3, connectNulls: false, symbol: "none", showSymbol: true,
        data: lineData(points.map((point): Point => [instant(point), point.kind === "gap" ? null : point.equity_twd])),
        lineStyle: { color: palette.price, width: 1.5 }, itemStyle: { color: palette.price }, emphasis: { disabled: true },
      },
      {
        id: "capital", name: capitalLabel, type: "line", z: 2, silent: true, symbol: "none", data: [[from, capital], [to, capital]],
        lineStyle: { color: palette.muted, width: 1, type: "dashed" }, itemStyle: { color: palette.muted }, emphasis: { disabled: true },
        endLabel: { show: true, formatter: capitalLabel, align: "right", verticalAlign: "bottom", distance: -4, padding: [0, 0, 3, 0], color: palette.muted, fontSize: 11, fontFamily: palette.font },
      },
      {
        id: "drawdown", name: drawdownSeriesName, type: "line", xAxisIndex: 1, yAxisIndex: 1, connectNulls: false, symbol: "none", showSymbol: true,
        data: lineData(points.map((point): Point => [instant(point), point.kind === "gap" || point.drawdown_twd === null ? null : -point.drawdown_twd])),
        lineStyle: { color: palette.pnlDown, width: 1 }, itemStyle: { color: palette.pnlDown }, areaStyle: { color: palette.pnlDown, opacity: 0.3 }, emphasis: { disabled: true },
      },
    ],
  } as ChartOption;
}

/** The chart's label: the window, the observations, the end value and the drawdown, for assistive technology and tests. */
export function describeModelEquity(equity: PortfolioEquityResponse): string {
  const { summary, window } = equity;
  const lowerBound = summary.max_drawdown_status === "lower_bound" ? "至少 " : "";
  // An unknown end (a snapshot after now) is not shown as the end value.
  const end = summary.end_status === "unknown" ? "—" : formatMoney(summary.end_equity_twd, false);
  return "模型權益 " + (window.from ?? "—") + " 至 " + (window.to ?? "—") + "：" + summary.observation_count + " 個觀測，期末 " + end
    + "（" + endStatusWords[summary.end_status] + "），本區間最大回撤 " + (summary.max_drawdown_status === "unknown" ? "—" : lowerBound + formatMoney(summary.max_drawdown_twd, false))
    + "（" + drawdownStatusWords[summary.max_drawdown_status] + "），漏觀測 " + summary.missed_gap_count + " 段";
}
