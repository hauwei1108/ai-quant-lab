import { useMemo } from "react";
import { useSettings } from "../settings";
import type { HistoricalTrade } from "../types";
import { EChart } from "./echart";
import { describeTradeScatter, tradeScatterOption } from "./options/trade-scatter";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when no trade is counted.
export function TradeScatterChart({ trades }: { trades: HistoricalTrade[] }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => tradeScatterOption(trades, palette), [trades, palette, displayTimeZone]);
  return <EChart name="trade-scatter" label={describeTradeScatter(trades)} option={option} />;
}
