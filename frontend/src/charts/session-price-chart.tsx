import { useMemo } from "react";
import { formatNumber, formatTime, positionKind, strategyName } from "../format";
import { useSettings } from "../settings";
import type { DecisionSummary, HistoricalTrade, TradingSessionView } from "../types";
import { EChart } from "./echart";
import { describeSessionPrice, sessionChartModel, sessionPriceOption } from "./options/session-price";
import { useChartPalette } from "./palette";

// FreqUI's chart pane for one trading date: a toolbar line (strategy | contract |
// series and marker counts), then the canvas with its legend, main chart, P&L
// sub-chart and zoom slider. A date without price marks keeps the full pane with
// its toolbar and says so in one line in the middle; no line is drawn from nothing.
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
  const strategy = session.strategy;
  const hasReportedPnl = model.pnl.some(([, value]) => value !== null);
  // An open position whose entry is not on this chart (carried in from an earlier date)
  // is named in the toolbar, so "成交 0" is not read as "never entered".
  const position = session.position;
  const holdingSince = session.holding_since ? Date.parse(session.holding_since) : Number.NaN;
  const carriedEntry = positionKind(position) === "open" && !model.fills.some((fill) => fill.effect === "entry")
    && (!Number.isFinite(holdingSince) || !model.prices.length || holdingSince < model.prices[0][0]);
  // Each item carries the separator before it, so a wrapped line never ends in "｜".
  const items = [
    <span key="strategy" title={strategy ? strategyName(strategy.id) + " " + strategy.version : "策略身分未確認"}>策略 {strategy?.version || "—"}</span>,
    <span key="contract">{position.contract ?? "合約 —"}</span>,
    <span key="counts">60 秒價格 · 決策訊號 {model.signals.length} · 成交 {model.fills.length}</span>,
    ...(carriedEntry ? [<span key="entry" data-testid="carried-entry">進場 {session.holding_since ? formatTime(session.holding_since) + " " : ""}@ {formatNumber(position.entry_price_twd)}（不在本日圖內）</span>] : []),
  ];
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
    </> : <p className="chart-empty" data-testid="price-empty">{isToday ? "今日" : "當日"}沒有持倉期間的價格紀錄</p>}
  </>;
}
