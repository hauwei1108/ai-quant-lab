import { test, expect, type Locator, type Page } from "@playwright/test";
import { cumulativePnlOption } from "../src/charts/options/cumulative-pnl";
import { sessionChartModel, sessionPriceOption, sessionTooltip, type SessionPriceInput } from "../src/charts/options/session-price";
import type { ChartPalette } from "../src/charts/palette";
import type { PerformancePoint, SessionOrderView } from "../src/types";

const readPaletteForTest = (): ChartPalette => ({ ink: "#111", muted: "#222", line: "#333", lineStrong: "#444", surface: "#555", accent: "#0aa", price: "#777", warn: "#fa0",
  pnlUp: "#f00", pnlDown: "#0f0", fillLong: "#06f", fillShort: "#a0f", bandDay: "#010101", bandNight: "#020202", holding: "#030303", zoomFill: "#040404" });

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
// The home page's left column (總覽) and its tabs.
const overview = (page: Page) => page.locator('[data-page="home"] .home-overview');
async function openOverviewTab(page: Page, name: string) {
  await overview(page).getByRole("tab", { name, exact: true }).click();
  await expect(overview(page).getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
}
const sectionsIn = (locator: Locator) => locator.locator("[data-section]").evaluateAll(elements => elements.map(element => element.getAttribute("data-section")));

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
  await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · 08/20");
  await expect(page.getByRole("link", { name: "回到今天" })).toBeVisible();
  // The date picker lives in the 交易日 tab.
  await openOverviewTab(page, "交易日");
  await expect(page.locator("#trading-date")).toHaveValue("2026-08-20");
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
  await expect(page.locator("[data-page] > h2")).not.toBeFocused();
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
  await expect(page.locator('[data-section="pnl"] .pnl-evidence')).toContainText("已取得券商 Snapshot");
  await expect(page.locator('[data-metric="today-realized"]')).toHaveText("—");
  await expect(page.locator('[data-metric="today-net"] .pnl-tag')).toHaveText("—");
  await expect(page.locator('[data-section="decision"]')).toContainText("TX 市場狀態");
  await expect(page.locator('[data-section="decision"]')).toContainText("Selector 2.0.0");
  // 30 history days are complete; today is not counted as one.
  await expect(page.locator('[data-metric="observations"]')).toContainText("30 已完成日盤");
  await expect(page.locator('[data-section="system"]')).toContainText("UNKNOWN");
  // The curve stops at the last reliable day: today is unknown, not a flat zero.
  await navLink(page, "績效").click();
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveAttribute("aria-label", /其後 1 日無可靠資料$/);
});

test("without any reliable day the performance page shows no curve rather than a flat zero line", async ({ page }) => {
  await page.route("**/api/history/performance?*", async route => {
    const response = await route.fetch();
    const performance = await response.json();
    performance.daily = performance.daily.map((point: Record<string, unknown>) => ({ ...point, data_status: point.data_status === "empty" ? "empty" : "partial",
      realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_net_realized_pnl_twd: null }));
    await route.fulfill({ response, json: performance });
  });
  await page.goto("/?scenario=incomplete#/performance");
  await expect(page.locator(".performance-hero")).toContainText("尚未有足夠資料繪製成果曲線");
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveCount(0);
  // The recorded-days list shows those days as unknown (—), never as 0.
  await navLink(page, "交易").click();
  await openOverviewTab(page, "交易日");
  const tags = page.locator(".day-list .pnl-tag");
  await expect(tags.first()).toBeVisible();
  expect(new Set(await tags.allInnerTexts())).toEqual(new Set(["—"]));
});
test("completed cash stays flat and carries no invented trade", async ({ page }) => {
  await page.goto("/?scenario=cash");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("策略條件未達，維持空手");
  await expect(page.getByText("0 口 · 空手", { exact: true })).toBeVisible();
  await expect(page.locator('[data-section="pnl"]')).toContainText("本日沒有成交");
  await expect(page.locator('[data-section="decision"]')).toContainText("Cash／沒有選定策略");
  // Six cash days in the history, plus today.
  await expect(page.locator('[data-metric="observations"]')).toContainText("7 完整空手日");
  await expect(page.locator('[data-section="position-detail"]')).toContainText("目前沒有部位");
  await expect(page.locator('[data-section="trade-detail"]')).toContainText("今日沒有交易，也沒有持倉");
  await expect(page.locator('[data-section="trades"]')).toContainText("今日沒有交易紀錄");
  await openOverviewTab(page, "覆盤");
  const review = page.locator('[data-section="review"]');
  await expect(review).toContainText("日盤");
  await expect(review).toContainText("夜盤");
  await expect(review).toContainText("空手");
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText("完整 28 · 部分 1");
  await expect(page.locator("#page-trades tbody tr", { hasText: "2026/08/26" })).toHaveCount(0);
});
test("completed trade shows net PnL, supports navigation and trade details", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("已完成");
  // The whole Paper period: the history plus today's +2,320.
  await expect(page.locator(".desk-pnl-value")).toHaveText("+17,970 TWD");
  await expect(page.locator('[data-section="pnl"]')).toContainText("成交與費稅報告");
  await expect(page.locator('[data-section="decision"]')).toContainText("Sideway");
  await openOverviewTab(page, "覆盤");
  await expect(page.locator('[data-section="review"]')).toContainText("已平倉 +2,320 TWD");
  await expect(page.locator('[data-section="review"]')).toContainText("條件已核對，暫無新疑點");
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
  await expect(page.getByRole("dialog").locator(".detail-status")).toContainText("獲利");
  // Gross points sit in their own row, apart from the net TWD.
  await expect(page.getByRole("dialog").locator(".fact", { hasText: "點數（扣費前）" })).toContainText("+240 點");
});
test("PnL and selector summary stay readable on a narrow screen", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=completed");
  await expect(overview(page).locator(".status-item")).toHaveCount(4);
  await expect(page.locator('[data-section="pnl"]')).toContainText("成交與費稅報告");
  await expect(page.locator('[data-section="decision"]')).toContainText("盤前 Selector");
  const expand = page.locator('[data-section="decision"] .expand-detail');
  await expect(expand.locator("summary")).toHaveText("展開：AI 建議與 2 個候選");
  await expect(expand.getByRole("list", { name: "凍結候選" })).toBeHidden();
  await expand.locator("summary").click();
  await expect(expand.getByRole("list", { name: "凍結候選" }).getByRole("listitem")).toHaveCount(2);
  await expect(expand).toContainText("AI 盤中建議");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});
test("no route scrolls horizontally at 390px", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=holding");
  for (const route of ["", "day/2026-08-20", "performance", "trades", "strategies", "logs", "settings"]) {
    const name = route === "" || route.startsWith("day/") ? "home" : route;
    await page.evaluate(hash => { window.location.hash = hash; }, `#/${route}`);
    // Measure the new route once it has loaded, not the page left behind.
    if (route.startsWith("day/")) await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · " + route.slice(9).replace("-", "/"));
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
  await openOverviewTab(page, "覆盤");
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
  // The run line at the top of the page names the refusal, not a strategy cash.
  await expect(page.getByRole("heading", { name: "風控拒絕進場", exact: true })).toBeVisible();
  await openOverviewTab(page, "覆盤");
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

test("home: 總覽 on the left opens with status, position, P&L and system, then 今日; the right column is chart, position, detail, recent trades", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-chart="session-price"]')).toBeVisible();
  const left = overview(page);
  const right = page.locator('[data-page="home"] .home-main');
  // The four answers the 2026-08-28 decision puts first are the first things on the page.
  expect((await sectionsIn(page.locator('[data-page="home"]'))).slice(0, 4)).toEqual(["status", "position", "pnl", "system"]);
  await expect(left.locator(".status-item")).toHaveText([/^今日執行：持倉/, /^部位：1 口 · 多單 TMF202609/, /^今日淨損益：—/, /^系統：注意/]);
  // Then the default tab: the decision (Regime confidence is not a win probability), the
  // stage timeline top to bottom and four performance rows.
  await expect(left.getByRole("tab")).toHaveText(["今日", "交易日", "風險", "覆盤", "一般"]);
  await expect(left.getByRole("tab", { name: "今日" })).toHaveAttribute("aria-selected", "true");
  expect(await sectionsIn(left)).toEqual(["status", "position", "pnl", "system", "decision", "timeline", "performance"]);
  await expect(left.locator('[data-section="decision"]')).toContainText("信心 75%（不是獲利機率）");
  await expect(left.locator('[data-section="performance"] .fact')).toHaveCount(4);
  const steps = left.locator(".timeline-step");
  const [first, second] = [(await steps.nth(0).boundingBox())!, (await steps.nth(1).boundingBox())!];
  expect(second.x).toBe(first.x);
  expect(second.y).toBeGreaterThan(first.y);
  expect(await sectionsIn(right)).toEqual(["price", "position-detail", "trade-detail", "trades"]);

  // 3 + 9 columns side by side; 總覽 runs the full height of the right column and scrolls inside.
  const [l, r] = [(await left.boundingBox())!, (await right.boundingBox())!];
  expect(l.x + l.width).toBeLessThan(r.x);
  expect(l.width / (l.width + r.width)).toBeCloseTo(0.25, 1);
  expect(Math.abs(l.y - r.y)).toBeLessThan(1);
  expect(Math.abs(l.y + l.height - (r.y + r.height))).toBeLessThan(1);
  expect(await left.getByRole("tabpanel").evaluate(element => getComputedStyle(element).overflowY)).toBe("auto");
  // Chart: viewport height − 56 (at least 640); then 250, 300 and 300.
  const height = (section: string) => page.locator(`[data-section="${section}"]`).evaluate(element => Math.round(element.getBoundingClientRect().height));
  expect(await height("price")).toBe(900 - 56);
  expect([await height("position-detail"), await height("trade-detail"), await height("trades")]).toEqual([250, 300, 300]);
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 600 });
  expect(await height("price")).toBe(640);
});

test("the 12-column grid collapses to 6 columns under 980px and 1 under 640px", async ({ page }) => {
  const grid = page.locator('[data-page="home"] > .grid');
  const fullWidth = async () => {
    const [box, left, right] = await Promise.all([grid.boundingBox(), overview(page).boundingBox(), page.locator(".home-main").boundingBox()]);
    return Math.round(left!.width) === Math.round(box!.width) && Math.round(right!.width) === Math.round(box!.width) && right!.y > left!.y;
  };
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=completed");
  await expect(grid).toBeVisible();
  expect(await gridColumns(grid)).toBe(12);
  expect(await fullWidth()).toBe(false);
  await page.setViewportSize({ width: 979, height: 900 });
  expect(await gridColumns(grid)).toBe(6);
  // Between 640 and 980px every panel takes the full row.
  expect(await fullWidth()).toBe(true);
  await page.setViewportSize({ width: 800, height: 900 });
  expect(await gridColumns(grid)).toBe(6);
  expect(await fullWidth()).toBe(true);
  await page.setViewportSize({ width: 639, height: 900 });
  expect(await gridColumns(grid)).toBe(1);
  expect(await fullWidth()).toBe(true);
  await page.setViewportSize({ width: 980, height: 900 });
  expect(await gridColumns(grid)).toBe(12);
});

test("the trade detail opens on the day's trade with 一般, 停損 and 委託 tabs; a recent trade row selects it inline", async ({ page }) => {
  await page.goto("/?scenario=completed");
  const detail = page.locator('[data-section="trade-detail"]');
  const recent = page.locator('[data-section="trades"]');
  await expect(recent.getByRole("link", { name: "全部 →" })).toHaveAttribute("href", "#/trades");
  // The day's trade is the default: its row is the teal one and the detail shows it.
  await expect(recent.locator("tbody tr").first()).toHaveAttribute("aria-selected", "true");
  await expect(detail.getByRole("tab")).toHaveText(["一般", "停損", "委託 [2]"]);
  await expect(detail.getByRole("tab", { name: "一般" })).toHaveAttribute("aria-selected", "true");
  await expect(detail.locator(".fact", { hasText: "扣費後淨損益" }).locator(".pnl-tag.pnl-up")).toHaveText("+2,320 TWD");
  await expect(detail.locator(".fact", { hasText: "點數（扣費前）" })).toContainText("+240 點");
  // 停損: flat after the exit, so the distance is — with its reason, and the exit reason is named.
  await detail.getByRole("tab", { name: "停損" }).click();
  await expect(detail.locator(".fact", { hasText: "目前距停損" })).toContainText("—");
  await expect(detail.locator(".fact", { hasText: "目前距停損" })).toContainText("只在持倉中");
  await expect(detail.locator(".fact", { hasText: "出場原因" })).toContainText("收盤平倉");
  // Arrow keys move between tabs.
  await detail.getByRole("tab", { name: "停損" }).press("ArrowRight");
  await expect(detail.getByRole("tab", { name: "委託 [2]" })).toBeFocused();
  await expect(detail.getByRole("tab", { name: "委託 [2]" })).toHaveAttribute("aria-selected", "true");
  await expect(detail.locator("tbody tr")).toHaveCount(2);
  // On a wide screen a click selects the row inline; no dialog opens.
  await recent.locator("tbody tr").first().click();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // Holding the multi-day position, without a trade today: the detail is the open position.
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-section="position-detail"] tbody tr')).toHaveCount(1);
  await expect(detail).toContainText("尚未平倉");
  await detail.getByRole("tab", { name: "停損" }).click();
  await expect(detail.locator(".fact", { hasText: "目前距停損" })).toContainText("368 點");
  await expect(detail.locator(".fact", { hasText: "停損價" })).toContainText("44,868");
  await expect(recent).toContainText("今日沒有交易紀錄");
});

test("phones stack 總覽, the chart, the position card and the last three trades; a trade opens its detail as a dialog", async ({ page }) => {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    const [trade] = day.trades.trades;
    day.trades.trades = Array.from({ length: 6 }, (_, index) => ({ ...trade, id: trade.id + "-" + index }));
    await route.fulfill({ response, json: day });
  });
  await page.goto("/?scenario=completed");
  const rows = page.locator('[data-section="trades"] tbody tr');
  const shown = () => rows.evaluateAll(elements => elements.filter(element => getComputedStyle(element).display !== "none").length);
  // Wide screens list five, with the rest one link away.
  await expect(rows).toHaveCount(5);
  expect(await shown()).toBe(5);
  await expect(page.locator('[data-section="trades"]')).toContainText("共 6 筆");

  await page.setViewportSize({ width: 390, height: 844 });
  expect(await shown()).toBe(3);
  await expect(page.locator('[data-section="trade-detail"]')).toBeHidden();
  const tops = await Promise.all([overview(page), page.locator('[data-section="price"]'), page.locator('[data-section="position-detail"]'), page.locator('[data-section="trades"]')]
    .map(async locator => (await locator.boundingBox())!.y));
  expect([...tops].sort((a, b) => a - b)).toEqual(tops);
  expect(await page.locator('[data-chart="session-price"]').evaluate(element => element.getBoundingClientRect().height)).toBe(360);
  // Natural heights: nothing scrolls inside 總覽.
  expect(await overview(page).locator(".panel-body").evaluate(element => element.scrollHeight <= element.clientHeight)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

  // A trade card opens the same detail as a dialog; Escape closes it.
  await rows.nth(1).click();
  const dialog = page.getByRole("dialog", { name: "交易明細" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("tab")).toHaveText(["一般", "停損", "委託 [2]"]);
  await expect(dialog.locator(".fact", { hasText: "扣費後淨損益" })).toContainText("+2,320 TWD");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(rows.nth(1)).toHaveAttribute("aria-selected", "true");
  // The position card's 明細 opens it as well.
  await page.locator('[data-section="position-detail"]').getByRole("button", { name: "明細 ›" }).click();
  await expect(dialog).toBeVisible();
  await dialog.getByRole("button", { name: "關閉交易明細" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("the 交易日 tab lists the recorded days with P&L tags; the selected day is teal and a click switches the page", async ({ page }) => {
  await page.goto("/?scenario=completed#/day/2026-08-20");
  await openOverviewTab(page, "交易日");
  const list = page.getByRole("list", { name: "有紀錄的交易日" });
  const selected = list.locator('[aria-current="true"]');
  await expect(selected).toHaveCount(1);
  await expect(selected).toContainText("08/20 週四");
  await expect(selected.locator(".pnl-tag")).toHaveText("+170 TWD");
  expect(await selected.evaluate(element => getComputedStyle(element).backgroundColor)).toBe(await resolvedColor(page, "--selected"));
  // Newest first; weekends and the 2026-07-10 typhoon closure are not recorded days.
  await expect(list.getByRole("link").first()).toContainText("08/26");
  await expect(list).not.toContainText("週六");
  await expect(list).not.toContainText("週日");
  await expect(list.getByRole("link", { name: /07\/10/ })).toHaveCount(0);
  // A losing day keeps its minus sign in the loss colour.
  const loss = list.getByRole("link", { name: /08\/13/ }).locator(".pnl-tag");
  await expect(loss).toHaveText(/^[-−]4,060 TWD$/);
  await expect(loss).toHaveClass(/pnl-down/);
  // A click switches the whole page; the tab stays open on the new day.
  await list.getByRole("link", { name: /08\/19/ }).click();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/day/2026-08-19");
  await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · 08/19");
  await expect(list.locator('[aria-current="true"]')).toContainText("08/19");
  await expect(overview(page).getByRole("tab", { name: "交易日" })).toHaveAttribute("aria-selected", "true");
  // Today's row returns to the home route.
  await list.getByRole("link").first().click();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/");
  await expect(overview(page).getByRole("tab", { name: "今日" })).toBeVisible();
});

test("the 風險 tab keeps only the system-level limits; 一般 names the strategy, contract, Paper period and sources", async ({ page }) => {
  await page.goto("/?scenario=holding");
  await openOverviewTab(page, "風險");
  const risk = overview(page).locator('[data-section="risk"]');
  await expect(risk.locator("dt")).toHaveText(["口數上限", "當日損失", "收盤歸零", "券商連線"]);
  // Unknown stays grey and says so; it is not shown as armed.
  await expect(risk.locator("div", { hasText: "收盤歸零" }).locator("dd")).toHaveText("尚未確認");
  await openOverviewTab(page, "一般");
  const general = overview(page).getByRole("tabpanel");
  for (const name of ["策略版本", "合約", "Paper 期間", "資料來源", "Runtime 在線"]) await expect(general.locator("dt", { hasText: name })).toHaveCount(1);
  await expect(general.locator(".fact", { hasText: "合約" })).toContainText("TMF202609");
  await expect(general.locator(".fact", { hasText: "Paper 期間" })).toContainText("2026-07-06 至 2026-08-26");
  await expect(general.locator(".fact", { hasText: "Runtime 在線" })).toContainText("UNKNOWN");
});

test.describe("on a touch screen", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 844 } });
  test("long explanations open from ⓘ by tap and keyboard, while UNKNOWN, — and the evidence line stay visible", async ({ page }) => {
    await page.goto("/?scenario=holding");
    const pnl = page.locator('[data-section="pnl"]');
    await expect(pnl.locator(".pnl-tag")).toHaveText("—");
    await expect(pnl.locator(".pnl-evidence")).toBeVisible();
    await expect(page.locator('[data-section="system"]')).toContainText("UNKNOWN");
    const info = pnl.getByRole("button", { name: "說明：今日淨損益" });
    await expect(info).toHaveAttribute("aria-expanded", "false");
    await expect(pnl).not.toContainText("缺任何一項就不估算");
    await info.tap();
    await expect(info).toHaveAttribute("aria-expanded", "true");
    await expect(pnl.locator(".info-text")).toContainText("缺任何一項就不估算");
    await info.tap();
    await expect(info).toHaveAttribute("aria-expanded", "false");
    // Keyboard: Enter opens, Escape closes.
    await info.focus();
    await page.keyboard.press("Enter");
    await expect(info).toHaveAttribute("aria-expanded", "true");
    await page.keyboard.press("Escape");
    await expect(info).toHaveAttribute("aria-expanded", "false");
    await expect(pnl.locator(".info-text")).toHaveCount(0);
  });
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
  await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · 08/26");

  await openSettings(page);
  await page.getByLabel("UTC", { exact: true }).check();
  await expect(page.getByTestId("zone-sample")).toContainText("UTC");
  await navLink(page, "交易").click();
  await expect(position).toContainText("2026/08/26 01:04 核對");
  await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · 08/26");
  await openOverviewTab(page, "交易日");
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
  for (const [route, name] of [["", "session-price"], ["#/performance", "cumulative-pnl"]]) {
    await page.goto("/?scenario=holding" + route);
    const chart = page.locator(`[data-chart="${name}"]`);
    await expect(chart).toHaveAttribute("role", "img");
    await expect(chart).toHaveAttribute("aria-label", /.+/);
    await expect(chart.locator("canvas").first()).toBeVisible();
    // The old hand-drawn SVG charts are gone.
    await expect(page.locator("svg[role=img]")).toHaveCount(0);
  }
  // The label names the last reliable value and how many later days are unknown, not "latest".
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveAttribute("aria-label", /最近可靠值 \+11,610 TWD，其後 1 日無可靠資料/);
  // The multi-day position was entered on 2026-08-21, so today's chart has no entry fill.
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /最近價格 45,236，停損 44,868，券商回報未實現最近 \+[\d,]+ TWD$/);
  await page.goto("/?scenario=completed");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /決策訊號 進場多單（08:4\d）.*進場 45,000（08:47）.*出場 45,240（13:43） \+240 點/);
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
  expect(option.series.map(series => series.name)).toEqual(["累計已實現淨損益"]);
  expect(option.series[0].connectNulls).toBe(false);
  for (const index of unknown) {
    expect(option.series[0].data[index]).toBeNull();
    expect(option.tooltip.formatter([{ dataIndex: index }])).toContain("— (無可靠資料)");
  }
});

// A synthetic session for the price chart option: marks every minute with a missed
// poll, a long entry signal, fills, a stop and broker-reported P&L.
const taipei = (clock: string) => `2026-08-26T${clock}:00+08:00`;
const order = (effect: "entry" | "exit", side: string, clock: string, price: number): SessionOrderView => ({
  client_order_id: "test-" + effect, effect, side, quantity: 1, price_type: "MKT", limit_price_twd: null, status: "filled",
  submitted_at: taipei(clock), confirmed_at: taipei(clock), fill_price_twd: price, exit_reason: null,
});
function sessionInput(overrides: Partial<SessionPriceInput> = {}): SessionPriceInput {
  const marks: Array<[string, number, number | null]> = [
    ["08:47", 44800, 0], ["08:48", 44810, 50], ["08:49", 44790, -50], ["08:50", 44830, null],
    // 08:51-08:54 were not polled: a four-minute silence.
    ["08:55", 44900, 500], ["08:56", 45040, 1200],
  ];
  return {
    points: marks.map(([clock, price, pnl]) => ({ at: taipei(clock), price_twd: price, unrealized_pnl_twd: pnl })),
    stopPrice: 44608,
    holdingSince: taipei("08:47"),
    contracts: 0,
    orders: [order("entry", "Buy", "08:47", 44800), order("exit", "Sell", "08:56", 45040)],
    decision: { action: "enter", side: "buy", at: taipei("08:46"), source: "test" },
    trades: [],
    ...overrides,
  };
}
type SeriesForTest = {
  id: string; name?: string; type: string; xAxisIndex?: number; connectNulls?: boolean; symbol?: string; data: unknown[];
  itemStyle?: { color?: string }; lineStyle?: { color?: string; type?: string }; endLabel?: { show?: boolean; formatter?: string };
  markArea?: { data: Array<Array<{ xAxis: number; name?: string }>> };
};
type OptionForTest = {
  xAxis: Array<{ type: string; position?: string; gridIndex?: number }>;
  yAxis: Array<{ position: string; minInterval: number; splitLine: { lineStyle: { type: string } }; axisLabel: { formatter: (value: number) => string } }>;
  grid: unknown[];
  tooltip: { trigger: string; renderMode: string; axisPointer: { type: string } };
  axisPointer: { link: unknown };
  legend: { type: string; top: number; right: number; data: Array<string | { name: string }> };
  dataZoom: Array<{ type: string; xAxisIndex: number[]; zoomOnMouseWheel?: boolean }>;
  series: SeriesForTest[];
};
const seriesById = (option: OptionForTest, id: string) => option.series.find(series => series.id === id);
const pointsOf = (series: SeriesForTest | undefined) => (series?.data ?? []).map(item => (Array.isArray(item) ? item : (item as { value: [number, number | null] }).value) as [number, number | null]);

test("the session price option has FreqUI's frame: top time axis, right integer axis, crosshair, zoom, legend", () => {
  const palette = readPaletteForTest();
  const option = sessionPriceOption(sessionChartModel(sessionInput()), palette) as unknown as OptionForTest;
  // Main chart and the P&L sub-chart share one time axis: two grids, the top axis labelled.
  expect(option.grid).toHaveLength(2);
  expect(option.xAxis.map(axis => [axis.type, axis.position ?? "bottom"])).toEqual([["time", "top"], ["time", "bottom"]]);
  expect(option.axisPointer.link).toEqual([{ xAxisIndex: "all" }]);
  for (const axis of option.yAxis) {
    expect(axis.position).toBe("right");
    expect(axis.minInterval).toBe(1);
    expect(axis.splitLine.lineStyle.type).toBe("solid");
  }
  expect(option.yAxis[0].axisLabel.formatter(44850)).toBe("44,850");
  expect(option.tooltip).toMatchObject({ trigger: "axis", renderMode: "richText", axisPointer: { type: "cross" } });
  expect(option.dataZoom.map(zoom => zoom.type)).toEqual(["inside", "slider"]);
  expect(option.dataZoom[0]).toMatchObject({ zoomOnMouseWheel: true, xAxisIndex: [0, 1] });
  expect(option.dataZoom[1].xAxisIndex).toEqual([0, 1]);
  expect(option.legend).toMatchObject({ type: "plain", top: 6, right: 12 });
  expect(option.legend.data.map(item => (typeof item === "string" ? item : item.name))).toEqual(["價格", "決策訊號", "成交（多單）", "停損", "持倉期間", "券商回報未實現"]);
});

test("the session price option marks signals, fills, stop, holding and sessions, and breaks the line at missed polls", () => {
  const palette = readPaletteForTest();
  const model = sessionChartModel(sessionInput());
  const option = sessionPriceOption(model, palette) as unknown as OptionForTest;

  // A four-minute silence is a break, not a straight connection; 60-second steps stay joined.
  const price = seriesById(option, "price")!;
  expect(price.connectNulls).toBe(false);
  const values = pointsOf(price).map(([, value]) => value);
  expect(values).toEqual([44800, 44810, 44790, 44830, null, 44900, 45040]);

  // The decision signal: a teal ▲ at the decision time (a long entry).
  const signals = seriesById(option, "signals")!;
  expect(signals).toMatchObject({ type: "scatter", symbol: "triangle", itemStyle: { color: palette.accent } });
  expect(signals.data).toEqual([expect.objectContaining({ value: [Date.parse(taipei("08:46")), 44800], symbolRotate: 0 })]);

  // Fills are blue pins for a long trade; the exit carries its points with the sign, in the profit colour.
  const fills = seriesById(option, "fills-long")!;
  expect(fills).toMatchObject({ symbol: "pin", itemStyle: { color: palette.fillLong } });
  const [entry, exit] = fills.data as Array<{ value: [number, number]; label: { show: boolean; formatter?: string; color?: string } }>;
  expect(entry.value).toEqual([Date.parse(taipei("08:47")), 44800]);
  expect(entry.label.show).toBe(false);
  expect(exit.value).toEqual([Date.parse(taipei("08:56")), 45040]);
  expect(exit.label).toMatchObject({ show: true, formatter: "+240 點", color: palette.pnlUp });

  // The stop: an amber solid line from the entry to the exit that closed the position, labelled with its price.
  const stop = seriesById(option, "stop")!;
  expect(stop.lineStyle).toMatchObject({ color: palette.warn, type: "solid" });
  expect(stop.endLabel).toMatchObject({ show: true, formatter: "停損 44,608" });
  const stopPoints = pointsOf(stop);
  expect(stopPoints[0]).toEqual([Date.parse(taipei("08:47")), 44608]);
  expect(stopPoints[stopPoints.length - 1]).toEqual([Date.parse(taipei("08:56")), 44608]);

  // Holding period and the day session are shaded behind the line.
  expect(seriesById(option, "holding")!.markArea!.data).toEqual([[{ xAxis: Date.parse(taipei("08:47")) }, { xAxis: Date.parse(taipei("08:56")) }]]);
  const bands = seriesById(option, "sessions")!.markArea!.data;
  expect(bands.map(([from]) => from.name)).toEqual(["日盤"]);

  // Broker-reported unrealized P&L is a sub-chart on the second grid; an unreported mark stays blank.
  const up = seriesById(option, "pnl-up")!;
  const down = seriesById(option, "pnl-down")!;
  expect([up.xAxisIndex, down.xAxisIndex]).toEqual([1, 1]);
  expect([up.lineStyle?.color, down.lineStyle?.color]).toEqual([palette.pnlUp, palette.pnlDown]);
  const at0850 = Date.parse(taipei("08:50"));
  expect(pointsOf(up).find(([at]) => at === at0850)?.[1]).toBeNull();
  expect(pointsOf(down).find(([at]) => at === at0850)?.[1]).toBeNull();

  // The grouped tooltip: price, stop, the signal and the fill, then the sub-chart; 0 is flagged as possibly unreported.
  const atEntry = sessionTooltip(model, Date.parse(taipei("08:47")));
  expect(atEntry).toContain("價格");
  expect(atEntry).toContain("停損");
  expect(atEntry).toContain("▲ 進場多單");
  expect(atEntry).toContain("進場多單 44,800");
  expect(atEntry).toContain("0 可能是券商沒有回報");
  expect(sessionTooltip(model, Date.parse(taipei("08:50")))).toContain("券商沒有回報");
  expect(sessionTooltip(model, Date.parse(taipei("08:53")))).toContain("此時沒有價格紀錄");
  expect(sessionTooltip(model, Date.parse(taipei("08:56")))).toContain("+240 點");
});

test("a short trade gets a ▼ signal and purple pins, and an open position's stop runs to the end", () => {
  const palette = readPaletteForTest();
  const model = sessionChartModel(sessionInput({
    contracts: -1,
    stopPrice: 45100,
    orders: [order("entry", "Sell", "08:47", 44800)],
    decision: { action: "enter", side: "sell", at: taipei("08:46"), source: "test" },
  }));
  const option = sessionPriceOption(model, palette) as unknown as OptionForTest;
  expect(seriesById(option, "signals")!.data).toEqual([expect.objectContaining({ symbolRotate: 180 })]);
  expect(seriesById(option, "fills-short")).toMatchObject({ name: "成交（空單）", symbol: "pin", itemStyle: { color: palette.fillShort } });
  expect(seriesById(option, "fills-long")).toBeUndefined();
  expect(model.stop).toEqual({ price: 45100, from: Date.parse(taipei("08:47")), to: model.end });
  // A loss on a short shows its minus sign in the loss colour.
  const closed = sessionPriceOption(sessionChartModel(sessionInput({
    orders: [order("entry", "Sell", "08:47", 44800), order("exit", "Buy", "08:56", 45040)],
    decision: null,
  })), palette) as unknown as OptionForTest;
  const exit = (seriesById(closed, "fills-short")!.data as Array<{ label: { formatter?: string; color?: string } }>)[1];
  expect(exit.label.formatter).toMatch(/^[-−]240 點$/);
  expect(exit.label.color).toBe(palette.pnlDown);
});

test("the price chart pane has the toolbar line, the sub-chart note, and one line on a day without marks", async ({ page }) => {
  await page.goto("/?scenario=completed");
  const toolbar = page.getByTestId("price-toolbar");
  await expect(toolbar).toHaveText("策略 1.0.0｜TMF202609｜60 秒價格 · 決策訊號 1 · 成交 2");
  await expect(page.locator('[data-chart="session-price"] canvas').first()).toBeVisible();
  await expect(page.locator('[data-section="price"] .chart-note')).toContainText("0 可能代表券商沒有回報");

  // A cash day keeps the toolbar and says so in one line; no chart, no fake line.
  await page.goto("/?scenario=cash");
  await expect(page.getByTestId("price-toolbar")).toContainText("決策訊號 0 · 成交 0");
  await expect(page.getByTestId("price-empty")).toHaveText("今日沒有持倉期間的價格紀錄");
  await expect(page.locator('[data-chart="session-price"]')).toHaveCount(0);
});

test("wheel zoom on the price chart survives a manual refresh", async ({ page }) => {
  await page.goto("/?scenario=holding");
  const chart = page.locator('[data-chart="session-price"]');
  await expect(chart.locator("canvas").first()).toBeVisible();
  await chart.scrollIntoViewIfNeeded();
  const box = (await chart.boundingBox())!;
  // Pixels of the chart canvas, kept in the page; differing() counts pixels that changed.
  const capture = () => chart.locator("canvas").first().evaluate(element => {
    const canvas = element as HTMLCanvasElement;
    const store = window as unknown as { __frames?: Uint8ClampedArray[] };
    store.__frames = [...(store.__frames ?? []), canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data];
    return store.__frames.length - 1;
  });
  const differing = (left: number, right: number) => page.evaluate(([a, b]) => {
    const frames = (window as unknown as { __frames: Uint8ClampedArray[] }).__frames;
    let count = 0;
    for (let index = 0; index < frames[a].length; index += 4) if (frames[a][index] !== frames[b][index] || frames[a][index + 1] !== frames[b][index + 1] || frames[a][index + 2] !== frames[b][index + 2]) count++;
    return count;
  }, [left, right]);
  // The pointer leaves the canvas before each capture so no crosshair or tooltip is drawn.
  const away = async () => { await page.mouse.move(box.x + box.width / 2, 1); await page.waitForTimeout(200); };
  await away();
  const full = await capture();
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
  for (let step = 0; step < 6; step++) await page.mouse.wheel(0, -200);
  await away();
  const zoomed = await capture();
  const zoomChange = await differing(full, zoomed);
  expect(zoomChange).toBeGreaterThan(10_000);
  const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === "/api/history/day");
  await page.locator("#refresh").click();
  await refreshed;
  await page.waitForTimeout(500);
  await away();
  // The refreshed chart redraws the same window (a few anti-aliased pixels may differ), not the full day.
  expect(await differing(zoomed, await capture())).toBeLessThan(zoomChange / 100);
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
  await expect(page.locator('[data-metric="position"] .status-value')).toHaveText("未確認");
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
  await navLink(page, "交易紀錄").click();
  const trades = page.locator("#page-trades");
  await trades.getByRole("button", { name: "說明：已平倉交易" }).click();
  await expect(trades.locator(".panel-info")).toContainText("完整交易與部分觀察分開標示");
});

test("panels carry a centred title bar and fixed 50px-unit heights on wide screens only", async ({ page }) => {
  await page.goto("/?scenario=holding");
  const position = page.locator('[data-section="position-detail"]');
  const bar = position.locator(".panel-bar");
  await expect(bar).toContainText("目前部位");
  const barHeight = await bar.evaluate(element => element.getBoundingClientRect().height);
  expect(barHeight).toBeGreaterThanOrEqual(28);
  expect(barHeight).toBeLessThanOrEqual(34);
  expect(await position.evaluate(element => element.getBoundingClientRect().height % 50)).toBe(0);
  expect(await page.evaluate(() => getComputedStyle(document.body).fontSize)).toBe("14px");
  expect(await page.evaluate(() => getComputedStyle(document.body).fontVariantNumeric)).toBe("tabular-nums");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await position.evaluate(element => getComputedStyle(element).height)).not.toBe("250px");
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
