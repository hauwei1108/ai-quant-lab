import type { Page } from "@playwright/test";
import type { StatusCommand, StatusResponse } from "../src/types";
import { boxOf, expect, openSettings, pill, section, test } from "./support";

// The Runtime status of the shell's /api/status read: the pill's fixed short form and
// its InfoTip, the AQ menu, the 一般 rows' source, and the Settings Runtime 狀態 card.
// It never claims the Runtime or the host is online.

const databaseSentence = "無法讀取 Runtime 資料庫；這不代表 Paper 已停止或仍在執行";

// The scenario's own clock, so a command of the preview day reads as today's.
const holdingNow = new Date("2026-08-26T12:36:30+08:00");

async function editStatus(page: Page, edit: (status: StatusResponse) => void) {
  await page.route("**/api/status", async route => {
    const response = await route.fetch();
    const status = await response.json() as StatusResponse;
    edit(status);
    await route.fulfill({ response, json: status });
  });
}

const runtimeInfo = (page: Page) => page.locator(".runtime-info .info-button");

test("at 1440px the pill names today's newest Portfolio command by its time, and its InfoTip opens by keyboard", async ({ page }) => {
  await page.clock.setFixedTime(holdingNow);
  await page.goto("/?scenario=holding");
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(pill(page).locator(".pill-runtime")).toHaveText(/^Runtime \d{2}:\d{2} 完成$/);
  await expect(pill(page).locator(".pill-runtime")).toHaveText("Runtime 12:35 完成");
  // No light and no "online" for the Runtime part.
  await expect(pill(page).locator(".status-light")).toHaveCount(1);
  await expect(pill(page)).not.toContainText("在線");
  const info = runtimeInfo(page);
  await expect(info).toBeVisible();
  await info.focus();
  await page.keyboard.press("Enter");
  await expect(info).toHaveAttribute("aria-expanded", "true");
  const text = page.locator(".runtime-info .info-text");
  await expect(text).toContainText("指令紀錄可能不完整");
  await expect(text).toContainText("主機是否在線 UNKNOWN");
  await page.keyboard.press("Escape");
  await expect(text).toHaveCount(0);
});

test("at 1366px a past-date command keeps the fixed short form, and the page's state keeps its full width", async ({ page }) => {
  await page.setViewportSize({ width: 1366, height: 800 });
  await editStatus(page, status => {
    for (const item of status.commands.items) {
      item.trading_date = "2026-08-25";
      for (const key of ["last_started_at", "last_terminal_at"] as const) {
        if (item[key]) item[key] = new Date(Date.parse(item[key]!) - 86_400_000).toISOString();
      }
    }
  });
  await page.goto("/?scenario=holding");
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(pill(page).locator(".pill-runtime")).toHaveText(/^Runtime 08\/25 完成$/);
  await expect(pill(page).locator(".pill-label")).toHaveText("持倉中");
  expect(await pill(page).locator(".pill-label").evaluate(element => element.clientWidth === element.scrollWidth)).toBe(true);
  expect(Math.round((await boxOf(page.locator(".navbar"))).height)).toBe(50);
});

test("at 1280px the Runtime part leaves the pill; the menu names the command and that the host is UNKNOWN", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.goto("/?scenario=holding");
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(pill(page).locator(".pill-runtime")).toBeHidden();
  await expect(runtimeInfo(page)).toBeHidden();
  await page.locator("#account-menu-button").click();
  const menu = page.locator("#account-menu");
  await expect(menu).toContainText(/最近指令 盤中風控輪詢 完成 · /);
  await expect(menu).toContainText("主機是否在線：UNKNOWN（Dashboard 無法探測主機）");
  await expect(menu).not.toContainText("在線：正常");
});

test("today's failed Portfolio command wins over a later success", async ({ page }) => {
  await page.goto("/?scenario=degraded");
  await expect(pill(page).locator(".pill-runtime")).toHaveText(/^Runtime \S+ 失敗$/);
  await expect(pill(page).locator(".pill-runtime")).not.toContainText("完成");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.locator("#account-menu-button").click();
  await expect(page.locator("#account-menu")).toContainText(/今日 每日選擇開倉流程 失敗 · /);
});

test("a stopped service: the commands are unreadable, and every read failure says the Runtime database is unreadable, never 0 or flat", async ({ page }) => {
  await page.goto("/?scenario=stopped");
  await expect(pill(page).locator(".pill-runtime")).toHaveText("Runtime 指令紀錄無法讀取");
  const home = page.locator("#page-home");
  await expect(home.getByRole("alert")).toContainText("目前無法讀取資料");
  await expect(home.getByRole("alert")).toContainText(databaseSentence);
  await expect(home.locator(".status-pending")).toContainText(databaseSentence);
  for (const text of ["空手", "0 口", "0 TWD"]) await expect(home).not.toContainText(text);

  await page.goto("/?scenario=stopped#/performance");
  const performance = page.locator("#page-performance");
  await expect(performance.getByRole("alert")).toContainText(databaseSentence);
  for (const text of ["空手", "0 TWD"]) await expect(performance).not.toContainText(text);

  await openSettings(page);
  const sources = section(page, "runtime-status").locator(".fact", { has: page.locator("dt", { hasText: "資料來源" }) });
  await expect(sources.locator(".fact-value")).toContainText("Runtime DB 無法讀取");
  await expect(sources.locator(".fact-note")).toHaveText(databaseSentence);
  await expect(section(page, "runtime-status")).toContainText("指令紀錄無法讀取");
  await expect(section(page, "runtime-status")).toContainText("告警無法讀取");
});

test("commands served from the cache while the Runtime database is unreadable say they may not be current", async ({ page }) => {
  await page.goto("/?scenario=stopped-cache");
  await expect(pill(page).locator(".pill-runtime")).toHaveText(/^Runtime \S+ 完成$/);
  await runtimeInfo(page).click();
  await expect(page.locator(".runtime-info .info-text")).toContainText("指令紀錄來自快取，可能不是最新");
  await page.setViewportSize({ width: 1280, height: 800 });
  await page.locator("#account-menu-button").click();
  await expect(page.locator("#account-menu")).toContainText("指令紀錄來自快取，可能不是最新");
  await page.keyboard.press("Escape");
  await openSettings(page);
  await expect(section(page, "runtime-status").locator(".fact", { has: page.locator("dt", { hasText: "資料來源" }) }).locator(".fact-note"))
    .toHaveText(databaseSentence + "；指令紀錄來自快取，可能不是最新");
});

test("Settings at 1440px: the Runtime card beside the display card, with the read time, image digests, one UNKNOWN line, the commands and the alerts", async ({ page }) => {
  // A run of the session close started 3 minutes ago without its end; its previous run failed and ended earlier.
  await editStatus(page, status => {
    const started: StatusCommand = { ...status.commands.items[0], stage: "paper-portfolio.close-session", last_process_result: "started_without_terminal",
      last_started_at: "2026-08-26T10:27:00+08:00", last_terminal_at: "2026-08-25T13:45:01+08:00", started_sequence: 9080, terminal_sequence: 9046, last_outcome: "no_action", error_code: "action_failed", exit_code: 1 };
    status.commands.items.push(started);
  });
  await page.goto("/?scenario=degraded#/settings");
  const runtime = section(page, "runtime-status");
  const [display, box] = [await boxOf(section(page, "settings")), await boxOf(runtime)];
  expect(Math.abs(display.y - box.y)).toBeLessThan(1);
  expect(box.x).toBeGreaterThan(display.x + display.width);
  await expect(runtime.getByTestId("runtime-read")).toHaveText(/^伺服器狀態讀取 \d{2}:\d{2} · 每分鐘隨導覽列讀取$/);
  await expect(pill(page).locator(".pill-label")).toHaveText("伺服器狀態讀取成功");
  const fact = (name: string) => runtime.locator(".fact", { has: page.locator("dt", { hasText: new RegExp("^" + name + "$") }) });
  await expect(fact("Paper Release").locator(".fact-value")).toHaveText("tmf-portfolio-paper-preview");
  await expect(fact("Paper Release").locator(".fact-note")).toHaveText("canary · 已互相印證");
  await expect(fact("Paper image（綁定）").locator(".fact-value")).toHaveText("sha256:5e5e5e5e5e5e…");
  await expect(fact("Paper image（Worker 回報）").locator(".fact-value")).toHaveText("sha256:5e5e5e5e5e5e…");
  await expect(fact("Image 一致").locator(".fact-value")).toHaveText("一致");
  await expect(runtime.getByText("Dashboard 看不到（UNKNOWN）")).toHaveCount(1);
  await expect(fact("帳本")).toContainText("有待處理委託");
  await expect(page.locator('[data-page="settings"]')).not.toContainText("UI —");

  const commands = runtime.getByRole("table", { name: "指令紀錄" }).locator("tbody tr");
  await expect(commands).toHaveCount(3);
  await expect(commands.filter({ hasText: "paper-portfolio.open-daily" })).toContainText("失敗");
  await expect(commands.filter({ hasText: "paper-portfolio.open-daily" })).toContainText("action_failed");
  const unfinished = commands.filter({ hasText: "paper-portfolio.close-session" });
  await expect(unfinished.locator('td[data-label="結束"]')).toHaveText("—（未見結束）");
  await expect(unfinished.locator('td[data-label="錯誤碼"]')).toHaveText("—");
  await expect(unfinished).not.toContainText("13:45");
  await expect(unfinished).not.toContainText("action_failed");
  await expect(runtime).toContainText("指令紀錄可能不完整");

  const alerts = runtime.getByRole("list", { name: "最近告警" }).getByRole("listitem");
  await expect(alerts).toHaveCount(2);
  await expect(alerts.nth(0).locator(".status-badge")).toHaveClass(/status-warning/);
  await expect(alerts.nth(0)).toContainText("通知 已送達");
  await expect(alerts.nth(1).locator(".status-badge")).toHaveClass(/status-negative/);
  await expect(alerts.nth(1)).toContainText("通知 失敗");
  await expect(runtime).toContainText("共 2 筆");
  await expect(runtime.getByText("告警是否已處理：UNKNOWN（Dashboard 看不到處理紀錄）")).toHaveCount(1);
});

test("Settings after a failed /api/status read: the pill names the failure, and the card says the Runtime facts are unknown, not absent", async ({ page }) => {
  await page.route("**/api/status", route => route.fulfill({ status: 503, json: { error: "dashboard_unavailable" } }));
  await page.goto("/?scenario=holding#/settings");
  await expect(pill(page).locator(".pill-label")).toHaveText("伺服器狀態讀取失敗");
  const runtime = section(page, "runtime-status");
  await expect(runtime.getByTestId("runtime-read")).toHaveText("伺服器狀態讀取 — · 每分鐘隨導覽列讀取");
  await expect(runtime.locator(".panel-line")).toHaveText("伺服器狀態讀取失敗Release、image、帳本、指令與告警都未知，不是沒有。");
  await expect(runtime.locator(".runtime-facts")).toHaveCount(0);
  await expect(runtime.getByRole("table", { name: "指令紀錄" })).toHaveCount(0);
  for (const text of ["沒有指令紀錄", "共 0 筆", "一致"]) await expect(runtime).not.toContainText(text);
});

test("Settings ↻ reads /api/status again and nothing else; the tick reads no page data", async ({ page }) => {
  await page.clock.install();
  const statusReads: string[] = [];
  const pageReads: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path === "/api/status") statusReads.push(path);
    else if (path.startsWith("/api/")) pageReads.push(path);
  });
  await page.goto("/?scenario=holding#/settings");
  await expect(section(page, "runtime-status").getByTestId("runtime-read")).toHaveText(/^伺服器狀態讀取 \d{2}:\d{2}/);
  statusReads.length = 0;
  pageReads.length = 0;
  const refresh = page.locator("#refresh");
  await expect(refresh).toBeEnabled();
  const read = page.waitForResponse(response => new URL(response.url()).pathname === "/api/status");
  await refresh.click();
  await read;
  await page.waitForTimeout(300);
  expect(statusReads).toHaveLength(1);
  expect(pageReads).toEqual([]);
  statusReads.length = 0;
  await page.clock.fastForward(60_000);
  await expect.poll(() => statusReads.length).toBeGreaterThan(0);
  await page.waitForTimeout(300);
  expect(pageReads).toEqual([]);
});
