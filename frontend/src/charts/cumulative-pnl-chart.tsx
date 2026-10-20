import { useMemo } from "react";
import { formatMoney } from "../format";
import { useSettings } from "../settings";
import type { PerformancePoint } from "../types";
import { EChart } from "./echart";
import { cumulativePnlOption, unrealizedTail } from "./options/cumulative-pnl";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when no day has a reliable cumulative value.
export function CumulativePnlChart({ points, unrealized }: { points: PerformancePoint[]; unrealized: number | null }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => cumulativePnlOption(points, palette, unrealized), [points, palette, unrealized, displayTimeZone]);
  let lastKnown = points.length - 1;
  while (lastKnown > 0 && (points[lastKnown].cumulative_net_realized_pnl_twd ?? null) === null) lastKnown -= 1;
  const unknownAfter = points.length - 1 - lastKnown;
  const tail = unrealizedTail(points, unrealized);
  return <>
    <EChart
      name="cumulative-pnl"
      zoomKey={points.length ? points[0].trading_date + ".." + points[points.length - 1].trading_date : ""}
      label={"累計已實現淨損益階梯線，共 " + points.length + " 個日曆日，最近可靠值 " + formatMoney(points[lastKnown]?.cumulative_net_realized_pnl_twd) + (unknownAfter > 0 ? "，其後 " + unknownAfter + " 日無可靠資料" : "")}
      option={option}
    />
    <p className="chart-note" data-testid="cumulative-note">{tail
      ? "點線：持倉中，最近可靠累計加上券商回報未實現 " + formatMoney(tail.unrealized) + "，共 " + formatMoney(tail.to) + "；未實現不是已實現。"
      : "斷線的日子沒有可靠損益（包含週末與無紀錄日），不畫成 0。"}</p>
  </>;
}
