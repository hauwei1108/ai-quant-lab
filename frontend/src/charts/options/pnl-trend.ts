import { codeLabel, formatAxisNumber, formatDate, formatMoney, formatNumber, formatShortDate, formatSignedNumber } from "../../format";
import type { PerformancePoint } from "../../types";
import type { BucketStatus, PartialReason, Period, PnlBucket } from "../aggregate";
import type { ChartOption } from "../echarts";
import { pnlColor, type ChartPalette } from "../palette";
import { compactMedia, legendFrame, longDay, markersOf, plotRight, rightValueAxis, tooltipFrame, tooltipRow, topAxis } from "./frame";

export const trendSeriesName = "淨損益";
export const countSeriesName = "完整交易筆數";

/** The recorded trading days in date order; days without evidence or still to come are not on this axis. A day before the model ledger with evidence stays, as a gap. */
export function recordedDays(points: PerformancePoint[]): PerformancePoint[] {
  return points.filter((point) => point.data_status !== "empty" && point.day_evidence !== "future");
}

/** Room on the left for the trade-count axis labels. */
const countAxisWidth = 34;

// Words shared by the chart, its label and the period table.
export const periodWord: Record<Period, string> = { day: "日", week: "週", month: "月" };
export const bucketStatusWord: Record<BucketStatus, string> = { complete: "已確認", partial: "部分", unknown: "未知", in_progress: "進行中", pre_ledger: "帳本前" };
export const partialReasonWord: Record<PartialReason, string> = { in_progress: "含進行中的今天", pre_ledger: "含帳本前的日子", after_first_unknown: "第一個未知日之後", window_edge: "只含區間內的日子", not_ended: "期間尚未結束" };
const dateParts = (date: string) => date.split("-").map(Number);

/** The bucket's axis label: MM/DD for a day or a week's Monday, YYYY/MM for a month. */
export function bucketAxisLabel(period: Period, key: string): string {
  return period === "month" ? key.replace("-", "/") : formatShortDate(key);
}

/** The bucket's period in full: the day with its weekday, YYYY/MM/DD–MM/DD, or YYYY 年 M 月. */
export function bucketTitle(bucket: Pick<PnlBucket, "period" | "key" | "periodFrom" | "periodTo">): string {
  if (bucket.period === "day") return longDay(bucket.key);
  if (bucket.period === "week") return formatDate(bucket.periodFrom) + "–" + formatShortDate(bucket.periodTo);
  const [year, month] = dateParts(bucket.key + "-01");
  return year + " 年 " + month + " 月";
}

/** The status in words: 部分 and 未知 name their reasons. */
export function bucketStatusText(bucket: PnlBucket): string {
  if (bucket.status === "partial") return "部分（" + bucket.partialReasons.map((reason) => partialReasonWord[reason]).join("、") + "）";
  if (bucket.status === "unknown") return "未知（" + unknownReasonText(bucket.unknownReasons) + "）";
  return bucketStatusWord[bucket.status];
}

export const unknownReasonText = (reasons: string[]) => (reasons.length ? reasons.map((reason) => codeLabel(reason) ?? reason).join("、") : "原因不明");

/** The window part of a bucket cut by the window edge, as MM/DD–MM/DD. */
export const bucketSpanText = (bucket: PnlBucket) => formatShortDate(bucket.from) + "–" + formatShortDate(bucket.to);

// One line per status or partial reason of a bucket, for the tooltip.
function bucketNotes(bucket: PnlBucket): string[] {
  const notes: string[] = [];
  if (bucket.status === "unknown") notes.push("含無法確認日：" + unknownReasonText(bucket.unknownReasons));
  if (bucket.inProgressDays > 0) notes.push("今日進行中不計");
  if (bucket.preLedgerDays > 0) notes.push("帳本開始前 " + bucket.preLedgerDays + " 日不計");
  if (bucket.partialReasons.includes("after_first_unknown")) notes.push("第一個未知日之後（部分）");
  if (bucket.partialReasons.includes("window_edge")) notes.push("區間只含 " + bucketSpanText(bucket));
  if (bucket.futureDays > 0) notes.push("尚未到的 " + bucket.futureDays + " 日不計");
  return notes;
}

const totalDays = (bucket: PnlBucket) => bucket.knownDays + bucket.unknownDays + bucket.inProgressDays + bucket.preLedgerDays + bucket.futureDays;
const bandLabels: Partial<Record<BucketStatus, string>> = { unknown: "未知", in_progress: "進行中", pre_ledger: "帳本前" };

/** The grouped tooltip of one bucket. */
export function bucketTooltip(bucket: PnlBucket, markers: Record<string, string> = {}): string {
  const known = bucket.netPnlTwd !== null;
  return [
    bucketTitle(bucket),
    tooltipRow(known ? markers.net : undefined, trendSeriesName, known ? formatMoney(bucket.netPnlTwd) : "— (無可靠資料)"),
    tooltipRow(bucket.verifiedTrades !== null ? markers.count : undefined, countSeriesName, bucket.verifiedTrades === null ? "—" : formatNumber(bucket.verifiedTrades) + " 筆"),
    tooltipRow(undefined, "狀態", bucketStatusWord[bucket.status], "已確認 " + bucket.knownDays + "/" + totalDays(bucket) + " 日"),
    ...bucketNotes(bucket),
  ].join("\n");
}

// Consecutive buckets with the same status that draws no bar merge into one grey band.
function bandRuns(buckets: PnlBucket[]): Array<{ status: BucketStatus; first: string; last: string; length: number }> {
  const runs: Array<{ status: BucketStatus; first: string; last: string; length: number }> = [];
  for (const [index, bucket] of buckets.entries()) {
    if (!bandLabels[bucket.status]) continue;
    const run = runs[runs.length - 1];
    if (run && buckets[index - 1]?.status === bucket.status) {
      run.last = bucket.key;
      run.length++;
    } else runs.push({ status: bucket.status, first: bucket.key, last: bucket.key, length: 1 });
  }
  return runs;
}

/** More categories than this draw no visible tick mark (they stay for the bands). */
const denseTicks = 40;

/** A band's label is drawn when its run covers at least 3 buckets or the chart has at most 12. */
const labelledBand = (length: number, buckets: number) => length >= 3 || buckets <= 12;

// FreqUI's profit-per-period bars: one bar per day, week or month of net P&L in the
// Taiwan colours (a partial bucket light with a dashed frame), grey dots of the complete
// trades on a second axis. A bucket with an unknown day draws no bar: a grey band spans
// its whole category (a markArea on the bar series, F9 of the design), as do runs of
// buckets still in progress or before the ledger. No bar labels: the values are in the
// tooltip, the chart's label and the period table.
export function pnlTrendOption(buckets: PnlBucket[], period: Period, palette: ChartPalette): ChartOption {
  return {
    animation: false,
    textStyle: { fontFamily: palette.font, color: palette.muted },
    legend: legendFrame(palette, [{ name: trendSeriesName, icon: "rect" }, { name: countSeriesName, icon: "rect" }]),
    grid: { left: countAxisWidth, right: plotRight, top: 54, bottom: 14 },
    tooltip: tooltipFrame(palette, (params: unknown) => {
      const first = Array.isArray(params) ? params[0] : params;
      const bucket = buckets[(first as { dataIndex?: number } | undefined)?.dataIndex ?? -1];
      return bucket ? bucketTooltip(bucket, markersOf(params)) : "";
    }),
    // A tick at every category: ECharts places a band's edges on the category ticks, and on
    // a thinned axis (37 days in 470px) a category without its tick collapses a one-day band
    // to nothing or moves its edge onto the neighbour. Dense days draw the ticks at length 0.
    xAxis: topAxis(palette, { type: "category", data: buckets.map((bucket) => bucket.key), axisLine: { onZero: false, lineStyle: { color: palette.lineStrong } },
      axisTick: { show: true, interval: 0, length: buckets.length > denseTicks ? 0 : 5, lineStyle: { color: palette.lineStrong } },
      axisLabel: { formatter: (value: string) => bucketAxisLabel(period, value) } }, (value) => {
      const bucket = buckets.find((item) => item.key === String(value));
      return bucket ? bucketTitle(bucket) : String(value);
    }),
    yAxis: [
      rightValueAxis(palette, {}, (value) => formatSignedNumber(Math.round(value))),
      {
        type: "value", position: "left", minInterval: 1, min: 0,
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: palette.muted, formatter: (value: number) => formatAxisNumber(value) },
        axisPointer: { show: false },
      },
    ],
    media: compactMedia(),
    series: [
      {
        id: "net",
        name: trendSeriesName,
        type: "bar",
        barMaxWidth: 28,
        data: buckets.map((bucket) => {
          if (bucket.netPnlTwd === null) return null;
          const color = pnlColor(palette, bucket.netPnlTwd);
          return { value: bucket.netPnlTwd, itemStyle: bucket.status === "partial"
            ? { color, opacity: 0.45, borderType: "dashed" as const, borderColor: color, borderWidth: 1 }
            : { color } };
        }),
        itemStyle: { color: palette.muted },
        markArea: {
          silent: true,
          itemStyle: { color: palette.line, opacity: 0.6 },
          label: { position: "insideTop", color: palette.muted, fontSize: 10, fontFamily: palette.font },
          data: bandRuns(buckets).map((run) => [
            { xAxis: run.first, name: bandLabels[run.status], label: { show: labelledBand(run.length, buckets.length) } },
            { xAxis: run.last },
          ]),
        },
      },
      {
        id: "count",
        name: countSeriesName,
        type: "scatter",
        yAxisIndex: 1,
        symbol: "rect",
        symbolSize: 6,
        data: buckets.map((bucket) => bucket.verifiedTrades),
        itemStyle: { color: palette.muted, opacity: 0.6 },
      },
    ],
  } as ChartOption;
}

/** The chart's label: what the canvas shows, for assistive technology and tests. */
export function describePnlTrend(buckets: PnlBucket[], period: Period): string {
  const count = (status: BucketStatus) => buckets.filter((bucket) => bucket.status === status).length;
  const last = buckets[buckets.length - 1];
  const lastLabel = last ? bucketAxisLabel(period, last.key) + (period === "week" ? "–" + formatShortDate(last.periodTo) : "") : "";
  return "每" + periodWord[period] + "淨損益，共 " + buckets.length + " 個期間：已確認 " + count("complete") + "、部分 " + count("partial") + "、未知 " + count("unknown")
    + (last ? "；最近 " + lastLabel + " " + bucketStatusWord[last.status] + " " + formatMoney(last.netPnlTwd) : "");
}
