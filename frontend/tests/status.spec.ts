import type { Page } from "@playwright/test";
import { assertLogsResponse, assertPortfolioEquityResponse, assertPortfolioPositionsResponse, assertStatusResponse } from "../src/contract";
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
