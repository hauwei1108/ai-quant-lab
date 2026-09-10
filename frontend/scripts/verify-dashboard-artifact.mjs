import { existsSync, readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const outputDirectory = process.env.AIQL_DASHBOARD_WEB_OUT_DIR
  ? resolve(process.env.AIQL_DASHBOARD_WEB_OUT_DIR)
  : resolve(import.meta.dirname, "../../internal/dashboard/web");
const required = ["index.html", "dashboard.js", "dashboard.css"];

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

for (const name of required) {
  const body = readFileSync(resolve(outputDirectory, name), "utf8");
  for (const marker of ["fixture-preview", "fixture-cycle", "data-preview-date", "本機預覽 · 合成資料"]) {
    if (body.includes(marker)) throw new Error("Development fixture leaked into production artifact: " + marker);
  }
}
console.log("dashboard web artifact verified: " + outputDirectory);
