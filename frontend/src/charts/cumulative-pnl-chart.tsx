import { useMemo } from "react";
import { EmptyBlock } from "../components";
import { formatMoney } from "../format";
import type { PerformancePoint } from "../types";
import { EChart } from "./echart";
import { cumulativePnlOption, hasKnownCumulative } from "./options/cumulative-pnl";
import { useChartPalette } from "./palette";

export function CumulativePnlChart({ points }: { points: PerformancePoint[] }) {
  const palette = useChartPalette();
  const option = useMemo(() => cumulativePnlOption(points, palette), [points, palette]);
  if (!hasKnownCumulative(points)) return <EmptyBlock message="目前沒有可靠的損益曲線資料" />;
  let lastKnown = points.length - 1;
  while (lastKnown > 0 && (points[lastKnown].cumulative_net_realized_pnl_twd ?? null) === null) lastKnown -= 1;
  const unknownAfter = points.length - 1 - lastKnown;
  return (
    <EChart
      name="cumulative-pnl"
      zoomKey={points.length ? points[0].trading_date + ".." + points[points.length - 1].trading_date : ""}
      label={"累計已實現淨損益曲線，共 " + points.length + " 個交易日，最近可靠值 " + formatMoney(points[lastKnown].cumulative_net_realized_pnl_twd) + (unknownAfter > 0 ? "，其後 " + unknownAfter + " 日無可靠資料" : "")}
      option={option}
    />
  );
}
