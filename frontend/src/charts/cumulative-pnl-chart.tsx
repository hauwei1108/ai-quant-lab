import { useMemo } from "react";
import { formatMoney } from "../format";
import { useSettings } from "../settings";
import type { PerformancePoint } from "../types";
import { EChart } from "./echart";
import { cumulativeDays, cumulativePnlOption, unrealizedTail } from "./options/cumulative-pnl";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when no day has a reliable cumulative value.
export function CumulativePnlChart({ points, unrealized }: { points: PerformancePoint[]; unrealized: number | null }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => cumulativePnlOption(points, palette, unrealized), [points, palette, unrealized, displayTimeZone]);
  const days = cumulativeDays(points);
  let lastKnown = days.length - 1;
  while (lastKnown > 0 && (days[lastKnown].cumulative_net_realized_pnl_twd ?? null) === null) lastKnown -= 1;
  const unknownAfter = days.length - 1 - lastKnown;
  const tail = unrealizedTail(days, unrealized);
  return <>
    <EChart
      name="cumulative-pnl"
      label={"累計已實現淨損益階梯線，共 " + days.length + " 個平日（週末不列），最近可靠值 " + formatMoney(days[lastKnown]?.cumulative_net_realized_pnl_twd) + (unknownAfter > 0 ? "，其後 " + unknownAfter + " 日無可靠資料" : "")}
      option={option}
    />
    <p className="chart-note" data-testid="cumulative-note">{tail
      ? "點線：最近可靠累計加上券商回報未實現 " + formatMoney(tail.unrealized) + "，共 " + formatMoney(tail.to) + "；未實現不是已實現。"
      : "斷線的平日沒有可靠損益（無紀錄或部分資料），不畫成 0；週末不交易，線直接跨過。"}</p>
  </>;
}
