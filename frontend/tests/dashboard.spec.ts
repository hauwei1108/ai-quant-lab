import { test, expect, type Locator, type Page } from "@playwright/test";
import { cumulativePnlOption } from "../src/charts/options/cumulative-pnl";
import type { ChartPalette } from "../src/charts/palette";
import type { PerformancePoint } from "../src/types";

const readPaletteForTest = (): ChartPalette => ({ ink: "#111", muted: "#222", line: "#333", lineStrong: "#444", surface: "#555", accent: "#666", paper: "#777", warn: "#888", pnlUp: "#f00", pnlDown: "#0f0" });

const pageErrors = new WeakMap<Page, string[]>();

test.beforeEach(async ({ page }) => {
  const failures: string[] = [];
  pageErrors.set(page, failures);
  page.on("pageerror", error => failures.push(error.message));
  await page.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
});
test.afterEach(async ({ page }) => { expect(pageErrors.get(page)).toEqual([]); });

const nav = (page: Page) => page.getByRole("navigation", { name: "Dashboard 主要頁面" });
// Nav names overlap ("交易" is part of "交易紀錄"), so links are matched exactly.
const navLink = (page: Page, name: string) => nav(page).getByRole("link", { name, exact: true });
// Settings lives in the AQ menu (FreqUI), not among the five navbar links.
async function openSettings(page: Page) {
  await page.locator("#account-menu-button").click();
  await page.locator("#account-menu").getByRole("link", { name: "設定" }).click();
  await expect(page.locator('[data-page="settings"]')).toBeVisible();
}
const pill = (page: Page) => page.locator(".navbar .status-pill");

// Resolve a CSS colour (a custom property value) to the browser's computed rgb string.
async function resolvedColor(page: Page, variable: string): Promise<string> {
  return page.evaluate(name => {
    const probe = document.createElement("span");
    probe.style.color = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  }, variable);
}
const rgb = (color: string) => color.match(/\d+/g)!.slice(0, 3).map(Number);
const colorOf = (locator: Locator) => locator.evaluate(element => getComputedStyle(element).color);
const gridColumns = (locator: Locator) => locator.evaluate(element => getComputedStyle(element).gridTemplateColumns.split(" ").length);

test("history routes request only their own data", async ({ page }) => {
  const paths: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/")) paths.push(path);
  });
  for (const [route, endpoint] of [["performance", "performance"], ["trades", "trades"], ["strategies", "strategies"], ["logs", "operations"]]) {
    paths.length = 0;
    await page.goto(`/?scenario=completed#/${route}`);
    await expect(page.locator(`#page-${route} #notice`)).toContainText("頁面讀取");
    // React StrictMode may abort and replay the initial effect in preview.
    expect([...new Set(paths)]).toEqual([`/api/history/${endpoint}`]);
  }
});

test("only the active route's page is mounted", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.locator("[data-page]")).toHaveCount(1);
  await expect(page.locator('[data-page="home"]')).toBeVisible();
  // The navbar has exactly the five FreqUI-style text links.
  await expect(nav(page).getByRole("link")).toHaveText(["交易", "績效", "交易紀錄", "策略", "日誌"], { useInnerText: true });
  for (const [name, route] of [["績效", "performance"], ["交易紀錄", "trades"], ["策略", "strategies"], ["日誌", "logs"], ["交易", "home"]]) {
    await navLink(page, name).click();
    await expect(page.locator("[data-page]")).toHaveCount(1);
    await expect(page.locator(`[data-page="${route}"]`)).toBeVisible();
    await expect(navLink(page, name)).toHaveAttribute("aria-current", "page");
  }
  await openSettings(page);
  await expect(page.locator("[data-page]")).toHaveCount(1);
  await expect(nav(page).locator("[aria-current]")).toHaveCount(0);
  await expect(page.locator("[hidden][role=tabpanel], [role=tablist]")).toHaveCount(0);
});

test("hash routes: day view, unknown hashes, and skip link keep the router state", async ({ page }) => {
  const days: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/history/day") days.push(url.searchParams.get("trading_date") ?? "");
  });
  await page.goto("/?scenario=completed#/day/2026-08-20");
  await expect(page.locator("#trading-date")).toHaveValue("2026-08-20");
  await expect(page.getByRole("link", { name: "回到今天" })).toBeVisible();
  expect(days).toContain("2026-08-20");
  // Picking today's date returns to the home route.
  await expect(page.locator("#trading-date")).toHaveAttribute("max", "2026-08-26");
  const historyLength = await page.evaluate(() => window.history.length);
  await page.locator("#trading-date").fill("2026-08-26");
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/");
  await page.locator("#trading-date").fill("2026-08-19");
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/day/2026-08-19");
  // Editing the date replaces the history entry instead of pushing one per change,
  // and the date input keeps keyboard focus while the other date loads.
  expect(await page.evaluate(() => window.history.length)).toBe(historyLength);
  await expect(page.locator("#trading-date")).toBeFocused();
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  // Malformed dates, unknown routes and a missing leading slash fall back to home,
  // and the address bar is rewritten so it never shows a page that is not open.
  for (const bad of ["#/day/2026-13-45", "#/nowhere", "#performance", "#operations"]) {
    await page.goto("/?scenario=completed" + bad);
    await expect(page.locator('[data-page="home"]')).toBeVisible();
    await expect.poll(() => page.evaluate(() => window.location.hash), { message: bad }).toBe("#/");
  }
  // The skip link must not rewrite the hash (it would route to home).
  await page.goto("/?scenario=completed#/trades");
  await page.keyboard.press("Tab");
  await page.getByRole("link", { name: "跳到主要內容" }).press("Enter");
  expect(await page.evaluate(() => window.location.hash)).toBe("#/trades");
  await expect(page.locator("#main-content")).toBeFocused();
});

test("the shell keeps the Simulation badge, refresh and the account menu on every route", async ({ page }) => {
  await page.goto("/?scenario=completed");
  for (const route of ["", "performance", "trades", "strategies", "logs", "settings"]) {
    await page.evaluate(hash => { window.location.hash = hash; }, `#/${route}`);
    await expect(page.locator(`[data-page="${route || "home"}"]`)).toBeVisible();
    await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
    await expect(page.locator("#refresh")).toHaveAccessibleName("立即重新整理");
    await expect(page.getByText("每分鐘自動更新", { exact: true })).toBeVisible();
    // AQ ▾ holds Settings and Logout; it closes with Escape and on navigation.
    await page.locator("#account-menu-button").click();
    await expect(page.locator("#account-menu-button")).toHaveAttribute("aria-expanded", "true");
    await expect(page.getByRole("link", { name: "登出" })).toHaveAttribute("href", "/auth/logout");
    await expect(page.locator("#account-menu").getByRole("link", { name: "設定" })).toHaveAttribute("href", "#/settings");
    await page.keyboard.press("Escape");
    await expect(page.locator("#account-menu")).toHaveCount(0);
    await expect(page.locator("#account-menu-button")).toBeFocused();
  }
  await page.locator("#account-menu-button").click();
  await page.evaluate(() => { window.location.hash = "#/logs"; });
  await expect(page.locator("#account-menu")).toHaveCount(0);
});

test("the minute tick and the refresh button reload only the active route's data", async ({ page }) => {
  await page.clock.install();
  const paths: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/")) paths.push(path);
  });
  await page.goto("/?scenario=completed#/trades");
  await expect(page.locator("#page-trades #notice")).toContainText("頁面讀取");

  paths.length = 0;
  let reloaded = page.waitForResponse(response => response.url().includes("/api/history/trades"));
  await page.clock.fastForward(60_000);
  await reloaded;
  expect([...new Set(paths)]).toEqual(["/api/history/trades"]);

  paths.length = 0;
  reloaded = page.waitForResponse(response => response.url().includes("/api/history/trades"));
  await page.locator("#refresh").click();
  await reloaded;
  expect([...new Set(paths)]).toEqual(["/api/history/trades"]);

  // Settings has nothing to read: no tick and no refresh button request anything.
  await openSettings(page);
  await expect(page.locator("#refresh")).toBeDisabled();
  paths.length = 0;
  await page.clock.fastForward(60_000);
  await page.waitForTimeout(300);
  expect(paths).toEqual([]);
});

test("Back and Forward move between routes, and a trade dialog does not stay open over another page", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await navLink(page, "績效").click();
  await navLink(page, "日誌").click();
  await expect(page.locator('[data-page="logs"]')).toBeVisible();
  await page.goBack();
  await expect(page.locator('[data-page="performance"]')).toBeVisible();
  await page.goBack();
  await expect(page.locator('[data-page="home"]')).toBeVisible();
  await page.goForward();
  await expect(page.locator('[data-page="performance"]')).toBeVisible();

  await navLink(page, "交易紀錄").click();
  await page.locator("#page-trades tbody tr").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // The open trade's row is the selected (light teal) row.
  await expect(page.locator("#page-trades tbody tr").first()).toHaveAttribute("aria-selected", "true");
  await page.goBack();
  await expect(page.locator('[data-page="performance"]')).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("navigation is keyboard operable, retitles the page and moves focus to the new heading", async ({ page }) => {
  await page.goto("/?scenario=completed");
  // FreqUI-style title: the open position count first (flat after today's round trip).
  await expect(page).toHaveTitle("(0) AI Quant Lab");
  // The first load must not steal focus from the skip link.
  await expect(page.locator("[data-page] h2")).not.toBeFocused();
  await navLink(page, "交易紀錄").focus();
  await page.keyboard.press("Enter");
  await expect(navLink(page, "交易紀錄")).toHaveAttribute("aria-current", "page");
  await expect(navLink(page, "交易")).not.toHaveAttribute("aria-current", "page");
  await expect(page).toHaveTitle("交易紀錄 · AI Quant Lab");
  await expect(page.getByRole("heading", { name: "交易紀錄", level: 2 })).toBeFocused();
  // The mode badge is plain text: its name is its content, not an ARIA label on a span.
  await expect(page.locator(".mode-badge")).not.toHaveAttribute("aria-label", /.*/);
  await expect(page.locator(".mode-badge")).toHaveText("執行模式：PAPER · SIMULATION");
});

test("every data route shows its own read failure and a failed notice", async ({ page }) => {
  for (const route of ["performance", "trades", "strategies", "logs"]) {
    await page.goto(`/?scenario=error#/${route}`);
    await expect(page.locator(`#page-${route}`)).toContainText("目前無法讀取資料");
    await expect(page.locator(`#page-${route} #notice`)).toContainText("本次讀取失敗");
  }
});

test("leaving a stalled home page cancels its requests and clears loading", async ({ page }) => {
  let canceled = false;
  page.on("requestfailed", request => {
    if (request.url().includes("/api/history/day?")) canceled = true;
  });
  await page.route("**/api/history/day?*", () => {});
  const started = page.waitForRequest("**/api/history/day?*");
  await page.goto("/?scenario=completed");
  await started;
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText(/完整 \d+ · 部分 \d+/);
  await expect(page.locator("#notice")).toContainText("頁面讀取");
  await expect.poll(() => canceled).toBe(true);
});

test("a stalled response ends with a retryable timeout", async ({ page }) => {
  await page.clock.install();
  await page.route("**/api/history/performance?*", () => {});
  const started = page.waitForRequest("**/api/history/performance?*");
  await page.goto("/?scenario=completed#/performance");
  await started;
  await page.clock.fastForward(16_000);
  await expect(page.locator("#page-performance")).toContainText("讀取逾時");
  await expect(page.locator("#notice")).toContainText("本次讀取失敗");
});

test("incomplete data does not become a completed day or zero profit", async ({ page }) => {
  await page.goto("/?scenario=incomplete");
  await expect(page.locator("#fixture-preview")).toContainText("合成資料");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("尚未完成");
  await expect(page.locator(".pnl-evidence-banner")).toContainText("已取得券商 Snapshot");
  await expect(page.locator('[data-metric="today-realized"] .fact-value')).toHaveText("—");
  await expect(page.locator('[data-metric="today-net"] .pnl-tag')).toHaveText("—");
  await expect(page.locator(".selection-flow")).toContainText("TX 市場狀態");
  await expect(page.locator(".selection-flow")).toContainText("Selector 2.0.0");
  // 30 history days are complete; today is not counted as one.
  await expect(page.locator(".observation-strip")).toContainText("30 已完成日盤");
  // The curve stops at the last reliable day: today is unknown, not a flat zero.
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveAttribute("aria-label", /其後 1 日無可靠資料$/);
  await expect(page.locator('[data-section="system"]')).toContainText("UNKNOWN");
});

test("without any reliable day the home shows no curve rather than a flat zero line", async ({ page }) => {
  await page.route("**/api/history/performance?*", async route => {
    const response = await route.fetch();
    const performance = await response.json();
    performance.daily = performance.daily.map((point: Record<string, unknown>) => ({ ...point, data_status: point.data_status === "empty" ? "empty" : "partial",
      realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_net_realized_pnl_twd: null }));
    await route.fulfill({ response, json: performance });
  });
  await page.goto("/?scenario=incomplete");
  await expect(page.locator('[data-section="performance"]')).toContainText("尚未累積可用的損益曲線");
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveCount(0);
});
test("completed cash stays flat and carries no invented trade", async ({ page }) => {
  await page.goto("/?scenario=cash");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("策略條件未達，維持空手");
  await expect(page.getByText("0 口 · 空手", { exact: true })).toBeVisible();
  await expect(page.locator(".pnl-evidence-banner")).toContainText("本日沒有成交");
  await expect(page.locator(".selection-flow")).toContainText("Cash／沒有選定策略");
  // Six cash days in the history, plus today.
  await expect(page.locator(".observation-strip")).toContainText("7 完整空手日");
  await expect(page.locator('[data-section="trades"]')).toContainText("今天尚無交易紀錄");
  await expect(page.locator(".daily-review-panel")).toContainText("日盤");
  await expect(page.locator(".daily-review-panel")).toContainText("夜盤");
  await expect(page.locator(".daily-review-panel")).toContainText("空手");
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText("完整 28 · 部分 1");
  await expect(page.locator("#page-trades tbody tr", { hasText: "2026/08/26" })).toHaveCount(0);
});
test("completed trade shows net PnL, supports navigation and trade details", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("已完成");
  // The whole Paper period: the history plus today's +2,320.
  await expect(page.locator(".desk-pnl-value")).toHaveText("+17,970 TWD");
  await expect(page.locator(".pnl-evidence-banner")).toContainText("成交與費稅報告");
  await expect(page.locator(".selection-flow")).toContainText("Sideway");
  await expect(page.locator(".daily-review-panel")).toContainText("已平倉 +2,320 TWD");
  await expect(page.locator(".daily-review-panel")).toContainText("條件已核對，暫無新疑點");
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText("完整 29 · 部分 1");
  // Newest first: today's winning round trip.
  await expect(page.locator("#page-trades tbody tr").first()).toContainText("2026/08/26");
  await page.locator("#page-trades tbody tr").first().click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // Both P&L rows of the detail carry the profit colour as well as the sign.
  await expect(page.getByRole("dialog").locator(".fact", { hasText: "扣費後淨損益" }).locator(".pnl-tag.pnl-up")).toHaveText(/^\+/);
  await expect(page.getByRole("dialog").locator(".fact", { hasText: "已實現損益" }).locator(".pnl-up")).toHaveText(/^\+/);
  // Trade results are words, not raw codes.
  await expect(page.getByRole("dialog").locator(".dialog-status")).toContainText("獲利");
});
test("PnL and selector summary stay readable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=completed");
  await expect(page.locator('[data-page="home"] [data-metric]')).toHaveCount(4);
  await expect(page.locator(".pnl-evidence-banner")).toContainText("成交與費稅報告");
  await expect(page.locator(".selection-flow")).toContainText("盤前 Selector");
  await expect(page.locator(".candidate-detail summary")).toContainText("查看 2 個凍結候選");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
test("no route scrolls horizontally at 390px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=holding");
  for (const route of ["", "day/2026-08-20", "performance", "trades", "strategies", "logs", "settings"]) {
    const name = route === "" || route.startsWith("day/") ? "home" : route;
    await page.evaluate(hash => { window.location.hash = hash; }, `#/${route}`);
    // Measure the new route once it has loaded, not the page left behind.
    if (route.startsWith("day/")) await expect(page.locator("#trading-date")).toHaveValue(route.slice(4));
    await expect(page.locator(`[data-page="${name}"]`)).toBeVisible();
    await expect(page.locator("[data-page]")).toHaveCount(1);
    if (name !== "settings") await expect(page.locator(`#page-${name} #notice`)).toContainText("頁面讀取");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), route).toBe(true);
  }
});
test("read failure is visible and can be retried without authentication or AWS", async ({ page }) => {
  await page.goto("/?scenario=error");
  await expect(page.locator("#page-home")).toContainText("目前無法讀取資料");
  const request = page.waitForResponse(response => response.url().includes("/api/history/day"));
  await page.getByRole("button", { name: /立即重新整理/ }).click();
  expect((await request).status()).toBe(503);
  await expect(page.locator("#page-home")).not.toContainText("已完成");
});

test("session evidence distinguishes missing data cash and does not claim a full cycle", async ({ page }) => {
  await page.goto("/?scenario=cash");
  const night = page.getByRole("region", { name: "夜盤執行證據" });
  await expect(night).toContainText("資料不足，維持空手");
  await expect(night).toContainText("完整交易週期尚未驗證");
  await night.getByText("查看核對細節").click();
  await expect(night).toContainText("reference_warmup_cash");
  await expect(night).toContainText("fresh_host_snapshot");
  await expect(page.getByRole("region", { name: "日盤執行證據" })).toContainText("策略條件未達，維持空手");
});

test("a recorded Risk refusal retains the accepted decision and its specific reason", async ({ page }) => {
  await page.route("**/api/paper/session?*", async route => {
    const response = await route.fetch();
    const observed = await response.json();
    if (new URL(route.request().url()).searchParams.get("session") === "day") {
      observed.evidence.selection_action = "enter";
      observed.evidence.cash_category = "not_cash";
      observed.evidence.decision_reason = "accepted_enter";
      observed.evidence.risk = { status: "rejected", allowed: false, reason_code: "daily_new_risk_blocked", state: "new_risk_blocked", observed_at: "2026-08-26T08:47:01+08:00" };
    }
    await route.fulfill({ response, json: observed });
  });
  await page.goto("/?scenario=cash");
  const day = page.getByRole("region", { name: "日盤執行證據" });
  await expect(day).toContainText("風控拒絕進場");
  await expect(day).toContainText("已達當日新增風險限制");
  await expect(day).not.toContainText("策略條件未達");
  await expect(day).toContainText("完整交易週期尚未驗證");
  await day.getByText("查看核對細節").click();
  await expect(day).toContainText("accepted_enter");
  await expect(day).toContainText("daily_new_risk_blocked");
  await expect(page.getByRole("heading", { name: "風控拒絕進場", exact: true })).toBeVisible();
});

test("home keeps the approved section order", async ({ page }) => {
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-chart="session-price"]')).toBeVisible();
  const sections = await page.locator('[data-page="home"] [data-section]').evaluateAll(elements => elements.map(element => element.getAttribute("data-section")));
  // today status, position, today P&L, system summary first; then Decision, Stage Timeline,
  // Risk, orders, price chart, Performance, Recent Trades; evidence and review last.
  expect(sections).toEqual(["status", "position", "pnl", "system", "position-detail", "decision", "timeline", "risk", "orders", "price", "performance", "trades", "evidence", "review"]);
  await expect(page.locator("#trading-date")).toBeVisible();
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
});

test("the 12-column grid collapses to 6 columns under 980px and 1 under 640px", async ({ page }) => {
  const grid = page.locator('[data-page="home"] > .grid');
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=completed");
  await expect(grid).toBeVisible();
  expect(await gridColumns(grid)).toBe(12);
  await page.setViewportSize({ width: 979, height: 900 });
  expect(await gridColumns(grid)).toBe(6);
  await page.setViewportSize({ width: 800, height: 900 });
  expect(await gridColumns(grid)).toBe(6);
  await page.setViewportSize({ width: 639, height: 900 });
  expect(await gridColumns(grid)).toBe(1);
  await page.setViewportSize({ width: 980, height: 900 });
  expect(await gridColumns(grid)).toBe(12);
});

test("profit is red and loss is green, with the sign always shown", async ({ page }) => {
  const up = await (async () => { await page.goto("/?scenario=completed"); return resolvedColor(page, "--pnl-up"); })();
  const down = await resolvedColor(page, "--pnl-down");
  expect(rgb(up)[0]).toBeGreaterThan(rgb(up)[1]);
  expect(rgb(down)[1]).toBeGreaterThan(rgb(down)[0]);

  const profit = page.locator('[data-metric="today-net"] .pnl-tag');
  await expect(profit).toHaveText("+2,320 TWD");
  await expect(profit).toHaveClass(/pnl-up/);
  expect(await colorOf(profit)).toBe(up);
  // The tag is FreqUI's: a 2px border in the P&L colour and a ▲ (drawn, not text).
  expect(await profit.evaluate(element => [getComputedStyle(element).borderTopWidth, getComputedStyle(element).borderTopColor])).toEqual(["2px", up]);
  expect(await profit.evaluate(element => getComputedStyle(element, "::before").borderBottomColor)).toBe(up);

  await page.goto("/?scenario=loss");
  const loss = page.locator('[data-metric="today-net"] .pnl-tag');
  await expect(loss).toHaveText(/^[-−]1,580 TWD$/);
  await expect(loss).toHaveClass(/pnl-down/);
  expect(await colorOf(loss)).toBe(down);
  // A past day where both lanes lost.
  await page.goto("/?scenario=loss#/day/2026-07-22");
  const pastLoss = page.locator('[data-metric="today-net"] .pnl-tag');
  await expect(pastLoss).toHaveText(/^[-−]2,780 TWD$/);
  await expect(pastLoss).toHaveClass(/pnl-down/);
  expect(await colorOf(pastLoss)).toBe(down);

  // Unknown stays neutral instead of taking a profit or loss colour.
  await page.goto("/?scenario=incomplete");
  const unknown = page.locator('[data-metric="today-net"] .pnl-tag');
  await expect(unknown).toHaveText("—");
  expect(await colorOf(unknown)).not.toBe(up);
  expect(await colorOf(unknown)).not.toBe(down);
  expect(await unknown.evaluate(element => getComputedStyle(element).borderTopColor)).not.toBe(up);
  expect(await unknown.evaluate(element => getComputedStyle(element).borderTopColor)).not.toBe(down);
  expect(await unknown.evaluate(element => getComputedStyle(element, "::before").content)).toBe("none");
});

test("dark is the default theme; light and system are selectable and persist across reload", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  const darkBackground = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);

  await page.goto("/?scenario=completed#/settings");
  await expect(page.getByLabel("深色")).toBeChecked();
  await page.getByLabel("亮色").check();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe(darkBackground);

  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect(page.getByLabel("亮色")).toBeChecked();

  await page.emulateMedia({ colorScheme: "dark" });
  await page.getByLabel("跟隨系統").check();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(page.getByLabel("跟隨系統")).toBeChecked();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("charts are redrawn with the new palette when the theme changes", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.addInitScript(() => window.localStorage.setItem("aiql.dashboard.settings.v1", JSON.stringify({ theme: "system", timeZone: "Asia/Taipei" })));
  await page.goto("/?scenario=holding#/performance");
  const canvas = page.locator('[data-chart="cumulative-pnl"] canvas').first();
  await expect(canvas).toBeVisible();
  const before = await canvas.evaluate(element => (element as HTMLCanvasElement).toDataURL());
  await page.emulateMedia({ colorScheme: "light" });
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await expect.poll(() => canvas.evaluate(element => (element as HTMLCanvasElement).toDataURL())).not.toBe(before);
});

test("storage failures fall back to defaults without breaking the page", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "localStorage", { get() { throw new Error("storage blocked"); } });
  });
  await page.goto("/?scenario=completed#/settings");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByLabel("亮色").check();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");

  const corrupt = await page.context().newPage();
  const corruptErrors: string[] = [];
  corrupt.on("pageerror", error => corruptErrors.push(error.message));
  await corrupt.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
  await corrupt.addInitScript(() => window.localStorage.setItem("aiql.dashboard.settings.v1", "{not json"));
  await corrupt.goto("/?scenario=completed");
  await expect(corrupt.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(corrupt.locator('[data-page="home"]')).toBeVisible();
  expect(corruptErrors).toEqual([]);
});

test("display time zone changes times but never trading dates", async ({ page }) => {
  await page.goto("/?scenario=incomplete");
  const position = page.locator('[data-metric="position"]');
  await expect(position).toContainText("2026/08/26 09:04 核對");
  await expect(page.locator('[data-page="home"] .page-toolbar')).toContainText("2026-08-26 · 日盤觀察");

  await openSettings(page);
  await page.getByLabel("UTC", { exact: true }).check();
  await expect(page.getByTestId("zone-sample")).toContainText("UTC");
  await navLink(page, "交易").click();
  await expect(position).toContainText("2026/08/26 01:04 核對");
  await expect(page.locator('[data-page="home"] .page-toolbar')).toContainText("2026-08-26 · 日盤觀察");
  await expect(page.locator("#trading-date")).toHaveValue("2026-08-26");
  await expect(page.locator("#notice")).toContainText("(UTC)");

  // The trading date column stays the exchange date in either zone, and the choice persists.
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades tbody tr").first()).toContainText("2026/08/26");
  await page.reload();
  await openSettings(page);
  await expect(page.getByLabel("UTC", { exact: true })).toBeChecked();
  await page.getByLabel("台北時間 (Asia/Taipei)").check();
  await navLink(page, "交易").click();
  await expect(position).toContainText("2026/08/26 09:04 核對");
});

test("ECharts charts expose a label and a name for assistive technology and tests", async ({ page }) => {
  await page.goto("/?scenario=holding");
  for (const name of ["cumulative-pnl", "session-price"]) {
    const chart = page.locator(`[data-chart="${name}"]`);
    await expect(chart).toHaveAttribute("role", "img");
    await expect(chart).toHaveAttribute("aria-label", /.+/);
    await expect(chart.locator("canvas").first()).toBeVisible();
  }
  // The old hand-drawn SVG charts are gone.
  await expect(page.locator("svg[role=img]")).toHaveCount(0);
  // The label names the last reliable value and how many later days are unknown, not "latest".
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveAttribute("aria-label", /最近可靠值 \+11,610 TWD，其後 1 日無可靠資料/);
  // The multi-day position was entered on 2026-08-21, so today's chart has no entry fill.
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /最近價格 45,236，停損 44,868$/);
  await page.goto("/?scenario=completed");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /進場 45,000（08:47）.*出場 45,240（13:43）/);
});

test("the cumulative chart option breaks the line at unknown days and adds no zero series", () => {
  const point = (trading_date: string, cumulative: number | null): PerformancePoint => ({
    trading_date, data_status: cumulative === null ? "empty" : "complete", realized_pnl_twd: cumulative, fees_twd: null,
    net_realized_pnl_twd: cumulative, cumulative_net_realized_pnl_twd: cumulative, verified_trades: null, partial_records: null,
  });
  const daily = [point("2026-08-24", 1200), point("2026-08-25", null), point("2026-08-26", null)];
  const unknown = daily.map((point, index) => (point.cumulative_net_realized_pnl_twd === null ? index : -1)).filter(index => index >= 0);
  expect(unknown.length).toBeGreaterThan(0);
  const option = cumulativePnlOption(daily, readPaletteForTest()) as unknown as {
    series: Array<{ name: string; connectNulls: boolean; data: Array<{ value: number } | null> }>;
    tooltip: { formatter: (params: unknown) => string };
  };
  // A solid zero line through unknown days would read as a flat result.
  expect(option.series.map(series => series.name)).toEqual(["cumulative"]);
  expect(option.series[0].connectNulls).toBe(false);
  for (const index of unknown) {
    expect(option.series[0].data[index]).toBeNull();
    expect(option.tooltip.formatter([{ dataIndex: index }])).toContain("— (無可靠資料)");
  }
});

test("the navbar pill keeps event time and read time apart, and Runtime online stays UNKNOWN", async ({ page }) => {
  await page.goto("/?scenario=holding");
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(pill(page).locator(".pill-label")).toHaveText("持倉中");
  await expect(pill(page).locator(".pill-event")).toHaveText(/^事件截至 2026\/08\/26 \d{2}:\d{2}$/);
  await expect(pill(page).locator(".pill-read")).toHaveText(/^讀取 \d{2}:\d{2}$/);
  await expect(pill(page).locator(".pill-runtime")).toHaveText("Runtime UNKNOWN");
  await expect(page).toHaveTitle("(1) AI Quant Lab");
  // A history route reports its own data, not the home page's position.
  await navLink(page, "績效").click();
  await expect(pill(page).locator(".pill-label")).toHaveText("部分資料");
  await expect(pill(page).locator(".pill-event")).toHaveText("資料至 2026-08-26");
  await expect(page).toHaveTitle("績效 · AI Quant Lab");
  // A failed read is an orange light, never an old read shown as current.
  await page.goto("/?scenario=error");
  await expect(page.locator("#page-home")).toContainText("目前無法讀取資料");
  await expect(pill(page)).toHaveClass(/tone-error/);
  await expect(pill(page).locator(".pill-label")).toHaveText("讀取失敗");
  await expect(pill(page).locator(".pill-read")).toHaveText("讀取 —");
  await expect(page).toHaveTitle("AI Quant Lab");
});

test("an unreconciled position is UNKNOWN in the pill and the title, never flat", async ({ page }) => {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    day.position.position.contracts = null;
    day.position.position.direction = null;
    await route.fulfill({ response, json: day });
  });
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-metric="position"] .fact-value')).toHaveText("未確認");
  await expect(pill(page).locator(".pill-label")).toHaveText("部位 UNKNOWN");
  await expect(page).toHaveTitle("(—) AI Quant Lab");
});

test("status lights are teal, amber, orange or grey, never green", async ({ page }) => {
  const notGreen = (color: string) => { const [r, g, b] = rgb(color); return !(g > r && g > b); };
  for (const theme of ["dark", "light"]) {
    await page.addInitScript(value => window.localStorage.setItem("aiql.dashboard.settings.v1", JSON.stringify({ theme: value, timeZone: "Asia/Taipei" })), theme);
    for (const scenario of ["holding", "completed", "error"]) {
      await page.goto(`/?scenario=${scenario}`);
      await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      await expect(page.locator("#page-home #notice")).not.toContainText("正在讀取");
      const lights = await page.locator(".status-light").evaluateAll(elements => elements.map(element => getComputedStyle(element).backgroundColor));
      expect(lights.length).toBeGreaterThan(0);
      for (const light of lights) expect(notGreen(light), `${theme} ${scenario} ${light}`).toBe(true);
    }
    for (const variable of ["--ok", "--warn", "--bad", "--unknown"]) expect(notGreen(await resolvedColor(page, variable)), variable).toBe(true);
  }
});

test("raw codes read as Chinese labels with the code one ⓘ away", async ({ page }) => {
  await page.goto("/?scenario=holding");
  const system = page.locator('[data-section="system"]');
  await expect(system).toContainText("尚無完整損益證據");
  await expect(system).not.toContainText("pnl_observation_unavailable");
  const info = system.getByRole("button", { name: "代碼：尚無完整損益證據" });
  await expect(info).toHaveAttribute("title", "代碼：pnl_observation_unavailable");
  await info.click();
  await expect(system).toContainText("代碼：pnl_observation_unavailable");
  // Panel explanations open from the ⓘ in the title bar.
  const decision = page.locator('[data-section="decision"]');
  await decision.getByRole("button", { name: "說明：今日選擇與執行" }).click();
  await expect(decision.locator(".panel-info")).toContainText("Regime → Selector → Execution");
});

test("panels carry a centred title bar and fixed 50px-unit heights on wide screens only", async ({ page }) => {
  await page.goto("/?scenario=holding");
  const risk = page.locator('[data-section="risk"]');
  const bar = risk.locator(".panel-bar");
  await expect(bar).toContainText("風險狀態");
  const barHeight = await bar.evaluate(element => element.getBoundingClientRect().height);
  expect(barHeight).toBeGreaterThanOrEqual(28);
  expect(barHeight).toBeLessThanOrEqual(34);
  expect(await risk.evaluate(element => element.getBoundingClientRect().height % 50)).toBe(0);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontSize)).toBe("14px");
  expect(await page.evaluate(() => getComputedStyle(document.body).fontVariantNumeric)).toBe("tabular-nums");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await risk.evaluate(element => getComputedStyle(element).height)).not.toBe("300px");
});

test("phones get a short top bar and a fixed bottom bar for the five routes", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=holding");
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
  await expect(pill(page).locator(".pill-label")).toBeVisible();
  await expect(pill(page).locator(".pill-event")).toBeHidden();
  const bar = nav(page);
  expect(await bar.evaluate(element => getComputedStyle(element).position)).toBe("fixed");
  const box = await bar.boundingBox();
  expect(Math.round(box!.y + box!.height)).toBe(844);
  // Phones show the short label of 交易紀錄 under its icon.
  await expect(bar.getByRole("link")).toHaveText(["交易", "績效", "紀錄", "策略", "日誌"], { useInnerText: true });
  await bar.getByRole("link", { name: "紀錄", exact: true }).click();
  await expect(page.locator('[data-page="trades"]')).toBeVisible();
  // ≡ holds the full status, settings and logout.
  await page.locator("#account-menu-button").click();
  const menu = page.locator("#account-menu");
  await expect(menu).toContainText("Runtime 在線：UNKNOWN");
  await expect(menu).toContainText("每分鐘自動更新");
  await expect(menu.getByRole("link", { name: "登出" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  // Tables become cards with their column names.
  await page.keyboard.press("Escape");
  const firstCell = page.locator("#page-trades tbody tr").first().locator("td").first();
  expect(await firstCell.evaluate(element => getComputedStyle(element, "::before").content)).toBe('"日期"');
});

test("the navbar theme button switches between dark and light", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "切換主題" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
  await page.getByRole("button", { name: "切換主題" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
});
