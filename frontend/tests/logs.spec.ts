import { boxOf, expect, navLink, noPageScroll, pill, resolvedColor, section, test, withoutFixtureBanner } from "./support";
import type { Page } from "@playwright/test";
import type { LogsResponse } from "../src/types";

// The Logs page over /api/logs: the newest 200 rows oldest first, 載入更早 pages down by
// before_sequence, the 交易日 filter is the #/logs/D route, and every caveat the server
// sends (dropped rows, the scan limit, hidden replay rows, invalid fields, details) is shown.

const statusFilter = (page: Page, name: string) => page.getByRole("group", { name: "狀態" }).getByRole("button", { name, exact: true });
const atNewest = (page: Page) => section(page, "logs").locator(".log-lines").evaluate(element => Math.abs(element.scrollTop + element.clientHeight - element.scrollHeight) < 2);

test("holding: the newest 200 rows oldest first in a frame ending at the window bottom; 載入更早 adds the older rows, which the tick keeps", async ({ page }) => {
  await page.clock.install();
  await page.setViewportSize({ width: 1440, height: 900 });
  const reads: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname.startsWith("/api/") && url.pathname !== "/api/status") reads.push(url.pathname + url.search);
  });
  await page.goto("/?scenario=holding#/logs");
  const frame = section(page, "logs");
  const lines = frame.locator(".log-line");
  await expect(lines).toHaveCount(200);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 200 列");
  expect([...new Set(reads)]).toEqual(["/api/logs?limit=200"]);
  // The drop caveat is the status notice's, once; the pill is a warning (the log is never complete).
  await expect(page.locator(".data-notice")).toContainText("寫入端在佇列滿時會丟棄紀錄，日誌可能不完整");
  await expect(pill(page)).toHaveClass(/tone-warn/);
  await expect(pill(page)).toContainText("最新紀錄");
  await withoutFixtureBanner(page);
  const frameBox = await boxOf(frame);
  expect(Math.round(frameBox.y + frameBox.height)).toBe(900 - 6);
  expect(await noPageScroll(page)).toBe(true);
  expect(await frame.locator(".log-lines").evaluate(element => getComputedStyle(element).fontFamily)).toMatch(/mono|Consolas/i);
  // Oldest first, scrolled to the newest: grey time, the state, then "component - stage · duration".
  await expect(lines.first()).toContainText("2026/07/");
  await expect(lines.last()).toHaveText(/^2026\/08\/26 08:46 成功 runtime - decision · 0 毫秒$/);
  expect(await atNewest(page)).toBe(true);
  expect(await lines.last().locator(".log-status").evaluate(element => getComputedStyle(element).color)).toBe(await resolvedColor(page, "--muted"));
  // A filter that matches nothing names only the loaded rows, never the whole period.
  await statusFilter(page, "略過").click();
  await expect(frame.locator(".log-empty")).toHaveText("已載入的 200 列中沒有略過紀錄；按「載入更早」查看更多");
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 200 列 · 篩選 0 列");
  await statusFilter(page, "全部").click();

  // 載入更早 reads the page below the oldest loaded row and joins it at the top.
  reads.length = 0;
  await frame.getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(lines).toHaveCount(400);
  expect(reads).toEqual(["/api/logs?limit=200&before_sequence=201"]);
  await expect(lines.first()).toContainText("2026/07/03");
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 400 列");
  expect(await atNewest(page)).toBe(true);
  // 失敗 keeps the three failures, in orange, with their codes.
  await statusFilter(page, "失敗").click();
  await expect(lines).toHaveCount(3);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 400 列 · 篩選 3 列");
  expect(await lines.first().locator(".log-status").evaluate(element => getComputedStyle(element).color)).toBe(await resolvedColor(page, "--bad"));
  await expect(lines.filter({ hasText: "daily_new_risk_blocked" })).toHaveText(/ 失敗 runtime - risk：已達當日新增風險限制 \(daily_new_risk_blocked\) · 0 毫秒$/);
  await statusFilter(page, "全部").click();
  // The second page ended on row 1, so only the next read can say the first row is reached.
  await frame.getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(frame.locator(".log-older")).toHaveText("已到最早紀錄");
  await expect(lines).toHaveCount(400);

  // The tick reads the newest page again and keeps the older pages joined to it.
  reads.length = 0;
  const ticked = page.waitForResponse(response => new URL(response.url()).pathname === "/api/logs");
  await page.clock.fastForward(60_000);
  await ticked;
  await expect(page.locator("#page-logs #notice")).toContainText("頁面讀取");
  expect([...new Set(reads)]).toEqual(["/api/logs?limit=200"]);
  await expect(lines).toHaveCount(400);
  await expect(frame.locator(".log-older")).toHaveText("已到最早紀錄");

  // ↻ and ⤓ sit outside the frame on the right; ↻ reads the newest page again.
  const reload = page.getByRole("button", { name: "重新讀取執行日誌" });
  expect((await boxOf(reload)).x).toBeGreaterThan(frameBox.x + frameBox.width);
  const reloaded = page.waitForResponse(response => new URL(response.url()).pathname === "/api/logs");
  await reload.click();
  await reloaded;
  await frame.locator(".log-lines").evaluate(element => { element.scrollTop = 0; });
  await page.getByRole("button", { name: "捲到最新紀錄" }).click();
  expect(await atNewest(page)).toBe(true);
});

test("a newest page read again keeps the older rows: one new row adds a line, more than a page of new rows starts over", async ({ page }) => {
  await page.clock.install();
  await page.setViewportSize({ width: 1440, height: 900 });
  // The newest page as if `added` rows were written after the preview's last one (400).
  let added = 0;
  await page.route("**/api/logs?*", async route => {
    if (new URL(route.request().url()).searchParams.has("before_sequence") || added === 0) return route.fallback();
    const response = await route.fetch();
    const body = await response.json() as LogsResponse;
    const fresh = Array.from({ length: added }, (_, index) => ({ ...body.rows[0], sequence: 400 + added - index, event_id: "preview-op-" + (400 + added - index) }));
    const rows = [...fresh, ...body.rows].slice(0, 200);
    await route.fulfill({ response, json: { ...body, source: { ...body.source, tail_sequence: 400 + added }, rows, next_before_sequence: rows[rows.length - 1].sequence } });
  });
  await page.goto("/?scenario=holding#/logs");
  const frame = section(page, "logs");
  const lines = frame.locator(".log-line");
  await expect(lines).toHaveCount(200);
  await frame.getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(lines).toHaveCount(400);
  const tick = async (rows: number) => {
    added = rows;
    const ticked = page.waitForResponse(response => new URL(response.url()).pathname === "/api/logs");
    await page.clock.fastForward(60_000);
    await ticked;
  };
  // One row in a minute: row 201 left the newest page but stays loaded from the page it replaced.
  await tick(1);
  await expect(lines).toHaveCount(401);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 401 列");
  // 201 rows since the last read leave a row in neither page: the older rows are dropped, and the count says why.
  await tick(202);
  await expect(lines).toHaveCount(200);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 200 列 · 有大量新紀錄，已重新從最新開始");
  await expect(frame.getByRole("button", { name: "載入更早 200 列 ↑" })).toBeVisible();
});

test("an older page the server could not read is no end: the rows below stay unknown and 載入更早 stays", async ({ page }) => {
  await page.route("**/api/logs?*", async route => {
    if (!new URL(route.request().url()).searchParams.has("before_sequence")) return route.fallback();
    const response = await route.fetch();
    const body = await response.json();
    await route.fulfill({ response, json: { ...body, source: { status: "unavailable", tail_sequence: null }, rows: [], next_before_sequence: null, mode_mismatch_rows: null, evidence_as_of: null } });
  });
  await page.goto("/?scenario=holding#/logs");
  const frame = section(page, "logs");
  const lines = frame.locator(".log-line");
  await expect(lines).toHaveCount(200);
  await frame.getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(frame.locator(".log-older")).toContainText("較早紀錄讀取失敗：更早的日誌未知，不是沒有");
  await expect(frame.locator(".log-older")).not.toContainText("已到最早紀錄");
  await expect(lines).toHaveCount(200);
  // A filter that matches nothing does not claim the first row is reached.
  await statusFilter(page, "略過").click();
  await expect(frame.locator(".log-empty")).toHaveText("已載入的 200 列中沒有略過紀錄；按「載入更早」查看更多");
  await statusFilter(page, "全部").click();
  // Readable again, the same 載入更早 reads the page below.
  await page.unroute("**/api/logs?*");
  await frame.getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(lines).toHaveCount(400);
  await expect(frame.locator(".log-older")).not.toContainText("讀取失敗");
});

test("the 交易日 filter is the #/logs/D route: it reads only that day from the newest row and 清除 returns to every day", async ({ page }) => {
  const reads: string[] = [];
  page.on("request", request => {
    const url = new URL(request.url());
    if (url.pathname === "/api/logs") reads.push(url.search);
  });
  await page.goto("/?scenario=holding#/logs");
  const lines = section(page, "logs").locator(".log-line");
  await expect(lines).toHaveCount(200);
  await section(page, "logs").getByRole("button", { name: "載入更早 200 列 ↑" }).click();
  await expect(lines).toHaveCount(400);
  reads.length = 0;
  await page.locator("#logs-date").fill("2026-08-25");
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/logs/2026-08-25");
  // A new day starts over from its newest page: the older pages of all days are gone.
  await expect(lines).toHaveCount(7);
  expect([...new Set(reads)]).toEqual(["?limit=200&trading_date=2026-08-25"]);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 7 列");
  await expect(section(page, "logs").locator(".log-older")).toHaveText("已到最早紀錄");
  // The cycle day's first row is the night session opened the evening before.
  await expect(lines.first()).toContainText("2026/08/24 14:35");
  await expect(navLink(page, "日誌")).toHaveAttribute("aria-current", "page");
  // 清除 reads every day again from the newest page: the older pages read before stay gone.
  await page.getByRole("button", { name: "清除", exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/logs");
  await expect(page.locator("#logs-date")).toHaveValue("");
  await expect(lines).toHaveCount(200);
  await expect(page.getByTestId("logs-count")).toHaveText("已載入 200 列");
  // Opened directly, the route presets the input.
  await page.goto("about:blank");
  await page.goto("/?scenario=holding#/logs/2026-08-25");
  await expect(page.locator("#logs-date")).toHaveValue("2026-08-25");
  await expect(lines).toHaveCount(7);
  // A malformed date is not a page.
  await page.goto("/?scenario=holding#/logs/2026-02-30");
  await expect(page.locator('[data-page="home"]')).toBeVisible();
});

test("degraded: the scan limit, hidden replay rows, an invalid row in amber, the details and the duration are shown as the server sent them", async ({ page }) => {
  await page.goto("/?scenario=degraded#/logs");
  const frame = section(page, "logs");
  const lines = frame.locator(".log-line");
  await expect(lines).toHaveCount(200);
  await expect(frame.locator(".log-banner")).toHaveText(["掃描達上限：可能還有更早的紀錄，請按「載入更早」", "已隱藏 3 列非 Paper（replay）紀錄"]);
  await expect(pill(page)).toHaveClass(/tone-warn/);
  // The newest row is the last line: its duration in seconds and its allowlisted details.
  const newest = lines.last();
  await expect(newest.locator(".log-message")).toHaveText("decision · 1.3 秒");
  await newest.getByText("細節", { exact: true }).click();
  await expect(newest.locator(".log-detail")).toHaveText("exit_code = 1");
  // The server nulled the invalid event id: the row is amber and names the field.
  const invalid = lines.nth(198);
  await expect(invalid).toHaveClass(/log-invalid/);
  await expect(invalid.locator(".log-invalid-note")).toHaveText("欄位無效：event_id");
  expect(await invalid.locator(".log-invalid-note").evaluate(element => getComputedStyle(element).color)).toBe(await resolvedColor(page, "--warn"));
  await statusFilter(page, "欄位無效").click();
  await expect(lines).toHaveCount(1);
  await statusFilter(page, "全部").click();
  // Details the server did not read or could not parse say so instead of showing nothing.
  await lines.nth(197).getByText("細節", { exact: true }).click();
  await expect(lines.nth(197).locator(".log-detail-note")).toHaveText("細節超過 16 KiB，未顯示");
  await lines.nth(196).getByText("細節", { exact: true }).click();
  await expect(lines.nth(196).locator(".log-detail-note")).toHaveText("細節不是有效 JSON");
  // A row without details has no expander.
  await expect(lines.nth(195).locator("details")).toHaveCount(0);
});

test("an unreadable or unconfigured log source shows no lines and says which", async ({ page }) => {
  for (const [scenario, status, text] of [["holding", "unavailable", "日誌來源無法讀取"], ["completed", "not_configured", "沒有設定日誌來源"]] as const) {
    await page.route("**/api/logs?*", async route => {
      const response = await route.fetch();
      const body = await response.json();
      await route.fulfill({ response, json: { ...body, source: { status, tail_sequence: null }, rows: [], next_before_sequence: null, mode_mismatch_rows: null, evidence_as_of: null } });
    });
    await page.goto(`/?scenario=${scenario}#/logs`);
    await expect(section(page, "logs").locator(".panel-line")).toHaveText(text);
    await expect(section(page, "logs").locator(".log-line")).toHaveCount(0);
    await page.unroute("**/api/logs?*");
  }
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("logs scroll inside a fixed frame that opens at the newest line, and words are not split", async ({ page }) => {
    await page.goto("/?scenario=holding#/logs");
    const lines = section(page, "logs").locator(".log-lines");
    await expect(lines.locator(".log-line")).toHaveCount(200);
    await withoutFixtureBanner(page);
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThan(1000);
    expect(await atNewest(page)).toBe(true);
    expect(await lines.evaluate(element => getComputedStyle(element.querySelector(".log-line")!).wordBreak)).toBe("keep-all");
    // The frame ends above the bottom bar.
    const frame = await boxOf(section(page, "logs"));
    const bar = await boxOf(page.getByRole("navigation", { name: "Dashboard 主要頁面" }));
    expect(frame.y + frame.height).toBeLessThanOrEqual(bar.y);
  });
});
