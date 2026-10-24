import type { Page } from "@playwright/test";
import { assertHistoricalPerformanceResponse, assertHistoricalTradesResponse, assertLogsResponse, assertPortfolioEquityResponse, assertPortfolioPositionsResponse, assertStatusResponse } from "../src/contract";
import { scenarioWorld } from "../preview/scenarios";
import { expect, test } from "./support";

// The Phase 2a routes in the preview, and the shell's trading day: it is the server's
// cycle trading day from /api/status, never the browser's civil date.

test("each Phase 2a preview route passes its contract check", async ({ request }) => {
  for (const scenario of ["holding", "completed", "cash"]) {
    const headers = { referer: `http://127.0.0.1:4174/?scenario=${scenario}` };
    const read = async (path: string) => {
      const response = await request.get(path, { headers });
      expect(response.status(), path).toBe(200);
      return response.json();
    };
    assertPortfolioPositionsResponse(await read("/api/portfolio/positions"));
    for (const query of ["", "?range=7d", "?range=all&max_points=50"]) assertPortfolioEquityResponse(await read("/api/portfolio/equity" + query));
    const status = await read("/api/status");
    assertStatusResponse(status);
    expect(status.clock.current_trading_date).toBe("2026-08-26");
    assertLogsResponse(await read("/api/logs?limit=20"));
  }
  const positions = await (await request.get("/api/portfolio/positions", { headers: { referer: "http://127.0.0.1:4174/?scenario=holding" } })).json();
  expect(positions.status).toBe("holding");
  expect(positions.positions).toHaveLength(1);
});

test("the degraded and unknown-day previews pass their contract checks with their missing evidence", async ({ request }) => {
  const read = async (scenario: string, path: string) => {
    const response = await request.get(path, { headers: { referer: `http://127.0.0.1:4174/?scenario=${scenario}` } });
    expect(response.status(), scenario + " " + path).toBe(200);
    return response.json();
  };
  for (const scenario of ["unknown-day", "degraded"]) {
    assertPortfolioPositionsResponse(await read(scenario, "/api/portfolio/positions"));
    for (const query of ["", "?range=7d", "?range=custom&from=2026-08-21&to=2026-08-26"]) assertPortfolioEquityResponse(await read(scenario, "/api/portfolio/equity" + query));
    assertStatusResponse(await read(scenario, "/api/status"));
    assertLogsResponse(await read(scenario, "/api/logs?limit=200"));
    assertHistoricalPerformanceResponse(await read(scenario, "/api/history/performance?range=all"));
    assertHistoricalTradesResponse(await read(scenario, "/api/history/trades?range=all&limit=500"));
  }
  const performance = await read("unknown-day", "/api/history/performance?range=all");
  expect([performance.metrics.first_unknown_trading_date, performance.metrics.known_through_trading_date]).toEqual(["2026-08-12", "2026-08-11"]);
  expect(performance.daily.filter((day: { day_evidence: string }) => day.day_evidence === "pre_ledger").map((day: { trading_date: string }) => day.trading_date)).toEqual(["2026-07-06", "2026-07-07"]);
  const positions = await read("degraded", "/api/portfolio/positions");
  expect([positions.status, positions.pending_order.position_effect, positions.account.unrealized_status, positions.account.unrealized_reason, positions.account.unrealized_pnl_twd])
    .toEqual(["unknown", "Close", "unknown", "pending_order", null]);
  const equity = await read("degraded", "/api/portfolio/equity?range=all");
  expect([equity.summary.missed_gap_count, equity.summary.max_drawdown_status, equity.summary.end_status, equity.summary.current_drawdown_twd]).toEqual([2, "lower_bound", "stale", null]);
  expect(equity.points.filter((point: { kind: string }) => point.kind === "gap")).toHaveLength(2);
  const status = await read("degraded", "/api/status");
  expect(status.commands.items.map((item: { stage: string; last_process_result: string }) => [item.stage, item.last_process_result]))
    .toEqual([["paper-portfolio.open-daily", "exit_failed"], ["paper-portfolio.poll-risk", "exit_ok"]]);
  expect([status.alerts.recorded_total, status.alerts.latest.map((alert: { severity: string }) => alert.severity)]).toEqual([2, ["warning", "critical"]]);
  const logs = await read("degraded", "/api/logs?limit=200");
  expect([logs.scan_truncated, logs.mode_mismatch_rows]).toEqual([true, 3]);
  expect(logs.rows.filter((row: { row_status: string }) => row.row_status === "invalid")).toHaveLength(1);
  expect(new Set(logs.rows.map((row: { details_status: string }) => row.details_status))).toEqual(new Set(["allowlisted", "omitted_size", "invalid_json", "none"]));
});

// The preview's account and equity line share one base, the ledger's net realized, whatever
// the day classes and the window (portfolio_positions.go, portfolio_equity.go).
test("the preview account's verified equity is the end of its ledger equity line, which an unknown day does not stop", () => {
  for (const scenario of ["cash", "completed", "loss", "unknown-day", "holding"] as const) {
    const world = scenarioWorld(scenario);
    const account = world.positions().account;
    for (const range of ["all", "7d", "today"]) {
      const summary = world.equity({ range }, 500).summary;
      expect([summary.end_equity_twd, summary.end_status], scenario + " " + range).toEqual([account.verified_equity_twd, "current"]);
    }
    if (scenario !== "holding") expect(account.verified_equity_twd! - account.model_capital_twd, scenario).toBe(account.realized_pnl_twd);
  }
  expect(scenarioWorld("unknown-day").equity({ range: "all" }, 500).summary.end_at).toBe("2026-08-26T13:46:00+08:00");
  // A past window that ends while a lot is held has no value for its end.
  const held = scenarioWorld("holding").equity({ range: "custom", from: "2026-08-21", to: "2026-08-24" }, 500);
  expect([held.summary.end_status, held.summary.current_drawdown_twd, held.points.at(-1)!.kind]).toEqual(["stale", null, "gap"]);
});

test("the degraded preview withholds the pending close's mark on every route and names the snapshot its equity ends at", () => {
  const world = scenarioWorld("degraded");
  const day = world.day("2026-08-26");
  const { account } = world.positions();
  for (const position of [day.today.position, day.position.position, day.session.position]) {
    expect(position).toMatchObject({ unrealized_pnl_twd: null, verified: false, mark_reason: "pending_order", mark_captured_at: account.captured_at, mark_basis: "account_snapshot" });
  }
  expect([day.pnl.current_unrealized_pnl_twd, day.pnl.cumulative_pnl_twd, world.performance({ range: "all" }).metrics.current_unrealized_pnl_twd]).toEqual([null, null, null]);
  const { summary } = world.equity({ range: "all" }, 500);
  expect([summary.end_at, summary.end_equity_twd, summary.end_status]).toEqual([account.captured_at, account.verified_equity_twd, "stale"]);
});

test("a stopped service answers only its status, from the cache when it still holds the Operation Log", async ({ request }) => {
  for (const scenario of ["stopped", "stopped-cache"]) {
    const headers = { referer: `http://127.0.0.1:4174/?scenario=${scenario}` };
    for (const path of ["/api/history/day?trading_date=2026-08-26", "/api/history/performance?range=all", "/api/history/trades?range=all", "/api/portfolio/positions", "/api/portfolio/equity", "/api/logs"]) {
      const response = await request.get(path, { headers });
      expect([response.status(), await response.json()], scenario + " " + path).toEqual([503, { error: "dashboard_unavailable" }]);
    }
    const response = await request.get("/api/status", { headers });
    expect(response.status()).toBe(200);
    const status = await response.json();
    assertStatusResponse(status);
    const cached = scenario === "stopped-cache";
    expect([status.data_status, status.data_sources.runtime_db, status.data_sources.operation_log, status.ledger.status, status.ledger.reason, status.alerts.status])
      .toEqual(["partial", "unavailable", cached ? "available" : "unavailable", "unavailable", "runtime_db_unavailable", "unavailable"]);
    expect([status.commands.status, status.commands.items.length > 0, status.cache.state]).toEqual(cached ? ["available", true, "warm"] : ["unavailable", false, "empty"]);
    expect(status.clock.current_trading_date).toBe("2026-08-26");
  }
});

test("the preview rejects the Phase 2a queries the Go server rejects", async ({ request }) => {
  const headers = { referer: "http://127.0.0.1:4174/?scenario=holding" };
  const cases: Array<[string, number, string | null]> = [
    ["/api/portfolio/equity?range=custom&from=2026-08-20&to=2026-08-26&max_points=50", 200, null],
    ["/api/portfolio/equity?max_points=49", 400, "invalid_request"],
    ["/api/portfolio/equity?max_points=2001", 400, "invalid_request"],
    ["/api/portfolio/equity?range=custom&from=2026-08-26", 400, "invalid_request"],
    ["/api/portfolio/equity?range=7d&from=2026-08-20", 400, "invalid_request"],
    ["/api/portfolio/equity?range=week", 400, "invalid_request"],
    ["/api/portfolio/equity?limit=5", 400, "unsupported_query_parameter"],
    ["/api/logs?limit=501", 400, "invalid_request"],
    ["/api/logs?limit=0", 400, "invalid_request"],
    ["/api/logs?before_sequence=0", 400, "invalid_request"],
    ["/api/logs?trading_date=2026-02-30", 400, "invalid_request"],
    ["/api/logs?trading_date=2026-13-01", 400, "invalid_request"],
    ["/api/portfolio/equity?range=custom&from=2026-08-99&to=2026-08-26", 400, "invalid_request"],
    ["/api/logs?limit=1&limit=2", 400, "invalid_request"],
    ["/api/logs?offset=5", 400, "unsupported_query_parameter"],
    ["/api/status?range=7d", 400, "unsupported_query_parameter"],
    ["/api/portfolio/positions?mode=live", 400, "unsupported_query_parameter"],
  ];
  for (const [path, statusCode, error] of cases) {
    const response = await request.get(path, { headers });
    expect(response.status(), path).toBe(statusCode);
    if (error) expect((await response.json()).error, path).toBe(error);
  }
  // A read page of the log is never complete or empty: the writer may drop rows.
  const dated = await (await request.get("/api/logs?trading_date=2026-08-26&limit=5", { headers })).json();
  assertLogsResponse(dated);
  expect(dated.data_status).toBe("partial");
  for (const row of dated.rows) expect(row.trading_date).toBe("2026-08-26");
  const none = await (await request.get("/api/logs?trading_date=2026-06-01", { headers })).json();
  expect([none.data_status, none.rows]).toEqual(["partial", []]);
});

// Serves /api/status with the server's trading day replaced.
async function statusDate(page: Page, date: string | null) {
  await page.route("**/api/status", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.clock.current_trading_date = date;
    if (date === null) body.clock.calendar = "unavailable";
    await route.fulfill({ response, json: body });
  });
}

function dayRequests(page: Page): string[] {
  const days: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === "/api/history/day") days.push(url.searchParams.get("trading_date") ?? "");
  });
  return days;
}

for (const [label, browserClock, serverDay] of [
  ["at 20:00 on a trading day, the next trading day", "2026-08-26T20:00:00+08:00", "2026-08-27"],
  ["at 20:00 on a Saturday, the next trading day", "2026-08-29T20:00:00+08:00", "2026-08-31"],
] as const) {
  test(`home reads the status trading day ${label}, not the browser's date`, async ({ page }) => {
    await page.clock.setFixedTime(new Date(browserClock));
    await statusDate(page, serverDay);
    const days = dayRequests(page);
    await page.goto("/?scenario=completed");
    await expect(page.locator('[data-page="home"] .home-overview .panel-title')).toHaveText("總覽 · " + serverDay.slice(5).replace("-", "/"));
    await expect.poll(() => days.length).toBeGreaterThan(0);
    expect([...new Set(days)]).toEqual([serverDay]);
  });
}

test("without a confirmed trading day home says so and reads no day data", async ({ page }) => {
  const days = dayRequests(page);
  await statusDate(page, null);
  await page.goto("/?scenario=completed");
  await expect(page.getByTestId("trading-day-unconfirmed")).toContainText("交易日未確認");
  await expect(page.getByTestId("trading-day-unconfirmed")).toContainText("交易所日曆");
  await page.unroute("**/api/status");
  await page.route("**/api/status", (route) => route.fulfill({ status: 503, json: { error: "dashboard_unavailable" } }));
  await page.locator("#refresh").click();
  await expect(page.getByTestId("trading-day-unconfirmed")).toContainText("伺服器狀態讀取失敗");
  await expect(page.locator("#page-home #notice")).toContainText("本次讀取失敗");
  await page.waitForTimeout(300);
  expect(days).toEqual([]);
  // Another page still reads its own data.
  await page.goto("/?scenario=completed#/performance");
  await expect(page.locator("#page-performance #notice")).toContainText("頁面讀取");
});
