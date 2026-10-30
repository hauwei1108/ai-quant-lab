import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type { Connect } from "vite";
import {
  assertHistoricalDayResponse, assertHistoricalPerformanceResponse, assertHistoricalStrategiesResponse,
  assertHistoricalTradesResponse, assertLogsResponse, assertPaperSessionObservation, assertPortfolioEquityResponse, assertPortfolioPositionsResponse,
  assertStatusResponse,
} from "../src/contract";

// Replay: the agent's own copy of the Paper host's read API answers, read with
// `aiql-agent-paper dashboard-read` (workspace/decisions/2026-10-29-agent-dashboard-read.md),
// served to the page instead of the fixture so it can be checked and screenshotted on
// real data. One file per route, named after it ("/history/trades" → history_trades.json),
// whatever the query: the agent reads the query the page will ask for. A file is either
// the body or the command's whole result ({"path", "status", "body"}). Every body passes
// the page's contract check before it is served; a route without a file answers 404, so
// the page shows that read as failed, never as empty.
const contracts: Record<string, (value: unknown) => void> = {
  "/api/status": assertStatusResponse,
  "/api/logs": assertLogsResponse,
  "/api/portfolio/positions": assertPortfolioPositionsResponse,
  "/api/portfolio/equity": assertPortfolioEquityResponse,
  "/api/history/performance": assertHistoricalPerformanceResponse,
  "/api/history/trades": assertHistoricalTradesResponse,
  "/api/history/strategies": assertHistoricalStrategiesResponse,
  "/api/history/day": assertHistoricalDayResponse,
  "/api/paper/session": assertPaperSessionObservation,
};

export const replayFile = (pathname: string) => pathname.replace(/^\/api\//, "").replaceAll("/", "_") + ".json";

export function replayApi(directory: string): Connect.NextHandleFunction {
  return (request, response, next) => {
    const url = new URL(request.url ?? "/", "http://127.0.0.1");
    if (!url.pathname.startsWith("/api/")) return next();
    response.setHeader("Cache-Control", "no-store");
    response.setHeader("Content-Type", "application/json; charset=utf-8");
    const contract = contracts[url.pathname];
    // The day and night sessions share one route; a file per session wins when it is saved.
    const session = url.pathname === "/api/paper/session" ? path.join(directory, `paper_session_${url.searchParams.get("session") === "night" ? "night" : "day"}.json`) : null;
    const file = session && existsSync(session) ? session : path.join(directory, replayFile(url.pathname));
    if (request.method !== "GET" || !contract || !existsSync(file)) { response.statusCode = 404; response.end('{"error":"not_replayed"}'); return; }
    const saved = JSON.parse(readFileSync(file, "utf8")) as Record<string, unknown>;
    const body = "body" in saved && "path" in saved ? saved.body : saved;
    contract(body);
    response.end(JSON.stringify(body));
  };
}
