import { useMemo } from "react";
import { formatMoney, formatShortDate } from "../format";
import { useSettings } from "../settings";
import type { PerformancePoint } from "../types";
import { EChart } from "./echart";
import { pnlTrendOption, recordedDays } from "./options/pnl-trend";
import { useChartPalette } from "./palette";

export function PnlTrendChart({ points }: { points: PerformancePoint[] }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => pnlTrendOption(points, palette), [points, palette, displayTimeZone]);
  const days = recordedDays(points);
  const unknown = days.filter((day) => day.net_realized_pnl_twd === null).length;
  const last = days[days.length - 1];
  return (
    <EChart
      name="pnl-trend"
      zoomKey={days.length ? days[0].trading_date + ".." + last.trading_date : ""}
      label={"每日淨損益走勢與完整交易筆數，共 " + days.length + " 個有紀錄日" + (unknown ? "，其中 " + unknown + " 日沒有可靠損益" : "") + (last ? "，最近 " + formatShortDate(last.trading_date) + " " + formatMoney(last.net_realized_pnl_twd) : "")}
      option={option}
    />
  );
}
