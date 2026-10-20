import { useEffect, useRef } from "react";
import { init, type ChartOption, type ECharts } from "./echarts";

type ZoomWindow = { start: number; end: number };

// The zoom the viewer chose, read back from the chart; null when it shows everything.
function currentZoom(instance: ECharts): ZoomWindow | null {
  const zooms = (instance.getOption()?.dataZoom ?? []) as Array<{ start?: number; end?: number }>;
  const zoom = zooms[0];
  if (!zoom || zoom.start === undefined || zoom.end === undefined || (zoom.start <= 0 && zoom.end >= 100)) return null;
  return { start: zoom.start, end: zoom.end };
}

// The only component that touches ECharts. Colours come from the option (built
// from the palette for the active theme), so a theme change re-applies it. The
// minute refresh and a theme change keep the viewer's zoom; a new zoomKey (another
// trading date or range) starts from the full view again.
export function EChart({ name, label, option, size = "md", zoomKey = "" }: {
  name: string;
  label: string;
  option: ChartOption;
  size?: "md" | "lg";
  zoomKey?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<ECharts | null>(null);
  const shownKey = useRef<string | null>(null);

  useEffect(() => {
    const element = host.current;
    if (!element) return undefined;
    const instance = init(element, undefined, { renderer: "canvas" });
    chart.current = instance;
    shownKey.current = null;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(element);
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = chart.current;
    if (!instance) return;
    const zoom = shownKey.current === zoomKey ? currentZoom(instance) : null;
    // ECharts consumes `media` from the object it is given, so it gets a shallow copy.
    const next = { ...option } as ChartOption;
    if (zoom && Array.isArray(option.dataZoom)) next.dataZoom = option.dataZoom.map((item) => ({ ...item, ...zoom }));
    instance.setOption(next, true);
    shownKey.current = zoomKey;
  }, [option, zoomKey]);

  return <div ref={host} className={"echart echart-" + size} role="img" aria-label={label} data-chart={name} />;
}
