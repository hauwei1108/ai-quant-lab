import { useEffect, useRef } from "react";
import { init, type ChartOption, type ECharts } from "./echarts";
import { currentZoom, keepZoom, zoomText } from "./zoom";

// The only component that touches ECharts. Colours come from the option (built
// from the palette for the active theme), so a theme change re-applies it. A chart
// with zoom passes a zoomKey (its trading date): the minute refresh and a theme
// change keep the viewer's window, another key starts from the full view. The
// element's data-zoom attribute says which window is shown.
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
    // A dataset attribute, not a style: the CSP has no 'unsafe-inline'.
    instance.on("datazoom", () => { element.dataset.zoom = zoomText(currentZoom(instance.getOption()?.dataZoom)); });
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = chart.current;
    const element = host.current;
    if (!instance || !element) return;
    const zoom = shownKey.current === zoomKey ? currentZoom(instance.getOption()?.dataZoom) : null;
    instance.setOption(keepZoom(option, zoom), true);
    shownKey.current = zoomKey;
    element.dataset.zoom = zoomText(currentZoom(instance.getOption()?.dataZoom));
  }, [option, zoomKey]);

  return <div ref={host} className={"echart echart-" + size} role="img" aria-label={label} data-chart={name} />;
}
