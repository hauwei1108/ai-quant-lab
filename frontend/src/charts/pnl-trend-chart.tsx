import { useMemo } from "react";
import { useSettings } from "../settings";
import type { PerformancePoint } from "../types";
import { pnlBuckets, type BucketContext, type Period } from "./aggregate";
import { EChart } from "./echart";
import { describePnlTrend, pnlTrendOption } from "./options/pnl-trend";
import { useChartPalette } from "./palette";

// The caller shows a one-line reason instead when no bucket has a number.
export function PnlTrendChart({ points, period, context }: { points: PerformancePoint[]; period: Period; context: BucketContext }) {
  const palette = useChartPalette();
  const { displayTimeZone } = useSettings();
  const buckets = useMemo(() => pnlBuckets(points, period, context), [points, period, context.firstUnknown, context.from, context.to]);
  const option = useMemo(() => pnlTrendOption(buckets, period, palette), [buckets, period, palette, displayTimeZone]);
  return <EChart name="pnl-trend" label={describePnlTrend(buckets, period)} option={option} />;
}
