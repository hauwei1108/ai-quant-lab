import { useEffect, useRef } from "react";
import { init, type ChartOption, type ECharts } from "./echarts";

// The only component that touches ECharts. Colours come from the option (built
// from the palette for the active theme), so a theme change re-applies it.
export function EChart({ name, label, option, size = "md" }: {
  name: string;
  label: string;
  option: ChartOption;
  size?: "md" | "lg";
}) {
  const host = useRef<HTMLDivElement>(null);
  const chart = useRef<ECharts | null>(null);

  useEffect(() => {
    const element = host.current;
    if (!element) return undefined;
    const instance = init(element, undefined, { renderer: "canvas" });
    chart.current = instance;
    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(element);
    return () => {
      observer.disconnect();
      instance.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    chart.current?.setOption(option, true);
  }, [option]);

  return <div ref={host} className={"echart echart-" + size} role="img" aria-label={label} data-chart={name} />;
}
