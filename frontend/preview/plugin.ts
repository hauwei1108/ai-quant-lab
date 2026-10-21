import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Connect, Plugin } from "vite";
import { scenarios, scenarioWorld, type Scenario } from "./scenarios";
import { calendarDates, firstPaperDate, previewToday } from "./market";
import { InvalidHistoryRequest, type HistoryQuery, type World } from "./world";
import {
  assertHistoricalDayResponse, assertHistoricalOperationsResponse, assertHistoricalPerformanceResponse, assertHistoricalStrategiesResponse,
  assertHistoricalTradesResponse, assertLogsResponse, assertPaperSessionObservation, assertPortfolioEquityResponse, assertPortfolioPositionsResponse,
  assertStatusResponse,
} from "../src/contract";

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
  // The error scenario fails the pages' reads; the shell's clock (/api/status) still
  // answers, so each page shows its own failure.
  if (selected === "error" && url.pathname !== "/api/status") { response.statusCode = 503; response.end('{"error":"synthetic_unavailable"}'); return; }
  const world = scenarioWorld(selected as Scenario);
  const parameter = (name: string) => url.searchParams.get(name) ?? undefined;
  const query: HistoryQuery = { range: parameter("range") ?? "", from: parameter("from"), to: parameter("to"), strategyID: parameter("strategy_id"),
    limit: Number(parameter("limit") ?? 0), offset: Number(parameter("offset") ?? 0) };
  const date = parameter("trading_date") ?? previewToday;
  const routes: Record<string, () => unknown> = {
    "/api/history/day": () => world.day(date), "/api/history/performance": () => world.performance(query),
    "/api/history/trades": () => world.trades(query), "/api/history/strategies": () => world.strategies(query),
    "/api/history/operations": () => world.operations(query),
    "/api/paper/session": () => world.session(date, parameter("session") === "night" ? "night" : "day"),
    "/api/portfolio/positions": () => world.positions(),
    "/api/portfolio/equity": () => world.equity(query, Number(parameter("max_points") ?? 500)),
    "/api/status": () => world.status(),
    "/api/logs": () => world.logs(Number(parameter("limit") ?? 100), parameter("before_sequence") === undefined ? undefined : Number(parameter("before_sequence"))),
  };
  if (!(url.pathname in routes)) { response.statusCode = 404; response.end('{"error":"unknown_preview_route"}'); return; }
  try {
    response.end(JSON.stringify(routes[url.pathname]()));
  } catch (error) {
    if (!(error instanceof InvalidHistoryRequest)) throw error;
    response.statusCode = 400; response.end('{"error":"invalid_request"}');
  }
};

// Every response the preview can serve passes the same contract checks the page runs.
function assertWorld(world: World): void {
  for (const date of calendarDates("2026-07-01", "2026-08-31")) {
    assertHistoricalDayResponse(world.day(date));
    for (const session of ["day", "night"] as const) assertPaperSessionObservation(world.session(date, session));
  }
  for (const range of ["today", "7d", "1m", "3m", "ytd", "all"]) {
    const query = { range, limit: 500 };
    assertHistoricalPerformanceResponse(world.performance(query));
    assertHistoricalTradesResponse(world.trades(query));
    assertHistoricalStrategiesResponse(world.strategies(query));
    assertHistoricalOperationsResponse(world.operations(query));
  }
  assertHistoricalPerformanceResponse(world.performance({ range: "custom", from: firstPaperDate, to: previewToday }));
  assertPortfolioPositionsResponse(world.positions());
  for (const range of ["today", "7d", "all"]) assertPortfolioEquityResponse(world.equity({ range }, 500));
  assertPortfolioEquityResponse(world.equity({ range: "all" }, 50));
  const status = world.status();
  assertStatusResponse(status);
  if (status.clock.current_trading_date !== previewToday) throw new Error("the preview status clock must be the preview trading day");
  assertLogsResponse(world.logs(100));
  assertLogsResponse(world.logs(10, 5));
}

export function fixturePreview(): Plugin {
  for (const scenario of scenarios) assertWorld(scenarioWorld(scenario));
  return {
    name: "dashboard-fixture-preview",
    apply: "serve",
    // Development server: unminified source with the fixture banner and no CSP (HMR needs it).
    transformIndexHtml(html) {
      const links = scenarios.map(name => '<a href="/?scenario=' + name + '">' + scenarioLabels[name] + "</a>").join(" · ");
      return html.replaceAll("{{.Mode}}", "paper")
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
