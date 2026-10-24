import { formatClock, formatMoney, formatNumber, formatSignedNumber, grossPoints, sideSign } from "../../format";
import type { HistoricalTrade } from "../../types";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import { compactMedia, itemTooltipFrame, legendFrame, plotLeft, plotRight, rightValueAxis, timeTopAxis, type LegendEntry } from "./frame";

// A Portfolio day without 60-second marks (the model ledger keeps none): only the
// levels the ledger recorded, the entry, the exit and the stop, at the times it
// recorded them. There is no price line and no entry-price line (layout decision
// 2026-10-20 item 3: no line drawn from nothing). The entry time is the ledger's open
// confirmation (or the Risk authorization), never a fill time, and a stop is a segment
// only between two recorded pins of its trade; otherwise it is a tick at the one pin.

export interface LevelPin { at: number; price: number; kind: "entry_confirmed" | "entry_authorized" | "exit"; direction: 1 | -1 | null; points: number | null; netTwd: number | null; tradeId: string }
/** to null: a tick at `from` only. */
export interface StopMark { from: number; to: number | null; price: number; tradeId: string }
export interface TradeLevelsModel { pins: LevelPin[]; stops: StopMark[]; start: number; end: number }

const instant = (value: string | null | undefined) => {
  const parsed = value ? Date.parse(value) : Number.NaN;
  return Number.isFinite(parsed) ? parsed : null;
};
const minute = 60_000;

export function tradeLevelsModel(trades: HistoricalTrade[], tradingDate: string): TradeLevelsModel {
  const pins: LevelPin[] = [];
  const stops: StopMark[] = [];
  for (const trade of trades) {
    if (trade.source !== "portfolio_ledger") continue;
    const direction = sideSign(trade.direction ?? trade.side);
    let entry: LevelPin | null = null;
    let exit: LevelPin | null = null;
    if (trade.entry_trading_date === tradingDate && trade.entry_price_twd !== null) {
      const confirmed = instant(trade.entry_recorded_at);
      const authorized = instant(trade.entry_authorized_at);
      const at = confirmed ?? authorized;
      if (at !== null) entry = { at, price: trade.entry_price_twd, kind: confirmed !== null ? "entry_confirmed" : "entry_authorized", direction, points: null, netTwd: null, tradeId: trade.id };
    }
    const exitAt = instant(trade.exit_at);
    if (trade.lifecycle === "closed" && trade.exit_trading_date === tradingDate && exitAt !== null && trade.exit_price_twd !== null) {
      exit = { at: exitAt, price: trade.exit_price_twd, kind: "exit", direction, points: grossPoints(direction, trade.entry_price_twd, trade.exit_price_twd), netTwd: trade.net_pnl_twd, tradeId: trade.id };
    }
    for (const pin of [entry, exit]) if (pin) pins.push(pin);
    if (trade.stop_price_twd === null || (!entry && !exit)) continue;
    stops.push(entry && exit ? { from: entry.at, to: exit.at, price: trade.stop_price_twd, tradeId: trade.id }
      : { from: (entry ?? exit)!.at, to: null, price: trade.stop_price_twd, tradeId: trade.id });
  }
  pins.sort((left, right) => left.at - right.at);
  if (!pins.length) return { pins, stops, start: 0, end: 0 };
  const first = pins[0].at;
  const last = pins[pins.length - 1].at;
  // Room around the pins only to frame the axis; nothing is drawn across it.
  const pad = Math.max((last - first) * 0.02, 30 * minute);
  return { pins, stops, start: first - pad, end: last + pad };
}

const directionName = (direction: 1 | -1 | null) => (direction === 1 ? "多單" : direction === -1 ? "空單" : "方向未確認");
const pointsText = (points: number | null) => (points === null ? "—" : formatSignedNumber(points)) + " 點";

export function levelTooltip(pin: LevelPin): string {
  if (pin.kind === "entry_confirmed") return "開倉確認 " + formatClock(pin.at) + " · " + directionName(pin.direction) + " · " + formatNumber(pin.price) + " 點（成交時間未保存）";
  if (pin.kind === "entry_authorized") return "授權時間 " + formatClock(pin.at) + "（非確認、非成交） · " + directionName(pin.direction) + " · " + formatNumber(pin.price) + " 點";
  return "出場成交 " + formatClock(pin.at) + " · " + formatNumber(pin.price) + " 點 · 毛 " + pointsText(pin.points) + " · 淨 " + formatMoney(pin.netTwd);
}

const stopText = (stop: StopMark) => "停損 " + formatNumber(stop.price);
const entryGroups = [[1, "entries-long", "進場（多單）"], [-1, "entries-short", "進場（空單）"], [null, "entries-unknown", "進場（方向未確認）"]] as const;

export function tradeLevelsOption(model: TradeLevelsModel, palette: ChartPalette): ChartOption {
  const fill = (direction: 1 | -1 | null) => (direction === 1 ? palette.fillLong : direction === -1 ? palette.fillShort : palette.muted);
  const entries = entryGroups.map(([direction, id, name]) => ({ id, name, direction, pins: model.pins.filter((pin) => pin.kind !== "exit" && pin.direction === direction) }))
    .filter((group) => group.pins.length > 0);
  const exits = model.pins.filter((pin) => pin.kind === "exit");
  const segments = model.stops.filter((stop) => stop.to !== null);
  const ticks = model.stops.filter((stop) => stop.to === null);
  const legend: LegendEntry[] = [
    ...entries.map((group) => ({ name: group.name, icon: "pin", itemStyle: { color: fill(group.direction) } })),
    ...(exits.length ? [{ name: "出場", icon: "pin", itemStyle: { color: palette.muted } }] : []),
    ...(model.stops.length ? [{ name: "停損", itemStyle: { color: palette.warn }, lineStyle: { color: palette.warn } }] : []),
  ];
  const stopLabel = { color: palette.warn, fontWeight: 700, fontSize: 12, fontFamily: palette.font };
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, legend),
    grid: { left: plotLeft, right: plotRight, top: 54, bottom: 14 },
    tooltip: itemTooltipFrame(palette, (params: unknown) => {
      const { seriesId, dataIndex } = (params ?? {}) as { seriesId?: string; dataIndex?: number };
      const index = dataIndex ?? -1;
      const pin = seriesId === "exits" ? exits[index] : entries.find((group) => group.id === seriesId)?.pins[index];
      if (pin) return levelTooltip(pin);
      const stop = seriesId === "stop-ticks" ? ticks[index] : segments.find((segment) => "stop-" + segment.tradeId === seriesId);
      return stop ? stopText(stop) + " 點" : "";
    }),
    xAxis: timeTopAxis(palette, model.start, model.end),
    // ECharts picks round bounds around the recorded levels (scale: true does not force zero).
    yAxis: rightValueAxis(palette, { scale: true, boundaryGap: ["12%", "12%"] }),
    media: compactMedia(),
    series: [
      ...entries.map((group) => ({
        id: group.id, name: group.name, type: "scatter" as const, symbol: "pin", symbolSize: 22, z: 6, itemStyle: { color: fill(group.direction), opacity: 0.95 },
        // The pin stands above the recorded price; its tip is the price.
        data: group.pins.map((pin) => ({ value: [pin.at, pin.price], symbolOffset: [0, "-50%"] })),
      })),
      ...(exits.length ? [{
        id: "exits", name: "出場", type: "scatter" as const, symbol: "pin", symbolSize: 22, z: 7,
        data: exits.map((pin) => ({
          value: [pin.at, pin.price],
          // Exit pins hang below the price, labelled with the trade's net TWD in its P&L
          // colour on the panel colour, as in the trade table; gross points are in the tooltip.
          symbolRotate: 180, symbolOffset: [0, "50%"], itemStyle: { color: fill(pin.direction), opacity: 0.95 },
          label: { show: true, position: (pin.at > (model.start + model.end) / 2 ? "left" : "right") as "left" | "right", distance: 4, offset: [0, 16],
            formatter: formatMoney(pin.netTwd), fontWeight: 700, fontSize: 12, fontFamily: palette.font,
            color: pnlColor(palette, pin.netTwd), backgroundColor: palette.panel, borderColor: pnlColor(palette, pin.netTwd), borderWidth: 1, borderRadius: 2, padding: [2, 5] },
        })),
      }] : []),
      // A stop between two recorded pins of its trade: a dashed segment with only its two ends.
      ...segments.map((stop) => ({
        id: "stop-" + stop.tradeId, name: "停損", type: "line" as const, data: [[stop.from, stop.price], [stop.to!, stop.price]], symbol: "none", z: 4,
        lineStyle: { color: palette.warn, width: 1.5, type: "dashed" as const }, itemStyle: { color: palette.warn }, emphasis: { disabled: true },
        endLabel: { show: true, formatter: stopText(stop), distance: 6, ...stopLabel },
      })),
      // A stop with one pin on this date (a lot carried in, or still open): a short tick there.
      ...(ticks.length ? [{
        id: "stop-ticks", name: "停損", type: "scatter" as const, symbol: "rect", symbolSize: [14, 2], z: 5, itemStyle: { color: palette.warn },
        data: ticks.map((stop) => ({ value: [stop.from, stop.price], label: { show: true, position: "right" as const, distance: 4, formatter: stopText(stop), ...stopLabel } })),
      }] : []),
    ],
  } as ChartOption;
}

/** The chart's label: every recorded level with its time, and that no price line is drawn. */
export function describeTradeLevels(model: TradeLevelsModel): string {
  const parts = ["模型帳本記錄的進出場價與停損價，不畫價格線"];
  for (const pin of model.pins) {
    if (pin.kind === "exit") parts.push("出場 " + formatNumber(pin.price) + "（" + formatClock(pin.at) + "） 毛 " + pointsText(pin.points) + " 淨 " + formatMoney(pin.netTwd));
    else parts.push("進場" + directionName(pin.direction) + " " + formatNumber(pin.price) + "（" + (pin.kind === "entry_confirmed" ? "開倉確認 " : "授權 ") + formatClock(pin.at) + "）");
  }
  for (const stop of model.stops) parts.push(stopText(stop) + (stop.to === null ? "（" + formatClock(stop.from) + "）" : "（" + formatClock(stop.from) + "–" + formatClock(stop.to) + "）"));
  return parts.join("，");
}
