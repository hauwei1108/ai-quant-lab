import { formatNumber, formatPercent } from "../../format";
import { binLabel, binRange, type HistogramBin } from "../aggregate";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";
import { markersOf, plotLeft, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

// FreqUI's profit distribution for the counted trades: one bar per fixed-width TWD bin
// anchored at 0 (aggregate.ts histogramBins), so a bin holds only losses (green), only
// profits (red) or only trades of exactly 0 (grey). An empty bin between two occupied
// ones is a true count of 0 among the counted trades.

const binColor = (palette: ChartPalette, bin: HistogramBin) => (bin.kind === "loss" ? palette.pnlDown : bin.kind === "profit" ? palette.pnlUp : palette.muted);
const totalOf = (bins: HistogramBin[]) => bins.reduce((sum, bin) => sum + bin.count, 0);

export function distributionTooltip(bins: HistogramBin[], index: number, markers: Record<string, string> = {}): string {
  const bin = bins[index];
  if (!bin) return "";
  const total = totalOf(bins);
  return [binRange(bin), tooltipRow(markers.count, "交易筆數", formatNumber(bin.count) + " 筆", total ? "占 " + formatPercent(bin.count / total) : undefined)].join("\n");
}

export function pnlDistributionOption(bins: HistogramBin[], palette: ChartPalette): ChartOption {
  const labels = bins.map(binLabel);
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    grid: { left: plotLeft, right: plotRight, top: 34, bottom: 14 },
    tooltip: tooltipFrame(palette, (params: unknown) => {
      const first = Array.isArray(params) ? params[0] : params;
      return distributionTooltip(bins, (first as { dataIndex?: number } | undefined)?.dataIndex ?? -1, markersOf(params));
    }),
    xAxis: topAxis(palette, { type: "category", data: labels, axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } } }, (value) => String(value)),
    yAxis: rightValueAxis(palette, { min: 0, minInterval: 1, name: "筆數", nameLocation: "start", nameGap: 6, nameTextStyle: { color: palette.muted, fontSize: 11, align: "right" } }),
    series: [{
      id: "count",
      name: "交易筆數",
      type: "bar",
      barCategoryGap: "8%",
      data: bins.map((bin) => ({ value: bin.count, itemStyle: { color: binColor(palette, bin) } })),
      emphasis: { disabled: true },
    }],
  } as ChartOption;
}

/** The chart's label: the bin width, the loss / flat / profit counts and the largest bin. */
export function describePnlDistribution(bins: HistogramBin[]): string {
  const count = (kind: HistogramBin["kind"]) => bins.filter((bin) => bin.kind === kind).reduce((sum, bin) => sum + bin.count, 0);
  const sized = bins.find((bin) => bin.kind !== "flat");
  const largest = bins.reduce<HistogramBin | null>((best, bin) => (best === null || bin.count > best.count ? bin : best), null);
  return "逐筆淨損益分布，每格 " + formatNumber(sized ? sized.to - sized.from : 100) + " TWD：虧損 " + count("loss") + " 筆、= 0 " + count("flat") + " 筆、獲利 " + count("profit") + " 筆"
    + (largest ? "；最多的一格 " + binRange(largest) + "，" + largest.count + " 筆" : "");
}
