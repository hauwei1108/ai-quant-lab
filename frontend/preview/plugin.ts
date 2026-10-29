import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { Connect, Plugin } from "vite";
import { scenarios, scenarioWorld, stoppedScenarios, type Scenario } from "./scenarios";
import { calendarDates, firstPaperDate, previewToday } from "./market";
import { replayApi } from "./replay";
import { InvalidHistoryRequest, type HistoryQuery, type World } from "./world";
import {
  assertHistoricalDayResponse, assertHistoricalPerformanceResponse, assertHistoricalStrategiesResponse,
  assertHistoricalTradesResponse, assertLogsResponse, assertPaperSessionObservation, assertPortfolioEquityResponse, assertPortfolioPositionsResponse,
  assertStatusResponse,
} from "../src/contract";

// The exact policy the Go server sends; internal/dashboard asserts the file matches setSecurityHeaders.
const contentSecurityPolicy = readFileSync(
  path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../contract/content-security-policy.txt"),
  "utf8",
).trim();

const scenarioLabels: Record<Scenario, string> = { incomplete: "尚未完成", cash: "空手", completed: "交易完成", loss: "虧損", holding: "持倉中", error: "讀取失敗",
  "unknown-day": "未知交易日", degraded: "資料降級", stopped: "服務停止", "stopped-cache": "服務停止（快取）" };

// The Phase 2a routes take Go's query rules (internal/dashboard/handler.go handleReadOnlyAPI,
// parseEquityRequest, parseLogsRequest), so the preview never accepts a request production
// rejects: only the route's own keys, each once (else unsupported_query_parameter or
// invalid_request), and the same value limits (else invalid_request).
const readOnlyKeys: Record<string, string[]> = {
  "/api/portfolio/positions": [], "/api/portfolio/equity": ["range", "from", "to", "max_points"], "/api/status": [], "/api/logs": ["limit", "before_sequence", "trading_date"],
};
const equityRanges = new Set(["", "today", "7d", "1w", "1m", "1month", "3m", "3month", "ytd", "all", "custom"]);
function isDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value + "T00:00:00Z");
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().startsWith(value);
}
/** strconv.Atoi's accepted text within [min, max], or null. */
function integerIn(value: string, min: number, max: number): number | null {
  if (!/^[+-]?\d+$/.test(value)) return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) && parsed >= min && parsed <= max ? parsed : null;
}

type QueryCheck = { error: "unsupported_query_parameter" | "invalid_request" } | { error: null };
export function checkReadOnlyQuery(pathname: string, params: URLSearchParams): QueryCheck {
  const allowed = readOnlyKeys[pathname];
  if (!allowed) return { error: null };
  for (const key of new Set(params.keys())) {
    if (!allowed.includes(key)) return { error: "unsupported_query_parameter" };
    if (params.getAll(key).length !== 1) return { error: "invalid_request" };
  }
  const value = (key: string) => params.get(key) ?? "";
  if (pathname === "/api/portfolio/equity") {
    const range = value("range").trim().toLowerCase();
    if (!equityRanges.has(range)) return { error: "invalid_request" };
    if (range === "custom" ? !isDate(value("from")) || !isDate(value("to")) || value("from") > value("to") : value("from") !== "" || value("to") !== "") return { error: "invalid_request" };
    if (value("max_points") !== "" && integerIn(value("max_points"), 50, 2000) === null) return { error: "invalid_request" };
  }
  if (pathname === "/api/logs") {
    if (value("limit") !== "" && integerIn(value("limit"), 1, 500) === null) return { error: "invalid_request" };
    if (value("before_sequence") !== "" && integerIn(value("before_sequence"), 1, Number.MAX_SAFE_INTEGER) === null) return { error: "invalid_request" };
    if (value("trading_date") !== "" && !isDate(value("trading_date"))) return { error: "invalid_request" };
  }
  return { error: null };
}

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
  // The stopped service: LazyReader answers every data route like this (lazy_reader.go).
  if (stoppedScenarios.has(selected as Scenario) && url.pathname !== "/api/status") { response.statusCode = 503; response.end('{"error":"dashboard_unavailable"}'); return; }
  const checked = checkReadOnlyQuery(url.pathname, url.searchParams);
  if (checked.error) { response.statusCode = 400; response.end(JSON.stringify({ error: checked.error })); return; }
  const world = scenarioWorld(selected as Scenario);
  const parameter = (name: string) => url.searchParams.get(name) ?? undefined;
  const query: HistoryQuery = { range: parameter("range") ?? "", from: parameter("from"), to: parameter("to"), strategyID: parameter("strategy_id"),
    limit: Number(parameter("limit") ?? 0), offset: Number(parameter("offset") ?? 0) };
  const date = parameter("trading_date") ?? previewToday;
  const equityQuery: HistoryQuery = { ...query, range: query.range.trim().toLowerCase() || "all" };
  const routes: Record<string, () => unknown> = {
    "/api/history/day": () => world.day(date), "/api/history/performance": () => world.performance(query),
    "/api/history/trades": () => world.trades(query), "/api/history/strategies": () => world.strategies(query),
    "/api/paper/session": () => world.session(date, parameter("session") === "night" ? "night" : "day"),
    "/api/portfolio/positions": () => world.positions(),
    "/api/portfolio/equity": () => world.equity(equityQuery, Number(parameter("max_points") ?? 500)),
    "/api/status": () => world.status(),
    "/api/logs": () => world.logs(Number(parameter("limit") ?? 100), parameter("before_sequence") === undefined ? undefined : Number(parameter("before_sequence")), parameter("trading_date")),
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
// A stopped scenario serves its status only.
function assertWorld(world: World, scenario: Scenario): void {
  const status = world.status();
  assertStatusResponse(status);
  if (status.clock.current_trading_date !== previewToday) throw new Error("the preview status clock must be the preview trading day");
  if (stoppedScenarios.has(scenario)) return;
  for (const date of calendarDates("2026-07-01", "2026-08-31")) {
    assertHistoricalDayResponse(world.day(date));
    for (const session of ["day", "night"] as const) assertPaperSessionObservation(world.session(date, session));
  }
  for (const range of ["today", "7d", "1m", "3m", "ytd", "all"]) {
    const query = { range, limit: 500 };
    assertHistoricalPerformanceResponse(world.performance(query));
    assertHistoricalTradesResponse(world.trades(query));
    assertHistoricalStrategiesResponse(world.strategies(query));
  }
  assertHistoricalPerformanceResponse(world.performance({ range: "custom", from: firstPaperDate, to: previewToday }));
  assertPortfolioPositionsResponse(world.positions());
  for (const range of ["today", "7d", "1m", "3m", "ytd", "all"]) assertPortfolioEquityResponse(world.equity({ range }, 500));
  assertPortfolioEquityResponse(world.equity({ range: "all" }, 50));
  for (const date of ["2026-08-21", previewToday]) assertPortfolioEquityResponse(world.equity({ range: "custom", from: date, to: date }, 500));
  assertLogsResponse(world.logs(100));
  assertLogsResponse(world.logs(10, 5));
  assertLogsResponse(world.logs(10, undefined, previewToday));
  const newest = world.logs(200);
  assertLogsResponse(newest);
  if (newest.next_before_sequence !== null) assertLogsResponse(world.logs(200, newest.next_before_sequence));
  assertLogsResponse(world.logs(200, undefined, previewToday));
}

export function fixturePreview(): Plugin {
  for (const scenario of scenarios) assertWorld(scenarioWorld(scenario), scenario);
  // node scripts/dashboard.mjs screenshot --replay <dir> serves saved host answers instead.
  const replay = process.env.AIQL_DASHBOARD_REPLAY_DIR;
  return {
    name: "dashboard-fixture-preview",
    apply: "serve",
    // Development server: unminified source with the fixture banner and no CSP (HMR needs it).
    transformIndexHtml(html) {
      const links = scenarios.map(name => '<a href="/?scenario=' + name + '">' + scenarioLabels[name] + "</a>").join(" · ");
      const banner = replay ? "本機預覽 · 重播 Paper 主機讀取的資料 · 不連線交易環境" : "本機預覽 · 合成資料 · 不連線交易環境　" + links;
      return html.replaceAll("{{.Mode}}", "paper")
        .replace('<div id="root">', '<aside id="fixture-preview" style="padding:12px 24px;background:#ffe8ad;color:#292319;font:14px system-ui">' + banner + '</aside><div id="root">');
    },
    configureServer(server) {
      server.middlewares.use(replay ? replayApi(replay) : fixtureApi);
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
