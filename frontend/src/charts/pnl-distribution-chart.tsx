import { useMemo } from "react";
import type { HistogramBin } from "./aggregate";
import { EChart } from "./echart";
import { describePnlDistribution, pnlDistributionOption } from "./options/pnl-distribution";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when no trade is counted.
export function PnlDistributionChart({ bins }: { bins: HistogramBin[] }) {
  const palette = useChartPalette();
  const option = useMemo(() => pnlDistributionOption(bins, palette), [bins, palette]);
  return <EChart name="pnl-distribution" label={describePnlDistribution(bins)} option={option} />;
}
