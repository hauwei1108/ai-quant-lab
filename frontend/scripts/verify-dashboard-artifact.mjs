import { existsSync, readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const outputDirectory = process.env.AIQL_DASHBOARD_WEB_OUT_DIR
  ? resolve(process.env.AIQL_DASHBOARD_WEB_OUT_DIR)
  : resolve(import.meta.dirname, "../../internal/dashboard/web");
const required = ["index.html", "dashboard.js", "dashboard.css"];
// Budget for the ECharts bundle; raise it only with a reviewed reason.
const maximumScriptBytes = 1_100_000;

for (const name of required) {
  if (!existsSync(resolve(outputDirectory, name))) {
    throw new Error("missing Dashboard web artifact: " + name);
  }
}

const names = readdirSync(outputDirectory).sort();
if (
  names.length !== required.length ||
  names.some((name, index) => name !== required.sort()[index])
) {
  throw new Error(
    "Dashboard web artifact must contain only index.html, dashboard.js, dashboard.css",
  );
}

const page = readFileSync(resolve(outputDirectory, "index.html"), "utf8");
for (const text of [
  'id="root"',
  "{{.Mode}}",
  'src="/dashboard.js"',
  'href="/dashboard.css"',
]) {
  if (!page.includes(text))
    throw new Error("Dashboard index artifact is missing " + text);
}

const script = readFileSync(resolve(outputDirectory, "dashboard.js"));
if (script.length > maximumScriptBytes) {
  throw new Error("dashboard.js is " + script.length + " bytes, over the " + maximumScriptBytes + " byte budget");
}

// Minification drops ordinary comments, so the notices are a /*! banner built from the
// installed packages (vite.config.ts). Every line of both files must survive.
const frontendRoot = resolve(import.meta.dirname, "..");
const installed = (file) => readFileSync(resolve(frontendRoot, "node_modules", file), "utf8");
const pinnedEcharts = JSON.parse(readFileSync(resolve(frontendRoot, "package.json"), "utf8")).dependencies.echarts;
const installedEcharts = JSON.parse(installed("echarts/package.json")).version;
if (installedEcharts !== pinnedEcharts) throw new Error("installed echarts " + installedEcharts + " differs from the pinned " + pinnedEcharts);
const scriptText = script.toString("utf8");
const notices = [
  "Apache ECharts " + installedEcharts,
  "Apache-2.0 License",
  "https://www.apache.org/licenses/LICENSE-2.0",
  "BSD-3-Clause License",
  ...["echarts/NOTICE", "zrender/LICENSE"].flatMap((file) => installed(file).split(/\r?\n/).map((line) => line.trim()).filter(Boolean)),
];
for (const notice of notices) {
  if (!scriptText.includes(notice)) throw new Error("dashboard.js lost the third-party license notice: " + notice);
}
// Tree-shaking guard besides the size budget: the ECharts series and components in the
// bundle must be exactly the ones src/charts/echarts.ts registers. Each registered model
// and view keeps its type string (`X.type="dataZoom.slider"`) through minification.
const registeredEcharts = [
  "series.bar", "series.line", "series.scatter", "grid", "xAxis", "yAxis", "tooltip", "axisPointer",
  "legend.plain", "dataZoom", "dataZoom.inside", "dataZoom.slider", "marker", "markArea",
];
const optionalEcharts = /^(series\..+|legend.*|dataZoom.*|mark.+|marker|toolbox.*|visualMap.*|brush|timeline.*|title|dataset|graphic|calendar|polar|radiusAxis|angleAxis|radar|geo|parallel.*|singleAxis|aria|matrix|thumbnail)$/;
const bundledEcharts = new Set([...scriptText.matchAll(/(?:\.|static )type="([A-Za-z.]+)"/g)].map((match) => match[1]).filter((type) => optionalEcharts.test(type) || registeredEcharts.includes(type)));
for (const type of registeredEcharts) {
  if (!bundledEcharts.has(type)) throw new Error("dashboard.js is missing a registered ECharts feature: " + type);
}
for (const type of bundledEcharts) {
  if (!registeredEcharts.includes(type)) throw new Error("dashboard.js bundles an ECharts feature that is not registered for use: " + type);
}

for (const name of required) {
  const body = readFileSync(resolve(outputDirectory, name), "utf8");
  for (const marker of ["fixture-preview", "fixture-cycle", "fixture-strategy", "data-preview-date", "本機預覽 · 合成資料", "合成情境"]) {
    if (body.includes(marker)) throw new Error("Development fixture leaked into production artifact: " + marker);
  }
}
console.log("dashboard web artifact verified: " + outputDirectory + " (dashboard.js " + script.length + " bytes)");
