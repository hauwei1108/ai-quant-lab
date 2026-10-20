import type { ChartOption } from "./echarts";

/** The visible window of a zoomable chart, in percent of the full range. */
export interface ZoomWindow { start: number; end: number }

/** The window the viewer chose, from a chart's current dataZoom option; null when it shows everything. */
export function currentZoom(dataZoom: unknown): ZoomWindow | null {
  const zoom = (Array.isArray(dataZoom) ? dataZoom[0] : undefined) as { start?: number; end?: number } | undefined;
  if (!zoom || zoom.start === undefined || zoom.end === undefined || (zoom.start <= 0 && zoom.end >= 100)) return null;
  return { start: zoom.start, end: zoom.end };
}

/**
 * The option to draw next. The minute refresh and a theme change keep the viewer's
 * window (`zoom`, read back from the chart while it showed the same `zoomKey`); a new
 * key (another trading date) starts from the full view. A copy is returned because
 * ECharts consumes `media` from the object it is given.
 */
export function keepZoom(option: ChartOption, zoom: ZoomWindow | null): ChartOption {
  const next = { ...option } as ChartOption;
  if (zoom && Array.isArray(option.dataZoom)) next.dataZoom = option.dataZoom.map((item) => ({ ...item, ...zoom }));
  return next;
}

/** The window as text for the chart element's data-zoom attribute (tests read it instead of pixels). */
export const zoomText = (zoom: ZoomWindow | null) => (zoom ? `${zoom.start.toFixed(2)}-${zoom.end.toFixed(2)}` : "full");
