// The only module that registers ECharts features. Static, tree-shaken imports
// keep the bundle to what the charts use; there is no toolbox and no HTML
// tooltip (CSP style-src has no 'unsafe-inline').
import { init, use, type ComposeOption, type ECharts } from "echarts/core";
import { LineChart, ScatterChart, type LineSeriesOption, type ScatterSeriesOption } from "echarts/charts";
import { GridComponent, TooltipComponent, type GridComponentOption, type TooltipComponentOption } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";

use([LineChart, ScatterChart, GridComponent, TooltipComponent, CanvasRenderer]);

export type ChartOption = ComposeOption<LineSeriesOption | ScatterSeriesOption | GridComponentOption | TooltipComponentOption>;
export type { ECharts };
export { init };
