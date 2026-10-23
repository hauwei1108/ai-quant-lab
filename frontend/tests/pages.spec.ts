import { boxOf, expect, navLink, noPageScroll, openSettings, resolvedColor, section, test, withoutFixtureBanner } from "./support";

// The other routes (proposal section 3): fixed 12/6/1-column layouts, FreqUI panels,
// and the charts' labels and theme.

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

test("ECharts charts expose a label and a name for assistive technology and tests", async ({ page }) => {
  for (const [route, name] of [["", "session-price"], ["#/performance", "cumulative-pnl"], ["#/performance", "pnl-trend"], ["#/performance", "model-equity"],
    ["#/performance", "pnl-distribution"], ["#/performance", "trade-scatter"]]) {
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
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveAttribute("aria-label", /^每日淨損益，共 37 個期間：已確認 36、部分 0、未知 0/);
  // The multi-day position was entered on 2026-08-21, so today's chart has no entry fill.
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /最近價格 45,236，停損 44,868，券商回報未實現最近 \+[\d,]+ TWD$/);
  await page.goto("/?scenario=completed");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /決策訊號 進場多單（08:4\d）.*進場 45,000（08:47）.*出場 45,240（13:43） \+240 點/);
  // The multi-day trade's exit on 08/25 takes its gross points from the 08/21 entry (+412, a profit).
  await page.goto("/?scenario=completed#/day/2026-08-25");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("aria-label", /出場 45,280（13:15） \+412 點/);
});

test("trades: 20 closed trades a page scrolling inside the frame; the detail beside them has 一般, 停損, 委託 [n] and the missing fields", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/trades");
  const list = section(page, "closed-trades");
  const detail = section(page, "trade-detail");
  await expect(list.locator("tbody tr")).toHaveCount(20);
  await expect(list.locator(".pager")).toContainText("第 1–20 筆，共 29 筆");
  // The rows scroll inside the frame (FreqUI), not the page.
  expect(await list.locator(".table-scroll").evaluate(element => getComputedStyle(element).overflowY)).toBe("auto");
  // 8 + 4 columns, both ending at the bottom of the window; the page itself does not scroll.
  await withoutFixtureBanner(page);
  const [left, right] = [await boxOf(list), await boxOf(detail)];
  expect(left.width / (left.width + right.width)).toBeCloseTo(0.67, 1);
  expect(Math.round(left.y + left.height)).toBe(900 - 6);
  expect(Math.round(right.y + right.height)).toBe(900 - 6);
  expect(await noPageScroll(page)).toBe(true);
  // The open multi-day position has no exit: its row says so instead of passing for a closed trade.
  await expect(list.locator(".panel-title h3")).toHaveText("交易紀錄");
  await expect(list.locator("tbody tr").first().locator('td[data-col="exit"]')).toHaveText("— 未記錄出場");
  // The newest (a partial record of the open multi-day position) is selected; its missing fields are listed.
  await expect(list.locator("tbody tr").first().locator(".row-select")).toHaveAttribute("aria-current", "true");
  await expect(detail.getByTestId("missing-fields")).toContainText("出場時間");
  await expect(detail.getByTestId("missing-fields")).toContainText("交易費用");
  // A stopped-out night trade: its exit reason comes from that day's session.
  await list.locator("tbody tr", { hasText: "2026/08/13" }).click();
  await expect(list.locator("tbody tr", { hasText: "2026/08/13" }).locator(".row-select")).toHaveAttribute("aria-current", "true");
  await expect(detail.locator(".panel-title")).toHaveText("交易明細 · 08/13");
  await expect(detail.getByRole("tab")).toHaveText(["一般", "停損", "委託 [2]"]);
  await expect(detail.locator(".fact", { hasText: "扣費後淨損益" }).locator(".pnl-tag.pnl-down")).toHaveText(/^[-−]4,060 TWD$/);
  // A Portfolio round trip knows its contract from the lot; the ledger does not keep the entry fill time.
  await expect(detail.getByTestId("missing-fields")).toHaveText("缺漏欄位：進場時間");
  await detail.getByRole("tab", { name: "停損" }).click();
  await expect(detail.locator(".fact", { hasText: "出場原因" })).toContainText("保護性停損");
  // A narrow frame shows the orders as cards.
  await detail.getByRole("tab", { name: "委託 [2]" }).click();
  expect(await detail.locator("tbody tr").first().locator("td").first().evaluate(element => getComputedStyle(element, "::before").content)).toBe('"階段"');
  await list.getByRole("button", { name: "下一頁" }).click();
  await expect(list.locator("tbody tr")).toHaveCount(9);
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("trades: an unread trading day leaves the stop and the orders unknown, not empty", async ({ page }) => {
  await page.route("**/api/history/day?*", route => route.fulfill({ status: 503, body: "{}" }));
  await page.goto("/?scenario=completed#/trades");
  const detail = section(page, "trade-detail");
  await expect(detail.getByRole("tab", { name: "委託 [—]" })).toBeVisible();
  await detail.getByRole("tab", { name: "停損" }).click();
  await expect(detail).toContainText("停損與委託未知，不是沒有");
});

test("strategies: the list on the left selects the rules, the Paper performance and the backtests on the right", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/strategies");
  const list = section(page, "strategy-list");
  const rows = list.getByRole("button");
  await expect(rows).toHaveCount(4);
  // Library strategies with their stage, then a version only the research ledger knows.
  await expect(rows.nth(0)).toContainText("Paper 觀察中");
  await expect(rows.nth(2)).toContainText("暫定 Paper 候選");
  await expect(rows.nth(3)).toContainText("只有研究紀錄");
  await expect(rows.nth(0)).toHaveAttribute("aria-current", "true");
  expect(await rows.nth(0).evaluate(element => getComputedStyle(element).backgroundColor)).toBe(await resolvedColor(page, "--selected"));
  // 3 | 9 columns; rules 5 and Paper performance 4 side by side, the backtests under both.
  const [left, rules, paper, research] = await Promise.all(["strategy-list", "strategy-rules", "strategy-paper", "strategy-research"].map(name => boxOf(name === "strategy-research" ? section(page, "research") : section(page, name))));
  expect(left.width / (left.width + research.width)).toBeCloseTo(0.25, 1);
  expect(rules.width / (rules.width + paper.width)).toBeCloseTo(5 / 9, 1);
  expect(Math.abs(rules.y - paper.y)).toBeLessThan(1);
  expect(research.y).toBeGreaterThan(rules.y + rules.height);
  await expect(section(page, "strategy-paper").locator(".fact", { hasText: "Paper 淨損益" }).locator(".pnl-tag")).toHaveText("+8,970 TWD");
  await expect(section(page, "research").locator("tbody tr")).toHaveCount(1);
  // The swing strategy has no complete trade: its ratios are —, not 0.
  await rows.nth(2).click();
  await expect(rows.nth(2)).toHaveAttribute("aria-current", "true");
  await expect(rows.nth(0)).not.toHaveAttribute("aria-current", /.*/);
  await expect(section(page, "strategy-paper").locator(".fact", { hasText: "勝率" })).toContainText("—");
  // A research-only version has no rules and no Paper record, and says so.
  await rows.nth(3).click();
  await expect(section(page, "strategy-rules")).toContainText("目前部署版本沒有這個策略的規則定義");
  await expect(section(page, "strategy-paper")).toContainText("這段期間沒有這個策略的 Paper 紀錄");
  await expect(section(page, "research").locator("tbody tr")).toHaveCount(1);
});

test("logs: one monospace frame ending at the bottom of the window, oldest first and scrolled to the newest; failures are orange", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/logs");
  const frame = section(page, "logs");
  const lines = frame.locator(".log-line");
  await expect(lines).toHaveCount(400);
  await expect(page.getByTestId("logs-count")).toHaveText("400 個事件");
  await withoutFixtureBanner(page);
  const frameBox = await boxOf(frame);
  expect(Math.round(frameBox.y + frameBox.height)).toBe(900 - 6);
  expect(await noPageScroll(page)).toBe(true);
  expect(await frame.locator(".log-lines").evaluate(element => getComputedStyle(element).fontFamily)).toMatch(/mono|Consolas/i);
  // Oldest first (the first trading date's night session opened on Friday 07/03), scrolled to the newest line.
  await expect(lines.first()).toContainText("2026/07/03");
  await expect(lines.last()).toContainText("2026/08/26");
  expect(await frame.locator(".log-lines").evaluate(element => Math.abs(element.scrollTop + element.clientHeight - element.scrollHeight) < 2)).toBe(true);
  // Grey time, the state, then "source - message".
  await expect(lines.last()).toHaveText(/^2026\/08\/26 \d{2}:\d{2} 成功 Runtime 證據 - .+/);
  const grey = await resolvedColor(page, "--muted");
  expect(await lines.last().locator(".log-status").evaluate(element => getComputedStyle(element).color)).toBe(grey);
  // 失敗 keeps the three failures, in orange, with their codes.
  await page.getByRole("group", { name: "狀態" }).getByRole("button", { name: "失敗" }).click();
  await expect(lines).toHaveCount(3);
  await expect(page.getByTestId("logs-count")).toHaveText("失敗 3 個 · 共 400 個事件");
  expect(await lines.first().locator(".log-status").evaluate(element => getComputedStyle(element).color)).toBe(await resolvedColor(page, "--bad"));
  await expect(lines.filter({ hasText: "daily_new_risk_blocked" })).toContainText("已達當日新增風險限制");
  await page.getByRole("group", { name: "狀態" }).getByRole("button", { name: "略過" }).click();
  await expect(frame).toContainText("這段期間沒有略過的流程事件");
  // ↻ and ⤓ sit outside the frame on the right; ↻ reads the events again.
  await page.getByRole("group", { name: "狀態" }).getByRole("button", { name: "全部" }).click();
  const reload = page.getByRole("button", { name: "重新讀取流程事件" });
  expect((await boxOf(reload)).x).toBeGreaterThan((await boxOf(frame)).x + (await boxOf(frame)).width);
  const reloaded = page.waitForResponse(response => new URL(response.url()).pathname === "/api/history/operations");
  await reload.click();
  await reloaded;
  await frame.locator(".log-lines").evaluate(element => { element.scrollTop = 0; });
  await page.getByRole("button", { name: "捲到最新事件" }).click();
  expect(await frame.locator(".log-lines").evaluate(element => Math.abs(element.scrollTop + element.clientHeight - element.scrollHeight) < 2)).toBe(true);
});

test("settings: the display card beside the Runtime status card, six columns each; one column under 980px", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=completed");
  await openSettings(page);
  const card = section(page, "settings");
  const runtime = section(page, "runtime-status");
  const [left, right] = [await boxOf(card), await boxOf(runtime)];
  const width = await page.evaluate(() => document.documentElement.clientWidth);
  expect(left.width / width).toBeCloseTo(0.5, 1);
  expect(Math.abs(left.width - right.width)).toBeLessThan(2);
  expect(Math.abs(left.y - right.y)).toBeLessThan(1);
  expect(right.x).toBeGreaterThan(left.x + left.width);
  for (const group of ["介面主題", "時間顯示時區"]) await expect(card.getByRole("group", { name: group })).toBeVisible();
  await expect(card).toContainText("獲利是紅色");
  await expect(page.locator('[data-page="settings"]')).not.toContainText("UI —");
  await page.setViewportSize({ width: 900, height: 900 });
  const [top, under] = [await boxOf(card), await boxOf(runtime)];
  expect(Math.abs(top.width - under.width)).toBeLessThan(2);
  expect(under.y).toBeGreaterThan(top.y + top.height);
});

test("trades: a multi-day trade's orders say which part of the session they are", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/trades");
  const list = section(page, "closed-trades");
  const detail = section(page, "trade-detail");
  // A night trade and a day trade on 08/20: each lists only the orders inside its own entry-to-exit window.
  await list.locator("tbody tr", { hasText: "fixture-strategy-night" }).filter({ hasText: "2026/08/20" }).click();
  await expect(detail.locator(".panel-title")).toHaveText("交易明細 · 08/20");
  await detail.getByRole("tab", { name: /^委託/ }).click();
  const orders = detail.locator("tbody tr");
  await expect(orders).not.toHaveCount(0);
  await expect(detail.locator(".orders-note")).toContainText("只列出這筆交易進出場時間內的委託");
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("logs scroll inside a fixed frame that opens at the newest line, and words are not split", async ({ page }) => {
    await page.goto("/?scenario=holding#/logs");
    const lines = section(page, "logs").locator(".log-lines");
    await expect(lines.locator(".log-line")).toHaveCount(400);
    await withoutFixtureBanner(page);
    expect(await page.evaluate(() => document.documentElement.scrollHeight)).toBeLessThan(1000);
    expect(await lines.evaluate(element => Math.abs(element.scrollTop + element.clientHeight - element.scrollHeight) < 2)).toBe(true);
    expect(await lines.evaluate(element => getComputedStyle(element.querySelector(".log-line")!).wordBreak)).toBe("keep-all");
    // The frame ends above the bottom bar.
    const frame = await boxOf(section(page, "logs"));
    const bar = await boxOf(page.getByRole("navigation", { name: "Dashboard 主要頁面" }));
    expect(frame.y + frame.height).toBeLessThanOrEqual(bar.y);
  });

  test("a long panel action wraps under its title instead of cutting it", async ({ page }) => {
    await page.goto("/?scenario=holding#/strategies");
    const title = section(page, "research").locator(".panel-title h3");
    await expect(title).toHaveText("回測紀錄");
    expect(await title.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  });
});
