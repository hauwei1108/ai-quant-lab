import { test, expect, type Page } from "@playwright/test";

const pageErrors = new WeakMap<Page, string[]>();

test.beforeEach(async ({ page }) => {
  const failures: string[] = [];
  pageErrors.set(page, failures);
  page.on("pageerror", error => failures.push(error.message));
  await page.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
});
test.afterEach(async ({ page }) => { expect(pageErrors.get(page)).toEqual([]); });

test("history tabs request only their own data", async ({ page }) => {
  const paths: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/")) paths.push(path);
  });
  for (const tab of ["performance", "trades", "strategies", "operations"]) {
    paths.length = 0;
    await page.goto(`/?scenario=completed#${tab}`);
    await expect(page.locator("#notice")).toContainText("頁面讀取");
    // React StrictMode may abort and replay the initial effect in preview.
    expect([...new Set(paths)]).toEqual([`/api/history/${tab}`]);
  }
});

test("leaving a stalled overview cancels its requests and clears loading", async ({ page }) => {
  let canceled = false;
  page.on("requestfailed", request => {
    if (request.url().includes("/api/history/day?")) canceled = true;
  });
  await page.route("**/api/history/day?*", () => {});
  const started = page.waitForRequest("**/api/history/day?*");
  await page.goto("/?scenario=completed");
  await started;
  await page.getByRole("tab", { name: /交易紀錄/ }).click();
  await expect(page.locator("#panel-trades")).toContainText("完整 1 · 部分 0");
  await expect(page.locator("#notice")).toContainText("頁面讀取");
  await expect.poll(() => canceled).toBe(true);
});

test("a stalled response ends with a retryable timeout", async ({ page }) => {
  await page.clock.install();
  await page.route("**/api/history/performance?*", () => {});
  const started = page.waitForRequest("**/api/history/performance?*");
  await page.goto("/?scenario=completed#performance");
  await started;
  await page.clock.fastForward(16_000);
  await expect(page.locator("#panel-performance")).toContainText("讀取逾時");
  await expect(page.locator("#notice")).toContainText("本次讀取失敗");
});

test("incomplete data does not become a completed day or zero profit", async ({ page }) => {
  await page.goto("/?scenario=incomplete");
  await expect(page.locator("#fixture-preview")).toContainText("合成資料");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("尚未完成");
  await expect(page.locator(".pnl-evidence-banner")).toContainText("已取得券商 Snapshot");
  await expect(page.locator(".desk-kpis .metric-value").first()).toHaveText("—");
  await expect(page.locator(".selection-flow")).toContainText("TX 市場狀態");
  await expect(page.locator(".selection-flow")).toContainText("Selector 2.0.0");
  await expect(page.locator(".observation-strip")).toContainText("0 已完成日盤");
});
test("completed cash stays flat and carries no invented trade", async ({ page }) => {
  await page.goto("/?scenario=cash");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("策略選擇空手");
  await expect(page.getByText("0 口 · 空手", { exact: true })).toBeVisible();
  await expect(page.locator(".pnl-evidence-banner")).toContainText("本日沒有成交");
  await expect(page.locator(".selection-flow")).toContainText("Cash／沒有選定策略");
  await expect(page.locator(".observation-strip")).toContainText("1 完整空手日");
  await expect(page.locator(".daily-review-panel")).toContainText("日盤");
  await expect(page.locator(".daily-review-panel")).toContainText("夜盤");
  await expect(page.locator(".daily-review-panel")).toContainText("空手");
  await page.getByRole("tab", { name: /交易紀錄/ }).click();
  await expect(page.locator("#panel-trades")).toContainText("完整 0 · 部分 0");
});
test("completed trade shows net PnL, supports navigation and trade details", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("已完成");
  await expect(page.locator(".desk-pnl-value")).toHaveText("+2,320 TWD");
  await expect(page.locator(".pnl-evidence-banner")).toContainText("成交與費稅報告");
  await expect(page.locator(".selection-flow")).toContainText("Sideway");
  await expect(page.locator(".daily-review-panel")).toContainText("已平倉 +2,320 TWD");
  await expect(page.locator(".daily-review-panel")).toContainText("條件已核對，暫無新疑點");
  await page.getByRole("tab", { name: /交易紀錄/ }).click();
  await expect(page.locator("#panel-trades")).toContainText("完整 1 · 部分 0");
  await page.locator("#panel-trades tbody tr").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
});
test("PnL and selector summary stay readable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=completed");
  await expect(page.locator(".desk-kpis .metric-tile")).toHaveCount(4);
  await expect(page.locator(".pnl-evidence-banner")).toContainText("成交與費稅報告");
  await expect(page.locator(".selection-flow")).toContainText("盤前 Selector");
  await expect(page.locator(".candidate-detail summary")).toContainText("查看 2 個凍結候選");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
test("read failure is visible and can be retried without authentication or AWS", async ({ page }) => {
  await page.goto("/?scenario=error");
  await expect(page.locator("#panel-overview")).toContainText("目前無法讀取資料");
  const request = page.waitForResponse(response => response.url().includes("/api/history/day"));
  await page.getByRole("button", { name: /立即重新整理/ }).click();
  expect((await request).status()).toBe(503);
  await expect(page.locator("#panel-overview")).not.toContainText("已完成");
});
