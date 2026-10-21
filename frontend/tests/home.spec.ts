import { boxOf, currentRow, expect, gridColumns, navLink, noHorizontalScroll, noPageScroll, openOverviewTab, overview, resolvedColor, section, sectionsIn, test, withoutFixtureBanner } from "./support";

// The home page: FreqUI's trade page with 總覽 on the left and the chart, position,
// trade detail and recent trades on the right.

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

  // 3 + 9 columns side by side; 總覽 is the window's height (under the 50px navbar, 6px
  // margins), scrolls inside, and stays in view while the right column scrolls.
  const [l, r] = [(await left.boundingBox())!, (await right.boundingBox())!];
  expect(l.x + l.width).toBeLessThan(r.x);
  expect(l.width / (l.width + r.width)).toBeCloseTo(0.25, 1);
  expect(Math.abs(l.y - r.y)).toBeLessThan(1);
  expect(Math.round(l.height)).toBe(900 - 50 - 12);
  expect(await left.getByRole("tabpanel").evaluate(element => getComputedStyle(element).overflowY)).toBe("auto");
  await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
  await expect.poll(async () => Math.round((await left.boundingBox())!.y)).toBe(50 + 6);
  await expect(left).toBeInViewport({ ratio: 1 });
  await page.evaluate(() => window.scrollTo(0, 0));
  // Chart: viewport height − 56 (at least 640); then 250, 300 and 300.
  const height = (section: string) => page.locator(`[data-section="${section}"]`).evaluate(element => Math.round(element.getBoundingClientRect().height));
  expect(await height("price")).toBe(900 - 56);
  expect([await height("position-detail"), await height("trade-detail"), await height("trades")]).toEqual([250, 300, 300]);
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
  await page.setViewportSize({ width: 1440, height: 600 });
  expect(await height("price")).toBe(640);
});

test("the 12-column grid collapses to 6 columns under 980px and 1 under 640px", async ({ page }) => {
  // The home grid itself: until /api/status answers, the page shows the one-panel
  // "trading day unconfirmed" grid, which the home grid then replaces.
  const grid = page.locator('[data-page="home"] > .grid.home-grid');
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
  await expect(currentRow(recent.locator("tbody tr"))).toHaveCount(1);
  await expect(recent.locator("tbody tr").first().locator(".row-select")).toHaveAttribute("aria-current", "true");
  await expect(recent.locator("tbody tr").first()).toHaveClass(/is-selected/);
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
  // Wide screens list five, with the rest one link away.
  await expect(rows).toHaveCount(5);
  await expect(page.locator('[data-section="trades"]')).toContainText("共 6 筆");

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(rows).toHaveCount(3);
  await expect(page.locator('[data-section="trade-detail"]')).toBeHidden();
  const tops = await Promise.all([overview(page), page.locator('[data-section="price"]'), page.locator('[data-section="position-detail"]'), page.locator('[data-section="trades"]')]
    .map(async locator => (await locator.boundingBox())!.y));
  expect([...tops].sort((a, b) => a - b)).toEqual(tops);
  expect(await page.locator('[data-chart="session-price"]').evaluate(element => element.getBoundingClientRect().height)).toBe(360);
  // Natural heights: nothing scrolls inside 總覽.
  expect(await overview(page).locator(".panel-body").evaluate(element => element.scrollHeight <= element.clientHeight)).toBe(true);
  expect(await noHorizontalScroll(page)).toBe(true);

  // A trade card opens the same detail as a dialog, clear of the bottom bar; Escape closes it.
  await rows.nth(1).click();
  const dialog = page.getByRole("dialog", { name: "交易明細" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("tab")).toHaveText(["一般", "停損", "委託 [2]"]);
  await expect(dialog.locator(".fact", { hasText: "扣費後淨損益" })).toContainText("+2,320 TWD");
  const [dialogBox, bar] = [await boxOf(dialog), await boxOf(page.getByRole("navigation", { name: "Dashboard 主要頁面" }))];
  expect(dialogBox.y + dialogBox.height).toBeLessThanOrEqual(bar.y - 8);
  // Escape on an open ⓘ inside the dialog closes only the explanation, not the dialog.
  await dialog.getByRole("tab", { name: "停損" }).click();
  const tip = dialog.locator(".fact", { hasText: "出場原因" }).locator(".info-button");
  await tip.focus();
  await page.keyboard.press("Enter");
  await expect(tip).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Escape");
  await expect(tip).toHaveAttribute("aria-expanded", "false");
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(rows.nth(1).locator(".row-select")).toHaveAttribute("aria-current", "true");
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
    // The system line's UNKNOWN is on the line itself, not behind its ⓘ.
    const systemNote = page.locator('[data-section="system"] .status-note');
    await expect(systemNote).toBeVisible();
    await expect(systemNote).toContainText("Host 排程與 Gate UNKNOWN");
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

test("the price chart pane has the toolbar line, the sub-chart note, and one line on a day without marks", async ({ page }) => {
  await page.goto("/?scenario=completed");
  const toolbar = page.getByTestId("price-toolbar");
  await expect(toolbar).toHaveText("策略 1.0.0｜TMF202609｜60 秒價格 · 決策訊號 1 · 成交 2");
  await expect(page.locator('[data-chart="session-price"] canvas').first()).toBeVisible();
  await expect(page.locator('[data-section="price"] .chart-note')).toContainText("0 可能代表券商沒有回報");

  // A cash day keeps the full pane with its toolbar and says so in one line in the middle;
  // no chart, no fake line.
  await page.goto("/?scenario=cash");
  await expect(page.getByTestId("price-toolbar")).toContainText("決策訊號 0 · 成交 0");
  await expect(page.getByTestId("price-empty")).toHaveText("今日沒有持倉期間的價格紀錄");
  await expect(page.locator('[data-chart="session-price"]')).toHaveCount(0);
  await expect(page.getByTestId("carried-entry")).toHaveCount(0);
  const pane = await boxOf(section(page, "price"));
  expect(Math.round(pane.height)).toBe(960 - 56);
  const line = await boxOf(page.getByTestId("price-empty"));
  expect(Math.abs(line.y + line.height / 2 - (pane.y + pane.height / 2))).toBeLessThan(40);

  // The multi-day position was entered before today: the toolbar names that entry, so
  // "成交 0" is not read as never entered.
  await page.goto("/?scenario=holding");
  await expect(page.getByTestId("price-toolbar")).toContainText("成交 0");
  await expect(page.getByTestId("carried-entry")).toHaveText(/^進場 .*@ 44,868（不在本日圖內）$/);
});

test("a read failure keeps the price pane's frame and title, level with 總覽", async ({ page }) => {
  await page.goto("/?scenario=error");
  const pane = section(page, "price");
  await expect(pane.locator(".panel-title")).toHaveText("價格圖");
  await expect(pane.getByRole("alert")).toContainText("目前無法讀取資料");
  expect(Math.abs((await boxOf(pane)).y - (await boxOf(overview(page))).y)).toBeLessThan(1);
  await withoutFixtureBanner(page);
  expect(await noPageScroll(page)).toBe(true);
});

test("wheel zoom on the price chart survives a manual refresh, and another date starts from the full view", async ({ page }) => {
  await page.goto("/?scenario=holding");
  const chart = page.locator('[data-chart="session-price"]');
  await expect(chart.locator("canvas").first()).toBeVisible();
  // The chart element reports the window it shows (data-zoom), so no pixels are compared.
  await expect(chart).toHaveAttribute("data-zoom", "full");
  const box = await boxOf(chart);
  await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
  for (let step = 0; step < 6; step++) await page.mouse.wheel(0, -200);
  await expect(chart).not.toHaveAttribute("data-zoom", "full");
  const zoomed = await chart.getAttribute("data-zoom");
  const refreshed = page.waitForResponse(response => new URL(response.url()).pathname === "/api/history/day");
  await page.locator("#refresh").click();
  await refreshed;
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(chart).toHaveAttribute("data-zoom", zoomed!);
  // A day view of another date draws its own full range.
  await page.evaluate(() => { window.location.hash = "#/day/2026-08-25"; });
  await expect(overview(page).locator(".panel-title")).toHaveText("總覽 · 08/25");
  await expect(page.locator('[data-chart="session-price"]')).toHaveAttribute("data-zoom", "full");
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
  const panelInfo = trades.getByRole("button", { name: "說明：交易紀錄" });
  await panelInfo.click();
  await expect(trades.locator(".panel-info")).toContainText("完整交易與部分觀察分開標示");
  // Escape closes a panel explanation as well.
  await panelInfo.press("Escape");
  await expect(panelInfo).toHaveAttribute("aria-expanded", "false");
  await expect(trades.locator(".panel-info")).toHaveCount(0);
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
