import { useMemo } from "react";
import { useSettings } from "../settings";
import type { PortfolioEquityResponse } from "../types";
import { EChart } from "./echart";
import { describeModelEquity, modelEquityOption } from "./options/model-equity";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when the equity has no observation.
export function ModelEquityChart({ equity }: { equity: PortfolioEquityResponse }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const option = useMemo(() => modelEquityOption(equity, palette), [equity, palette, displayTimeZone]);
  return <EChart name="model-equity" size="lg" label={describeModelEquity(equity)} option={option} />;
}
