import { useMemo } from "react";
import { strategyName } from "../format";
import { useSettings } from "../settings";
import type { DecisionSummary, HistoricalTrade, TradingSessionView } from "../types";
import { EChart } from "./echart";
import { describeSessionPrice, sessionChartModel, sessionPriceOption } from "./options/session-price";
import { useChartPalette } from "./palette";

// FreqUI's chart pane for one trading date: a toolbar line (strategy | contract |
// series and marker counts), then the canvas with its legend, main chart, P&L
// sub-chart and zoom slider. A date without price marks keeps the toolbar and says
// so in one line; no line is drawn from nothing.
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
  return <>
    <p className="chart-toolbar" data-testid="price-toolbar">
      <span title={strategy ? strategyName(strategy.id) + " " + strategy.version : "策略身分未確認"}>策略 {strategy?.version || "—"}</span>
      <span className="chart-toolbar-sep" aria-hidden="true">｜</span>
      <span>{session.position.contract ?? "合約 —"}</span>
      <span className="chart-toolbar-sep" aria-hidden="true">｜</span>
      <span>60 秒價格 · 決策訊號 {model.signals.length} · 成交 {model.fills.length}</span>
    </p>
    {option ? <>
      <EChart name="session-price" size="lg" label={label} option={option} zoomKey={tradingDate} />
      <p className="chart-note">{hasReportedPnl
        ? "下方子圖是券商回報的未實現損益；0 可能代表券商沒有回報，不一定是持平。沒有回報的時點留白。"
        : "下方子圖：券商沒有回報未實現損益，留白不代表 0。"}</p>
    </> : <p className="chart-empty" data-testid="price-empty">{isToday ? "今日" : "當日"}沒有持倉期間的價格紀錄</p>}
  </>;
}
