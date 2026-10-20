import { useMemo } from "react";
import { EmptyBlock } from "../components";
import { useSettings } from "../settings";
import type { TradingSessionView } from "../types";
import { EChart } from "./echart";
import { describeSessionPrice, sessionPriceOption } from "./options/session-price";
import { useChartPalette } from "./palette";

export function SessionPriceChart({ session }: { session: TradingSessionView }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const points = session.price_series;
  const stopPrice = session.position.stop_price_twd;
  const orders = session.orders;
  // displayTimeZone is a dependency because axis labels are formatted in it.
  const option = useMemo(
    () => (points.length < 2 ? null : sessionPriceOption({ points, stopPrice, orders }, palette)),
    [points, stopPrice, orders, palette, displayTimeZone],
  );
  if (!option) return <EmptyBlock message="目前沒有足夠的可靠盤中價格序列；不會以假資料繪圖" />;
  return <EChart name="session-price" size="lg" label={describeSessionPrice({ points, stopPrice, orders })} option={option} />;
}
