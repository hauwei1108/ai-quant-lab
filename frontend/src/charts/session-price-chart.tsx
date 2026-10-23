import { useMemo } from "react";
import { formatNumber, formatTime, positionKind, strategyName } from "../format";
import { useSettings } from "../settings";
import type { DecisionSummary, HistoricalTrade, TradingSessionView } from "../types";
import { EChart } from "./echart";
import { describeSessionPrice, sessionChartModel, sessionPriceOption } from "./options/session-price";
import { describeTradeLevels, tradeLevelsModel, tradeLevelsOption } from "./options/trade-levels";
import { useChartPalette } from "./palette";

// FreqUI's chart pane for one trading date: a toolbar line (strategy | contract |
// series and marker counts), then the canvas with its legend, main chart, P&L
// sub-chart and zoom slider. A Portfolio date has no price marks (the model ledger
// keeps none), so it draws only the levels its trades recorded. A date with neither
// keeps the full pane with its toolbar and says so in one line in the middle; no
// line is drawn from nothing.
export function SessionPriceChart({ session, decision, trades, tradingDate, isToday }: {
  session: TradingSessionView;
  decision: DecisionSummary | null | undefined;
  trades: HistoricalTrade[];
  tradingDate: string;
  isToday: boolean;
}) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const model = useMemo(() => sessionChartModel({
    points: session.price_series,
    stopPrice: session.position.stop_price_twd,
    holdingSince: session.holding_since,
    contracts: session.position.contracts,
    orders: session.orders,
    decision,
    trades,
  }), [session, decision, trades]);
  // displayTimeZone is a dependency because axis labels and the tooltip are formatted in it.
  const option = useMemo(() => (model.prices.length ? sessionPriceOption(model, palette) : null), [model, palette, displayTimeZone]);
  const label = useMemo(() => describeSessionPrice(model), [model, displayTimeZone]);
  const levels = useMemo(() => tradeLevelsModel(trades, tradingDate), [trades, tradingDate]);
  const showLevels = !option && levels.pins.length > 0;
  const levelsOption = useMemo(() => (showLevels ? tradeLevelsOption(levels, palette) : null), [showLevels, levels, palette, displayTimeZone]);
  const levelsLabel = useMemo(() => describeTradeLevels(levels), [levels, displayTimeZone]);
  const strategy = session.strategy;
  const hasReportedPnl = model.pnl.some(([, value]) => value !== null);
  // An open position whose entry is not on this chart (carried in from an earlier date)
  // is named in the toolbar, so "成交 0" is not read as "never entered".
  const position = session.position;
  const holdingSince = session.holding_since ? Date.parse(session.holding_since) : Number.NaN;
  const carriedEntry = positionKind(position) === "open" && !model.fills.some((fill) => fill.effect === "entry")
    && (!Number.isFinite(holdingSince) || !model.prices.length || holdingSince < model.prices[0][0]);
  const counts = levelsOption
    ? "模型帳本 · 進場 " + levels.pins.filter((pin) => pin.kind !== "exit").length + " · 出場 " + levels.pins.filter((pin) => pin.kind === "exit").length
    : "60 秒價格 · 決策訊號 " + model.signals.length + " · 成交 " + model.fills.length;
  // Each item carries the separator before it, so a wrapped line never ends in "｜".
  const items = [
    <span key="strategy" title={strategy ? strategyName(strategy.id) + " " + strategy.version : "策略身分未確認"}>策略 {strategy?.version || "—"}</span>,
    <span key="contract">{position.contract ?? "合約 —"}</span>,
    <span key="counts">{counts}</span>,
    ...(carriedEntry ? [<span key="entry" data-testid="carried-entry">進場 {session.holding_since ? formatTime(session.holding_since) + " " : ""}@ {formatNumber(position.entry_price_twd)}（不在本日圖內）</span>] : []),
  ];
  // An open position the session knows, on a date without marks or levels: its recorded prices in words
  // (a price it lacks reads "—", so the line never drops because one price is missing).
  const held = positionKind(position) === "open";
  return <>
    <p className="chart-toolbar" data-testid="price-toolbar">
      {items.map((item, index) => <span key={item.key} className={"toolbar-item" + (item.key === "entry" ? " toolbar-item-wrap" : "")}>
        {index > 0 && <span className="chart-toolbar-sep" aria-hidden="true">｜</span>}{item}</span>)}
    </p>
    {option ? <>
      <EChart name="session-price" size="lg" label={label} option={option} zoomKey={tradingDate} />
      <p className="chart-note">{hasReportedPnl
        ? "下方子圖是券商回報的未實現損益；0 可能代表券商沒有回報，不一定是持平。沒有回報的時點留白。"
        : "下方子圖：券商沒有回報未實現損益，留白不代表 0。"}</p>
    </> : levelsOption ? <>
      <EChart name="trade-levels" size="lg" label={levelsLabel} option={levelsOption} />
      <p className="chart-note">模型帳本不保存逐分鐘價格：只畫已記錄的進出場價與停損價，不畫價格線；進場點的時間是帳本確認時間，不是成交時間。</p>
    </> : <p className="chart-empty" data-testid="price-empty">
      <span>{isToday ? "今日" : "當日"}沒有持倉期間的價格紀錄</span>
      {held && <span>持倉中：進場 {formatNumber(position.entry_price_twd)} 點 · 停損 {formatNumber(position.stop_price_twd)} 點（沒有價格紀錄）</span>}
    </p>}
  </>;
}
