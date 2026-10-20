import { formatAxisNumber, formatDate, formatWeekday } from "../../format";
import type { ChartOption } from "../echarts";
import type { ChartPalette } from "../palette";

// FreqUI's chart frame, shared by every chart: the category or time axis on top,
// the value axis on the right with whole-number ticks and solid horizontal grid
// lines, a crosshair whose labels carry the values, mouse-wheel zoom plus a slider
// underneath, a plain legend at the top right and a grouped tooltip. Everything is
// drawn on the canvas (richText tooltip), so the CSP needs no inline style.

// The page's sans-serif stack (no web fonts under the CSP); numbers use tabular figures there.
export const chartFont = 'system-ui, -apple-system, "Segoe UI", "Noto Sans TC", "PingFang TC", "Microsoft JhengHei", Roboto, Arial, sans-serif';

type Component<K extends keyof ChartOption> = Exclude<ChartOption[K], unknown[] | undefined>;
type Axis = Component<"xAxis">;
type ValueAxis = Component<"yAxis">;
type Tooltip = Component<"tooltip">;
type Zoom = Component<"dataZoom">;
type Legend = Component<"legend">;

// Margins shared by every grid of a chart so stacked grids line up under one crosshair;
// the right margin holds the value-axis labels.
export const plotLeft = 10;
export const plotRight = 68;

export function pointerLabel(palette: ChartPalette) {
  return { backgroundColor: palette.lineStrong, color: palette.ink, fontFamily: chartFont, fontSize: 11, padding: [2, 4] as [number, number] };
}

/** The axis along the top of the plot (time or trading dates). */
export function topAxis(palette: ChartPalette, axis: Axis, pointerText: (value: number | string) => string): Axis {
  return {
    position: "top",
    axisLine: { lineStyle: { color: palette.lineStrong } },
    axisTick: { show: true, lineStyle: { color: palette.lineStrong } },
    splitLine: { show: false },
    axisPointer: { label: { ...pointerLabel(palette), formatter: (params: { value: number | string }) => pointerText(params.value) } },
    ...axis,
    axisLabel: { color: palette.muted, hideOverlap: true, ...(axis as { axisLabel?: object }).axisLabel },
  } as Axis;
}

/** A value axis on the right: whole-number ticks and solid horizontal grid lines. */
export function rightValueAxis(palette: ChartPalette, axis: ValueAxis, pointerText: (value: number) => string = (value) => formatAxisNumber(Math.round(value))): ValueAxis {
  return {
    type: "value",
    position: "right",
    // A small range must not produce 0.5 steps or fractional bounds.
    minInterval: 1,
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: palette.muted, hideOverlap: true, formatter: (value: number) => formatAxisNumber(value) },
    splitLine: { lineStyle: { color: palette.line, type: "solid", width: 1 } },
    axisPointer: { label: { ...pointerLabel(palette), formatter: (params: { value: number | string }) => pointerText(Number(params.value)) } },
    ...axis,
  } as ValueAxis;
}

export function tooltipFrame(palette: ChartPalette, formatter: (params: unknown) => string): Tooltip {
  const crosshair = { color: palette.muted, width: 1, type: "dashed" as const };
  return {
    trigger: "axis",
    renderMode: "richText",
    confine: true,
    backgroundColor: palette.surface,
    borderColor: palette.lineStrong,
    borderWidth: 1,
    padding: [7, 10],
    textStyle: { color: palette.ink, fontFamily: chartFont, fontSize: 12 },
    axisPointer: { type: "cross", snap: true, lineStyle: crosshair, crossStyle: crosshair, label: pointerLabel(palette) },
    formatter: formatter as Tooltip["formatter"],
  };
}

/** Mouse-wheel zoom and drag inside the plot, plus FreqUI's slider underneath. */
// The slider labels get the axis value and, on a category axis, the category text.
export function zoomControls(palette: ChartPalette, xAxisIndex: number | number[], labelFormatter: (value: number, text: string) => string): Zoom[] {
  return [
    { type: "inside", xAxisIndex, filterMode: "filter", zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false },
    {
      type: "slider", xAxisIndex, filterMode: "filter", left: plotLeft, right: plotRight, bottom: 8, height: 20,
      borderColor: palette.line, backgroundColor: "transparent", fillerColor: palette.zoomFill,
      dataBackground: { lineStyle: { color: palette.lineStrong, width: 1 }, areaStyle: { color: palette.line, opacity: 0.6 } },
      selectedDataBackground: { lineStyle: { color: palette.accent, width: 1 }, areaStyle: { color: palette.accent, opacity: 0.15 } },
      handleStyle: { color: palette.surface, borderColor: palette.muted },
      moveHandleStyle: { color: palette.lineStrong, opacity: 1 },
      emphasis: { handleStyle: { borderColor: palette.accent }, moveHandleStyle: { color: palette.accent } },
      textStyle: { color: palette.muted, fontFamily: chartFont, fontSize: 11 },
      labelFormatter: (value: number, text: string) => labelFormatter(value, text),
    },
  ] as Zoom[];
}

// Narrow charts (phones): the legend tightens and wraps, and touch drags scroll the
// page instead of panning the chart; the slider still zooms. `extra` moves the plot
// down to make room for a wrapped legend.
export function narrowMedia(extra: Record<string, unknown> = {}) {
  return [{ query: { maxWidth: 560 }, option: { legend: { itemGap: 8, textStyle: { fontSize: 11 } }, dataZoom: [{ disabled: true }, {}], ...extra } }];
}

// The performance page's small charts (FreqUI's dashboard panels) have no zoom, so the
// wheel keeps scrolling the page; on narrow screens only the legend tightens.
export function compactMedia() {
  return [{ query: { maxWidth: 560 }, option: { legend: { itemGap: 8, textStyle: { fontSize: 11 } } } }];
}

/** A trading date with its weekday, for tooltips and pointer labels. */
export const longDay = (date: string) => formatDate(date) + " " + formatWeekday(date);

export type LegendEntry =string | { name: string; icon?: string; itemStyle?: Record<string, unknown>; lineStyle?: Record<string, unknown> };

export function legendFrame(palette: ChartPalette, data: LegendEntry[]): Legend {
  return {
    type: "plain", top: 6, right: 12, itemWidth: 16, itemHeight: 9, itemGap: 14,
    textStyle: { color: palette.muted, fontFamily: chartFont, fontSize: 12 },
    inactiveColor: palette.lineStrong, data,
  } as Legend;
}

// Tooltip rows, FreqUI's grouped tooltip drawn on the canvas: a time header, then a
// coloured dot, the name and the value per row. A formatter can only use the dots
// ECharts pre-builds for each series in the params (no other rich-text style reaches
// a richText tooltip), so values are plain text and always carry their sign.

/** Each series' coloured dot in this tooltip, by series id. */
export function markersOf(params: unknown): Record<string, string> {
  const markers: Record<string, string> = {};
  for (const item of (Array.isArray(params) ? params : [params]) as Array<{ seriesId?: string; marker?: unknown } | undefined>) {
    if (item?.seriesId && typeof item.marker === "string" && !(item.seriesId in markers)) markers[item.seriesId] = item.marker;
  }
  return markers;
}

// Names are padded with ideographic spaces so the values start in one column.
const nameColumn = 8;
const widthOf = (text: string) => [...text].reduce((width, character) => width + (character.charCodeAt(0) < 0x2e80 ? 0.5 : 1), 0);
// A missing dot keeps the dot's width (10px plus two spaces).
const noMarker = "\u2003 ";
// Rich-text markup uses { } and |; data never needs them.
const plain = (text: string) => text.replace(/[{}|]/g, "");

export function tooltipRow(marker: string | undefined, name: string, value: string, note?: string): string {
  const pad = Math.max(nameColumn - widthOf(name), 1);
  return (marker || noMarker) + plain(name) + "\u3000".repeat(Math.floor(pad)) + (pad % 1 ? "\u2002" : "") + plain(value) + (note ? "  " + plain(note) : "");
}

/** The axis value under the crosshair, from an axis-trigger tooltip's params. */
export function axisValueOf(params: unknown): number | string | undefined {
  const first = (Array.isArray(params) ? params[0] : params) as { axisValue?: number | string } | undefined;
  return first?.axisValue;
}
