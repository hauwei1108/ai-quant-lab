import { useMemo } from "react";
import { formatShortDate } from "../format";
import { useSettings } from "../settings";
import { EChart } from "./echart";
import { strategyCumulativeOption, strategyDailyOption, type StrategyLine } from "./options/strategy-pnl";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when there is no proven day.
export function StrategyCumulativeChart({ days, lines }: { days: string[]; lines: StrategyLine[] }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => strategyCumulativeOption(days, lines, palette), [days, lines, palette, displayTimeZone]);
  return <EChart name="strategy-cumulative" option={option}
    label={"各策略累計淨損益階梯線，" + lines.length + " 個策略與帳戶合計，" + days.length + " 個已確認交易日，至 " + formatShortDate(days[days.length - 1])} />;
}

export function StrategyDailyChart({ days, lines }: { days: string[]; lines: StrategyLine[] }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => strategyDailyOption(days, lines, palette), [days, lines, palette, displayTimeZone]);
  return <EChart name="strategy-daily" option={option}
    label={"各策略每日淨損益堆疊長條，" + lines.length + " 個策略，" + days.length + " 個已確認交易日"} />;
}
