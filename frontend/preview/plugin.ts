import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Connect, Plugin } from "vite";
import { scenarios, scenarioData, type Scenario } from "./scenarios";
import { assertDashboardContractFixture, assertPaperSessionObservation } from "../src/contract";

// The exact policy the Go server sends; internal/dashboard asserts the file matches setSecurityHeaders.
const contentSecurityPolicy = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../contract/content-security-policy.txt"),
  "utf8",
).trim();

const scenarioLabels: Record<Scenario, string> = { incomplete: "尚未完成", cash: "空手", completed: "交易完成", loss: "虧損", holding: "持倉中", error: "讀取失敗" };

// Fixture JSON for /api/*. The scenario comes from the page's query string via
// the Referer, so the preview server must not send Referrer-Policy: no-referrer.
const fixtureApi: Connect.NextHandleFunction = (request, response, next) => {
  const url = new URL(request.url ?? "/", "http://127.0.0.1");
  if (!url.pathname.startsWith("/api/")) return next();
  response.setHeader("Cache-Control", "no-store");
  response.setHeader("Content-Type", "application/json; charset=utf-8");
  if (request.method !== "GET") { response.statusCode = 405; response.end('{"error":"read_only_preview"}'); return; }
  const selected = new URL(request.headers.referer ?? "/", "http://127.0.0.1").searchParams.get("scenario") ?? "incomplete";
  if (!scenarios.includes(selected as Scenario)) { response.statusCode = 400; response.end('{"error":"unknown_fixture"}'); return; }
  if (selected === "error") { response.statusCode = 503; response.end('{"error":"synthetic_unavailable"}'); return; }
  const data = scenarioData(selected as Scenario);
  if (url.pathname === "/api/paper/session") {
    const session = url.searchParams.get("session") === "night" ? "night" : "day";
    const date = url.searchParams.get("trading_date") ?? "2026-08-26";
    const observed = {
      evidence: { trading_date: date, session, observed_at: `${date}T14:00:00+08:00`, open_at: `${date}T08:45:00+08:00`, close_at: `${date}T13:45:00+08:00`, selection_action: "cash", cash_category: session === "night" ? "data_insufficient_cash" : "normal_cash", decision_reason: session === "night" ? "reference_warmup_cash" : "selector_cash", entry_fill_count: 0, exit_fill_count: 0, session_closed: true },
      outcome: "unknown", schedule_state: "unknown", services_completed: false, account_reconciled: false, full_cycle_completed: false, unknowns: ["fresh_host_snapshot"], transaction_authority: false, live_effect: "none",
    };
    assertPaperSessionObservation(observed);
    response.end(JSON.stringify(observed)); return;
  }
  const routes: Record<string, unknown> = {
    "/api/history/day": data.historical_day, "/api/history/performance": data.historical_performance,
    "/api/history/trades": data.historical_trades, "/api/history/strategies": data.historical_strategies,
    "/api/history/operations": data.historical_operations,
  };
  if (!(url.pathname in routes)) { response.statusCode = 404; response.end('{"error":"unknown_preview_route"}'); return; }
  response.end(JSON.stringify(routes[url.pathname]));
};

export function fixturePreview(): Plugin {
  for (const scenario of scenarios) assertDashboardContractFixture({ schema_version: 1, ...scenarioData(scenario) });
  return {
    name: "dashboard-fixture-preview",
    apply: "serve",
    // Development server: unminified source with the fixture banner and no CSP (HMR needs it).
    transformIndexHtml(html) {
      const links = scenarios.map(name => '<a href="/?scenario=' + name + '">' + scenarioLabels[name] + "</a>").join(" · ");
      return html.replaceAll("{{.Mode}}", "paper").replace('<body data-mode="paper">', '<body data-mode="paper" data-preview-date="2026-08-26">')
        .replace('<div id="root">', '<aside id="fixture-preview" style="padding:12px 24px;background:#ffe8ad;color:#292319;font:14px system-ui">本機預覽 · 合成資料 · 不連線交易環境　' + links + '</aside><div id="root">');
    },
    configureServer(server) {
      server.middlewares.use(fixtureApi);
    },
    // `vite preview --mode fixture` serves the PRODUCTION build with the exact CSP,
    // nosniff and frame headers Go sends, plus this fixture API. Referrer-Policy is
    // the one header it omits: the fixture reads its scenario from the Referer.
    configurePreviewServer(server) {
      const outDirectory = path.resolve(server.config.root, server.config.build.outDir);
      server.middlewares.use((request, response, next) => {
        response.setHeader("Content-Security-Policy", contentSecurityPolicy);
        response.setHeader("X-Content-Type-Options", "nosniff");
        response.setHeader("X-Frame-Options", "DENY");
        const url = new URL(request.url ?? "/", "http://127.0.0.1");
        if (request.method === "GET" && url.pathname === "/") {
          // Same substitution as the Go html/template (Mode is the upper-case mode).
          const page = readFileSync(path.join(outDirectory, "index.html"), "utf8").replaceAll("{{.Mode}}", "PAPER");
          response.setHeader("Content-Type", "text/html; charset=utf-8");
          response.setHeader("Cache-Control", "no-store");
          response.end(page);
          return;
        }
        fixtureApi(request, response, next);
      });
    },
  };
}
