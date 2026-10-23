import { codeLabel, formatMoney, formatSignedNumber, formatTime, sideSign, strategyLabel } from "../../format";
import type { HistoricalTrade } from "../../types";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import { compactMedia, itemTooltipFrame, legendFrame, plotLeft, plotRight, rightValueAxis, timeTopAxis, tooltipRow } from "./frame";

// FreqUI's trades log chart for the counted trades: one point per trade at its exit fill
// time and net P&L, in the Taiwan colours. Direction is the shape (circle long, diamond
// short), never a P&L colour or a ▲▼ (those mean profit and loss). The model ledger keeps
// no entry fill time, so only the exit is placed; a trade without an exit time or a
// direction is not drawn, and the caller counts it.

export interface ScatterTrade { trade: HistoricalTrade; at: number; net: number; direction: 1 | -1 }

/** The trades the scatter can place: an exit time, a net and a direction. */
export function scatterTrades(trades: HistoricalTrade[]): { placed: ScatterTrade[]; noExit: number; noDirection: number } {
  const placed: ScatterTrade[] = [];
  let noExit = 0, noDirection = 0;
  for (const trade of trades) {
    const at = trade.exit_at ? Date.parse(trade.exit_at) : Number.NaN;
    const direction = sideSign(trade.direction ?? trade.side);
    if (!Number.isFinite(at)) noExit++;
    else if (direction === null) noDirection++;
    else if (trade.net_pnl_twd !== null) placed.push({ trade, at, net: trade.net_pnl_twd, direction });
  }
  return { placed, noExit, noDirection };
}

const directionName = (direction: 1 | -1) => (direction === 1 ? "多單" : "空單");
const seriesNames = { long: "多單", short: "空單" };

export function scatterTooltip(item: ScatterTrade, marker?: string): string {
  const { trade } = item;
  return [
    "出場 " + formatTime(trade.exit_at),
    tooltipRow(undefined, "策略", strategyLabel(trade.strategy_id, trade.strategy_version)),
    tooltipRow(undefined, "合約", (trade.contract ?? "—") + " · " + directionName(item.direction)),
    tooltipRow(marker, "淨損益", formatMoney(item.net)),
    tooltipRow(undefined, "出場原因", trade.exit_reason ? codeLabel(trade.exit_reason) ?? trade.exit_reason : "—"),
    tooltipRow(undefined, "持有", trade.holding_trading_days === null ? "—" : trade.holding_trading_days + " 日"),
  ].join("\n");
}

const hour = 3_600_000;

export function tradeScatterOption(trades: HistoricalTrade[], palette: ChartPalette): ChartOption {
  const { placed } = scatterTrades(trades);
  const times = placed.map((item) => item.at);
  const first = times.length ? Math.min(...times) : 0;
  const last = times.length ? Math.max(...times) : 0;
  // Room at both ends so an edge point is not cut.
  const pad = Math.max((last - first) * 0.03, hour);
  const groups = ([[1, "long", "circle"], [-1, "short", "diamond"]] as const).map(([direction, id, symbol]) => ({ id, symbol, items: placed.filter((item) => item.direction === direction) }));
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, groups.map((group) => ({ name: seriesNames[group.id], icon: group.symbol, itemStyle: { color: palette.muted } }))),
    grid: { left: plotLeft, right: plotRight, top: 54, bottom: 14 },
    tooltip: itemTooltipFrame(palette, (params: unknown) => {
      const { seriesId, dataIndex, marker } = (params ?? {}) as { seriesId?: string; dataIndex?: number; marker?: unknown };
      const item = groups.find((group) => group.id === seriesId)?.items[dataIndex ?? -1];
      return item ? scatterTooltip(item, typeof marker === "string" ? marker : undefined) : "";
    }),
    xAxis: timeTopAxis(palette, first - pad, last + pad),
    // Zero stays in range, so the sign of every point is unambiguous.
    yAxis: rightValueAxis(palette, { scale: false }, (value) => formatSignedNumber(Math.round(value))),
    media: compactMedia(),
    series: groups.map((group) => ({
      id: group.id,
      name: seriesNames[group.id],
      type: "scatter" as const,
      symbol: group.symbol,
      symbolSize: 9,
      data: group.items.map((item) => ({ value: [item.at, item.net], itemStyle: { color: pnlColor(palette, item.net) } })),
    })),
  } as ChartOption;
}

/** The chart's label: the count, wins and losses, and the best and worst net. */
export function describeTradeScatter(trades: HistoricalTrade[]): string {
  const nets = scatterTrades(trades).placed.map((item) => item.net);
  if (!nets.length) return "沒有可畫的完整交易";
  return "逐筆交易的出場時間與扣費後淨損益，共 " + nets.length + " 筆：獲利 " + nets.filter((value) => value > 0).length + " 筆、虧損 " + nets.filter((value) => value < 0).length
    + " 筆，最佳 " + formatMoney(Math.max(...nets)) + "，最差 " + formatMoney(Math.min(...nets));
}
