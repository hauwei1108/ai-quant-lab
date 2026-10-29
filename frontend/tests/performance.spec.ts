import type { Page } from "@playwright/test";
import type { HistoricalPerformanceResponse, HistoricalTradesResponse, PortfolioEquityResponse } from "../src/types";
import { boxOf, expect, noHorizontalScroll, section, sectionsIn, test } from "./support";

// The performance page (FreqUI's Dashboard): the 8 + 4 column stacks, the 日｜週｜月 bars
// and period table, the model equity and its facts, and the trade distribution and
// scatter of the counted trades. Missing evidence is UNKNOWN or —, never 0 or a flat line.

const exactly = (text: string) => new RegExp("^" + text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&") + "$");
const fact = (page: Page, name: string) => section(page, "performance-summary").locator(".fact").filter({ has: page.locator("dt", { hasText: exactly(name) }) });
const factValue = (page: Page, name: string) => fact(page, name).locator(".fact-value");
const factNote = (page: Page, name: string) => fact(page, name).locator(".fact-note");
const heightOf = async (page: Page, name: string) => Math.round((await boxOf(section(page, name))).height);
const bottomOf = async (page: Page, name: string) => { const box = await boxOf(section(page, name)); return box.y + box.height; };
// Serves the fixture's response for an API path with the given change.
const changeResponse = <T>(page: Page, path: string, change: (body: T) => void) => page.route("**" + path + "?*", async route => {
  const response = await route.fetch();
  const body = await response.json();
  change(body);
  await route.fulfill({ response, json: body });
});
const changeEquity = (page: Page, change: (equity: PortfolioEquityResponse) => void) => changeResponse(page, "/api/portfolio/equity", change);
const summaryFits = (page: Page) => section(page, "performance-summary").locator(".panel-body").evaluate(element => element.scrollHeight <= element.clientHeight);
// The 日 view's days oldest first (the chart's categories), from the period table, which lists them newest first: [date, net].
const dayColumns = async (page: Page) => (await section(page, "periods").locator("tbody tr")
  .evaluateAll(rows => rows.map(row => [...row.querySelectorAll("td")].slice(0, 2).map(cell => cell.textContent ?? "")))).reverse();
// The share of pixels that differ between two categories of the P&L bars, in a column at offset
// (a fraction of a category from its centre) from y0 to the plot bottom, or to y1.
// The plot: 34 px of count axis on the left, 68 px of value axis on the right.
const columnDiff = (page: Page, count: number, index: number, reference: number, offset = 0, y0 = 80, y1: number | null = null) =>
  page.locator('[data-chart="pnl-trend"] canvas').first().evaluate((element, [count, index, reference, offset, y0, y1]) => {
    const target = element as HTMLCanvasElement;
    const scale = target.width / target.clientWidth;
    const context = target.getContext("2d")!;
    const category = (target.clientWidth - 34 - 68) / count;
    const bottom = y1 ?? target.clientHeight - 24;
    const column = (at: number) => context.getImageData(Math.round((34 + (at + 0.5 + offset) * category) * scale), Math.round(y0 * scale), 1, Math.round((bottom - y0) * scale)).data;
    const [one, two] = [column(index), column(reference)];
    let differ = 0;
    for (let pixel = 0; pixel < one.length; pixel += 4) if (one.slice(pixel, pixel + 4).join() !== two.slice(pixel, pixel + 4).join()) differ++;
    return differ / (one.length / 4);
  }, [count, index, reference, offset, y0, y1] as const);

test("at 1440px the summary, trades, scatter and periods fill the left 8 columns, the bars, cumulative, equity and distribution the right 4, both ending together", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/performance");
  await expect(page.getByTestId("performance-counts")).toHaveText("2026-07-06 — 2026-08-26 · 已確認 36 日");
  // Contract v2: the missing dates are the trading days that cannot be confirmed; this window lists none.
  await expect(page.locator("#page-performance .data-notice")).toContainText("部分資料不完整");
  await expect(page.locator("#page-performance .data-notice")).not.toContainText("個交易日無法確認");
  await expect(page.locator('[data-chart="model-equity"] canvas').first()).toBeVisible();
  const columns = page.locator("#page-performance .page-column");
  expect(await sectionsIn(columns.first())).toEqual(["performance-summary", "closed-trades", "trade-scatter", "periods"]);
  expect(await sectionsIn(columns.nth(1))).toEqual(["pnl-trend", "cumulative", "equity", "distribution"]);
  // 8 : 4 columns; fixed heights, with the period table and the equity taking what is left.
  const [left, right] = [await boxOf(section(page, "performance-summary")), await boxOf(section(page, "pnl-trend"))];
  expect(left.width / (left.width + right.width)).toBeCloseTo(0.67, 1);
  for (const [name, height] of [["performance-summary", 400], ["closed-trades", 500], ["trade-scatter", 300], ["pnl-trend", 300], ["cumulative", 300], ["distribution", 300]] as const) {
    expect(await heightOf(page, name), name).toBe(height);
  }
  expect(await heightOf(page, "periods")).toBeGreaterThanOrEqual(300);
  expect(await heightOf(page, "equity")).toBeGreaterThanOrEqual(400);
  expect(Math.abs(await bottomOf(page, "periods") - await bottomOf(page, "distribution"))).toBeLessThanOrEqual(1);
  // The twelve facts fit their frame: model equity first, nothing scrolls.
  await expect(section(page, "performance-summary").locator(".fact dt")).toHaveText(["模型權益（期末）", "區間模型報酬", "本區間最大回撤", "目前回撤", "區間淨損益", "完整交易",
    "勝率", "Profit Factor", "平均淨獲利／虧損", "交易費用", "最大已實現回撤", "觀察日"]);
  expect(await summaryFits(page)).toBe(true);
  await expect(factValue(page, "區間淨損益").locator(".pnl-tag.pnl-up")).toHaveText("+11,610 TWD");
  await expect(factNote(page, "區間淨損益")).toHaveText("已實現損益 − 已知費用");
  // Holding: the cumulative line ends in a dotted tail to the broker-reported unrealized P&L.
  await expect(page.getByTestId("cumulative-note")).toContainText("券商回報未實現 +3,680 TWD");

  // Closed trades: ten a page, the pager at the bottom right.
  const trades = section(page, "closed-trades");
  await expect(trades.locator("tbody tr")).toHaveCount(10);
  await expect(trades.locator(".pager")).toContainText("第 1–10 筆，共 29 筆");
  await trades.getByRole("button", { name: "下一頁" }).click();
  await expect(trades.locator(".pager")).toContainText("第 11–20 筆，共 29 筆");
  // Per-day rows, newest first: today's P&L is — and in progress, a cash day's known 0 is 0.
  const rows = section(page, "periods").locator("tbody tr");
  await expect(rows).toHaveCount(37);
  await expect(section(page, "periods").locator(".panel-action")).toHaveText("有紀錄日 37");
  await expect(rows.first()).toContainText("08/26 週三");
  await expect(rows.first().locator(".pnl-tag")).toHaveText("—");
  await expect(rows.first()).toContainText("進行中");
  await expect(rows.filter({ hasText: "08/13" }).locator(".pnl-tag")).toHaveClass(/pnl-down/);
  await expect(rows.filter({ hasText: "08/13" })).toContainText("已結算");
  await expect(rows.filter({ hasText: "07/23" })).toContainText("帳本證明空手");

  // Read-only: the PAPER badge is visible and no control button exists.
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
  await expect(page.getByRole("button", { name: /下單|平倉|停止/ })).toHaveCount(0);
  await rows.filter({ hasText: "08/20" }).getByRole("link").click();
  await expect.poll(() => page.evaluate(() => window.location.hash)).toBe("#/day/2026-08-20");
});

test("日｜週｜月 toggles the bars and the period table together without reading again", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/performance");
  const trend = section(page, "pnl-trend");
  const group = trend.getByRole("group", { name: "彙總期間" });
  await expect(group.getByRole("button")).toHaveText(["日", "週", "月"]);
  await expect(group.getByRole("button", { name: "日" })).toHaveAttribute("aria-pressed", "true");
  await expect(trend.locator(".chart-toolbar-note")).toHaveText("每日淨損益");
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveAttribute("aria-label", "每日淨損益，共 37 個期間：已確認 36、部分 0、未知 0；最近 08/26 進行中 —");
  const reads: string[] = [];
  page.on("request", request => { if (new URL(request.url()).pathname.startsWith("/api/")) reads.push(request.url()); });

  await group.getByRole("button", { name: "週" }).click();
  await expect(group.getByRole("button", { name: "週" })).toHaveAttribute("aria-pressed", "true");
  await expect(group.getByRole("button", { name: "日" })).toHaveAttribute("aria-pressed", "false");
  await expect(trend.locator(".chart-toolbar-note")).toHaveText("每週（週一至週五）淨損益");
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveAttribute("aria-label", "每週淨損益，共 8 個期間：已確認 7、部分 1、未知 0；最近 08/24–08/28 部分 0 TWD");
  const rows = section(page, "periods").locator("tbody tr");
  await expect(rows).toHaveCount(8);
  await expect(section(page, "periods").locator(".panel-action")).toHaveText("8 個期間");
  await expect(section(page, "periods").locator("caption")).toHaveText("每週明細（週一至週五）");
  // The current week holds today and runs past the window: its known days only, labelled 部分.
  await expect(rows.first()).toContainText("2026/08/24–08/28");
  await expect(rows.first()).toContainText("區間只含 08/24–08/26");
  await expect(rows.first()).toContainText("部分（含進行中的今天、只含區間內的日子）");
  await expect(rows.nth(1)).toContainText("2026/08/17–08/21");
  await expect(rows.nth(1).locator(".pnl-tag")).toHaveText("+1,260 TWD");
  await expect(rows.nth(1)).toContainText("已確認");

  await group.getByRole("button", { name: "月" }).click();
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveAttribute("aria-label", /^每月淨損益，共 2 個期間：/);
  await expect(rows).toHaveCount(2);
  await expect(rows.first()).toContainText("2026 年 8 月");
  await expect(rows.nth(1)).toContainText("2026 年 7 月");
  await expect(rows.nth(1)).toContainText("區間只含 07/06–07/31");
  expect(reads).toEqual([]);
});

test("an unknown week or month draws no bar and reads 未知; a pre-ledger week and the weeks after the first unknown day are 部分", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=unknown-day#/performance");
  await expect(page.getByTestId("performance-counts")).toHaveText("2026-07-06 — 2026-08-26 · 已確認 34 日 · 未知 1 日 · 帳本前 2 日");
  // The realized facts stop before the first unknown day.
  await expect(factNote(page, "區間淨損益")).toHaveText("至 2026-08-11（之後有無法確認的交易日）");
  await expect(factNote(page, "完整交易")).toHaveText("至 2026-08-11（之後有無法確認的交易日）");
  const days = section(page, "periods").locator("tbody tr");
  await expect(days.filter({ hasText: "08/12" })).toContainText("未知（交易日未結算）");
  await expect(days.filter({ hasText: "08/13" })).toContainText("已結算（部分）");
  await expect(days.filter({ hasText: "07/06" })).toContainText("帳本前");

  // The 日 view's 37 days thin the axis labels; the unknown day's band still covers its own
  // category (unlike an idle 0 day), and the pre-ledger band stops before 07/08's category.
  const columns = await dayColumns(page);
  const at = (date: string) => columns.findIndex(([day]) => day.startsWith(date));
  const zero = columns.findIndex(([, net], index) => index > 2 && net === "0 TWD");
  expect([columns.length, at("07/08")]).toEqual([37, 2]);
  expect(zero).toBeGreaterThan(2);
  await expect.poll(() => columnDiff(page, columns.length, at("08/12"), zero)).toBeGreaterThan(0.8);
  // The left part of 07/08 above its loss bar is as empty as a 0 day's.
  await expect.poll(() => columnDiff(page, columns.length, at("07/08"), zero, -0.3, 58, 75)).toBeLessThan(0.2);

  const group = section(page, "pnl-trend").getByRole("group", { name: "彙總期間" });
  await group.getByRole("button", { name: "週" }).click();
  const chart = page.locator('[data-chart="pnl-trend"]');
  await expect(chart).toHaveAttribute("aria-label", "每週淨損益，共 8 個期間：已確認 4、部分 3、未知 1；最近 08/24–08/28 部分 +6,360 TWD");
  const rows = section(page, "periods").locator("tbody tr");
  const unknownWeek = rows.filter({ hasText: "2026/08/10–08/14" });
  await expect(unknownWeek).toContainText("未知（交易日未結算）");
  await expect(unknownWeek.locator("td").nth(1)).toHaveText("未知");
  await expect(unknownWeek).not.toContainText("TWD");
  await expect(rows.filter({ hasText: "2026/07/06–07/10" })).toContainText("部分（含帳本前的日子）");
  await expect(rows.filter({ hasText: "2026/08/17–08/21" })).toContainText("部分（第一個未知日之後）");

  // The grey band covers the unknown week's whole category: its pixels differ from the
  // empty space between two bars at the same heights.
  const canvas = chart.locator("canvas").first();
  await expect.poll(() => canvas.evaluate(element => {
    const target = element as HTMLCanvasElement;
    const scale = target.width / target.clientWidth;
    const context = target.getContext("2d")!;
    // The plot: 34 px of count axis on the left, 68 px of value axis on the right, from 54 px to 14 px above the bottom.
    const category = (target.clientWidth - 34 - 68) / 8;
    const column = (x: number) => context.getImageData(Math.round(x * scale), Math.round(80 * scale), 1, Math.round((target.clientHeight - 80 - 24) * scale)).data;
    const band = column(34 + 5.5 * category);
    const empty = column(34 + 3 * category);
    let differ = 0;
    for (let index = 0; index < band.length; index += 4) if (band.slice(index, index + 4).join() !== empty.slice(index, index + 4).join()) differ++;
    return differ / (band.length / 4);
  })).toBeGreaterThan(0.8);

  await group.getByRole("button", { name: "月" }).click();
  await expect(chart).toHaveAttribute("aria-label", /未知 1；/);
  await expect(rows.filter({ hasText: "2026 年 8 月" })).toContainText("未知（交易日未結算）");
});

test("holding: the model equity chart and the four equity facts from /api/portfolio/equity", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/performance");
  const chart = page.locator('[data-chart="model-equity"]');
  await expect(chart.locator("canvas").first()).toBeVisible();
  await expect(chart).toHaveAttribute("aria-label", /期末 335,290 TWD（目前），本區間最大回撤 4,140 TWD（完整觀測），漏觀測 0 段$/);
  await expect(page.getByTestId("equity-note")).toHaveText("帳本自 2026-07-06 起，之前不列入");
  await expect(factValue(page, "模型權益（期末）")).toHaveText("335,290 TWD");
  await expect(factNote(page, "模型權益（期末）")).toHaveText(/^截至 (2026\/08\/26 )?12:36$/);
  await expect(factValue(page, "區間模型報酬").locator(".pnl-tag.pnl-up")).toHaveText("+15,290 TWD");
  await expect(factValue(page, "區間模型報酬").locator(".pnl-up").last()).toHaveText("+4.78%");
  // The change runs from the window's first observation to its last, and the note names both.
  await expect(factNote(page, "區間模型報酬")).toHaveText(/^自 2026\/07\/0\d \d\d:\d\d 至 (2026\/08\/26 )?12:36$/);
  await expect(factValue(page, "本區間最大回撤")).toHaveText("4,140 TWD · 1.25%");
  await expect(factNote(page, "本區間最大回撤")).toHaveText("高點自帳本開始起算 · 自本區間高點起算 4,140 TWD");
  await expect(factValue(page, "目前回撤")).toHaveText("0 TWD");
});

test("degraded: a stale end and missed observations make the drawdown a lower bound and the current drawdown —", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=degraded#/performance");
  await expect(factValue(page, "本區間最大回撤")).toHaveText(/^至少 4,140 TWD/);
  await expect(factNote(page, "本區間最大回撤")).toContainText("有 2 段漏觀測，實際可能更深");
  await expect(factValue(page, "目前回撤")).toHaveText("—");
  await expect(factNote(page, "目前回撤")).toContainText("之後漏觀測");
  await expect(factNote(page, "模型權益（期末）")).toContainText("之後漏觀測，不是目前權益");
  await expect(page.getByTestId("equity-note")).toContainText("漏觀測 2 段（斷線）");
  await expect(page.locator('[data-chart="model-equity"]')).toHaveAttribute("aria-label", /（已過期）.*至少 4,140 TWD（下限）.*漏觀測 2 段$/);
  expect(await summaryFits(page)).toBe(true);
  // The longest notes still fit the frame on a laptop.
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(factValue(page, "本區間最大回撤")).toHaveText(/^至少 4,140 TWD/);
  expect(await summaryFits(page)).toBe(true);
});

test("an end snapshot after now leaves the end equity and the period return —", async ({ page }) => {
  await changeEquity(page, equity => {
    Object.assign(equity.summary, { end_status: "unknown", change_twd: null, return_pct: null, current_drawdown_twd: null });
    equity.data_status = "partial";
    equity.unknown_fields = [...equity.unknown_fields, "equity.end_after_now"];
  });
  await page.goto("/?scenario=holding#/performance");
  await expect(factValue(page, "模型權益（期末）")).toHaveText("—");
  await expect(factNote(page, "模型權益（期末）")).toHaveText(/^最後一筆帳戶快照 .+ 晚於目前時間$/);
  await expect(factValue(page, "區間模型報酬")).toHaveText("—");
  await expect(factNote(page, "區間模型報酬")).toHaveText("期末帳戶快照晚於目前時間");
  await expect(factValue(page, "目前回撤")).toHaveText("—");
  await expect(page.getByTestId("equity-note")).toContainText("最後一筆帳戶快照晚於目前時間");
});

test("holding, 日 view: today's in-progress day has its grey band, not the empty slot of an idle 0 day", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=holding#/performance");
  await expect(section(page, "periods").locator("tbody tr")).toHaveCount(37);
  const columns = await dayColumns(page);
  const zero = columns.findIndex(([, net]) => net === "0 TWD");
  expect(columns[columns.length - 1][0]).toContain("08/26");
  expect(zero).toBeGreaterThanOrEqual(0);
  await expect.poll(() => columnDiff(page, columns.length, columns.length - 1, zero)).toBeGreaterThan(0.8);
});

test("a window with one observation has no model return: its 0 is withheld, not shown as flat", async ({ page }) => {
  await changeEquity(page, equity => {
    Object.assign(equity.summary, { start_at: equity.summary.end_at, start_equity_twd: equity.summary.end_equity_twd, change_twd: 0, return_pct: 0, observation_count: 1 });
  });
  await page.goto("/?scenario=holding#/performance");
  await expect(factValue(page, "區間模型報酬")).toHaveText("—");
  await expect(factNote(page, "區間模型報酬")).toHaveText("區間內只有一筆觀測");
  // The end equity itself is still the observation's.
  await expect(factValue(page, "模型權益（期末）")).toHaveText("335,290 TWD");
});

test("a past custom window that ends current shows 期末回撤 at its end, never a current drawdown", async ({ page }) => {
  await page.goto("/?scenario=holding#/performance");
  await page.getByRole("group", { name: "資料期間" }).getByRole("button", { name: "自訂" }).click();
  await page.locator("#performance-from").fill("2026-08-20");
  await page.locator("#performance-to").fill("2026-08-20");
  await expect(page.getByTestId("performance-counts")).toContainText("2026-08-20 — 2026-08-20");
  await expect(fact(page, "期末回撤（截至 2026/08/20 13:46）").locator(".fact-value")).toHaveText("1,510 TWD");
  await expect(fact(page, "目前回撤")).toHaveCount(0);
});

test("while the trading day is unconfirmed a current end shows 期末回撤 at its time, never a current drawdown", async ({ page }) => {
  await page.route("**/api/status", async route => {
    const response = await route.fetch();
    const body = await response.json();
    Object.assign(body.clock, { current_trading_date: null, calendar: "unavailable" });
    await route.fulfill({ response, json: body });
  });
  await page.goto("/?scenario=holding#/performance");
  await expect(factValue(page, "模型權益（期末）")).toHaveText("335,290 TWD");
  await expect(fact(page, "目前回撤")).toHaveCount(0);
  const end = section(page, "performance-summary").locator(".fact").filter({ has: page.locator("dt", { hasText: /^期末回撤（截至 .+）$/ }) });
  await expect(end.locator(".fact-value")).toHaveText("0 TWD");
});

test("the equity note names excluded pre-ledger days, other programs' days and the server's downsampling", async ({ page }) => {
  let status: PortfolioEquityResponse["downsampling"]["status"] = "budget_raised";
  await changeEquity(page, equity => {
    equity.data_status = "partial";
    equity.unknown_fields = [...equity.unknown_fields, "equity.pre_ledger_days_excluded", "equity.non_portfolio_activity"];
    equity.downsampling = { ...equity.downsampling, status, source_points: 9000, returned_points: 500, applied: true };
  });
  const note = page.getByTestId("equity-note");
  await page.goto("/?scenario=holding#/performance");
  await expect(note).toHaveText("帳本自 2026-07-06 起，之前不列入 · 排除帳本前的日子 · 含其他程式交易日 · 伺服器降採樣 500/9000 點");
  await expect(page.locator('[data-chart="model-equity"] canvas').first()).toBeVisible();
  status = "daily_fallback";
  await page.reload();
  await expect(note).toContainText("長區間改為每日高低點");
  await expect(note).not.toContainText("伺服器降採樣");
});

test("an unavailable equity names its cause in one line instead of a chart", async ({ page }) => {
  let fields: string[] = [];
  await changeEquity(page, equity => Object.assign(equity, { data_status: "unavailable", unknown_fields: fields, points: [] }));
  const line = section(page, "equity").locator(".chart-empty");
  // The same URL with a hash does not load again, so each case reloads.
  await page.goto("/?scenario=holding#/performance");
  for (const [cause, text] of [
    ["equity.mode_has_no_portfolio_ledger", "Live 沒有模型帳戶權益"],
    ["equity.portfolio_ledger_unavailable", "沒有可用的模型帳本"],
    ["equity.equity_capacity_exceeded", "權益序列超過伺服器記憶體上限，暫不顯示"],
    ["equity.equity_value_out_of_range", "權益值超出可驗證範圍，暫不顯示"],
  ]) {
    fields = [cause, "equity.end_equity_twd"];
    await page.reload();
    await expect(line, cause).toHaveText(text);
    await expect(page.locator('[data-chart="model-equity"]')).toHaveCount(0);
  }
  fields = ["equity.end_equity_twd", "equity.some_new_cause"];
  await page.reload();
  await expect(line).toContainText("模型權益無法讀取：");
  await expect(line).toContainText("equity.some_new_cause");
});

test("an untrusted ledger, an unknown series or only gaps is one line, never a chart of the capital line alone", async ({ page }) => {
  let change: (equity: PortfolioEquityResponse) => void = () => {};
  await changeEquity(page, equity => change(equity));
  const line = section(page, "equity").locator(".chart-empty");
  await page.goto("/?scenario=holding#/performance");
  const cases: [string, (equity: PortfolioEquityResponse) => void, string][] = [
    ["untrusted ledger", equity => Object.assign(equity, { data_status: "unknown", unknown_fields: ["portfolio.ledger_integrity"], points: [] }), "帳本完整性未通過驗證：模型權益未知"],
    ["unknown series", equity => Object.assign(equity, { data_status: "unknown", unknown_fields: ["equity.end_equity_twd"] }), "這段期間沒有可驗證的權益觀測"],
    ["only gaps", equity => { equity.points = equity.points.map(point => ({ ...point, kind: "gap", basis: null, equity_twd: null, drawdown_twd: null, drawdown_pct: null })); }, "這段期間沒有可驗證的權益觀測"],
  ];
  for (const [name, next, text] of cases) {
    change = next;
    await page.reload();
    await expect(line, name).toHaveText(text);
    await expect(page.locator('[data-chart="model-equity"]'), name).toHaveCount(0);
    await expect(page.getByTestId("equity-note"), name).toHaveCount(0);
  }
});

test("an end at the last session close shows its value as of that close and no current drawdown", async ({ page }) => {
  await changeEquity(page, equity => { equity.summary.end_status = "last_session_mark"; });
  await page.goto("/?scenario=holding#/performance");
  await expect(factValue(page, "模型權益（期末）")).toHaveText("335,290 TWD");
  await expect(factNote(page, "模型權益（期末）")).toHaveText(/^上個時段收盤 (2026\/08\/26 )?12:36$/);
  await expect(factValue(page, "目前回撤")).toHaveText("—");
  await expect(factNote(page, "目前回撤")).toHaveText(/^上個時段收盤 (2026\/08\/26 )?12:36$/);
});

test("an equity read failure stays in its panel and the facts; the rest of the page renders", async ({ page }) => {
  await page.route("**/api/portfolio/equity?*", route => route.fulfill({ status: 503, body: '{"error":"dashboard_unavailable"}' }));
  await page.goto("/?scenario=holding#/performance");
  await expect(section(page, "equity")).toContainText("模型權益讀取失敗：帳戶報酬與回撤未知，不是 0");
  await expect(page.locator('[data-chart="model-equity"]')).toHaveCount(0);
  for (const name of ["模型權益（期末）", "區間模型報酬", "本區間最大回撤", "目前回撤"]) {
    await expect(factValue(page, name)).toHaveText("—");
    await expect(factNote(page, name)).toHaveText("模型權益讀取失敗");
  }
  await expect(factValue(page, "區間淨損益").locator(".pnl-tag")).toHaveText("+11,610 TWD");
  await expect(page.locator('[data-chart="pnl-distribution"] canvas').first()).toBeVisible();
});

test("the distribution and the scatter count the summary's complete trades and name every row left out", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/?scenario=unknown-day#/performance");
  const note = page.getByTestId("distribution-note");
  await expect(note).toContainText("交易日未確認 1");
  await expect(note).toContainText("第一個未知日（2026-08-12）之後 7");
  const counted = Number((await note.innerText()).match(/計入 (\d+) 筆/)![1]);
  await expect(factValue(page, "完整交易")).toHaveText(counted + " 筆");
  await expect(page.locator('[data-chart="pnl-distribution"] canvas').first()).toBeVisible();
  await expect(page.locator('[data-chart="pnl-distribution"]')).toHaveAttribute("aria-label", new RegExp("虧損 \\d+ 筆、= 0 \\d+ 筆、獲利 \\d+ 筆"));
  await expect(page.getByTestId("scatter-note")).toContainText("計入 " + counted + " 筆");
  await expect(page.getByTestId("scatter-note")).toContainText("符號 ● 多單 ◆ 空單");
  await expect(page.locator('[data-chart="trade-scatter"] canvas').first()).toBeVisible();
  await expect(page.locator('[data-chart="trade-scatter"]')).toHaveAttribute("aria-label", new RegExp("共 " + counted + " 筆"));
});

test("a counted trade without a direction is named in the scatter note; when none can be placed, one line instead of the scatter", async ({ page }) => {
  // Every closed ledger trade, or only the oldest one, loses its direction (side too).
  let all = false;
  await changeResponse<HistoricalTradesResponse>(page, "/api/history/trades", history => {
    const closed = history.trades.filter(trade => trade.source === "portfolio_ledger" && trade.lifecycle === "closed");
    for (const trade of all ? closed : closed.slice(-1)) Object.assign(trade, { direction: null, side: null });
  });
  const note = page.getByTestId("scatter-note");
  const chart = page.locator('[data-chart="trade-scatter"]');
  await page.goto("/?scenario=holding#/performance");
  await expect(note).toContainText("方向未確認 1 筆未畫");
  const counted = Number((await note.innerText()).match(/計入 (\d+) 筆/)![1]);
  await expect(chart).toHaveAttribute("aria-label", new RegExp("共 " + (counted - 1) + " 筆"));
  all = true;
  await page.reload();
  await expect(section(page, "trade-scatter").locator(".chart-empty")).toHaveText("計入的交易都沒有出場時間或方向，不畫散點");
  await expect(chart).toHaveCount(0);
  await expect(note).toContainText("計入 " + counted + " 筆");
  await expect(note).toContainText("方向未確認 " + counted + " 筆未畫");
  // The distribution does not need a direction.
  await expect(page.locator('[data-chart="pnl-distribution"] canvas').first()).toBeVisible();
});

test("an unconfirmed first trading day leaves both trade charts unknown, never 0 trades", async ({ page }) => {
  await changeResponse<HistoricalPerformanceResponse>(page, "/api/history/performance", performance => { performance.metrics.known_through_trading_date = null; });
  await page.goto("/?scenario=holding#/performance");
  await expect(section(page, "distribution").locator(".chart-empty")).toHaveText("第一個交易日未確認：分布未知");
  await expect(section(page, "trade-scatter").locator(".chart-empty")).toHaveText("第一個交易日未確認：逐筆損益未知");
  for (const name of ["distribution", "trade-scatter"]) await expect(section(page, name).locator("canvas")).toHaveCount(0);
});

test("a capped trades read says the trade charts use only the loaded trades, labelled 部分", async ({ page }) => {
  await changeResponse<HistoricalTradesResponse>(page, "/api/history/trades", history => { history.total_records = 900; });
  await page.goto("/?scenario=holding#/performance");
  for (const id of ["distribution-note", "scatter-note"]) await expect(page.getByTestId(id)).toContainText("只用最近 29 筆，共 900 筆（部分）");
  await expect(section(page, "closed-trades").locator(".table-footnote-text")).toHaveText("只列出最近 29 筆，共 900 筆");
});

test("a trades read failure shows its line in both trade charts while the summary renders", async ({ page }) => {
  await page.route("**/api/history/trades?*", route => route.fulfill({ status: 503, body: '{"error":"dashboard_unavailable"}' }));
  await page.goto("/?scenario=holding#/performance");
  for (const name of ["distribution", "trade-scatter"]) {
    await expect(section(page, name).locator(".chart-empty")).toContainText("交易紀錄讀取失敗");
    await expect(section(page, name).locator("canvas")).toHaveCount(0);
  }
  await expect(section(page, "closed-trades")).toContainText("交易紀錄讀取失敗");
  await expect(factValue(page, "區間淨損益").locator(".pnl-tag")).toHaveText("+11,610 TWD");
});

test.describe("on a phone", () => {
  test.use({ viewport: { width: 390, height: 844 } });

  test("the summary and the charts come first, then five trades and seven days", async ({ page }) => {
    await page.goto("/?scenario=holding#/performance");
    await expect(page.getByTestId("performance-counts")).toBeVisible();
    const order = ["performance-summary", "pnl-trend", "cumulative", "equity", "distribution", "trade-scatter", "closed-trades", "periods"];
    const tops = await Promise.all(order.map(async name => (await boxOf(section(page, name))).y));
    expect([...tops].sort((a, b) => a - b)).toEqual(tops);
    await expect(section(page, "closed-trades").locator("tbody tr")).toHaveCount(5);
    await expect(section(page, "closed-trades").locator(".pager")).toContainText("第 1–5 筆，共 29 筆");
    const days = section(page, "periods").locator("tbody tr");
    await expect(days).toHaveCount(7);
    await section(page, "periods").getByRole("button", { name: "顯示全部 37 日 ↓" }).click();
    await expect(days).toHaveCount(37);
    // No phrase of the toolbar is split: "已確認 36 日" stays on one line.
    const phrase = page.getByTestId("performance-counts").locator(".nowrap").last();
    await expect(phrase).toHaveText("· 已確認 36 日");
    expect((await boxOf(phrase)).height).toBeLessThan(26);
    expect(await noHorizontalScroll(page)).toBe(true);
  });

  test("a proven day after the first unknown one keeps its date on one line in the period table", async ({ page }) => {
    await page.goto("/?scenario=unknown-day#/performance");
    const day = section(page, "periods").locator("tbody tr").filter({ hasText: "08/26" });
    await expect(day.locator(".status-badge")).toHaveText("已結算（部分）");
    // An inline link broken over lines has one box per line.
    expect(await day.locator("td").first().locator("a").evaluate(element => element.getClientRects().length)).toBe(1);
    expect(await noHorizontalScroll(page)).toBe(true);
  });
});

test("at 800px the same order, with the bars beside the cumulative line and the distribution beside the scatter", async ({ page }) => {
  await page.setViewportSize({ width: 800, height: 900 });
  await page.goto("/?scenario=holding#/performance");
  await expect(page.locator('[data-chart="model-equity"] canvas').first()).toBeVisible();
  const order = ["performance-summary", "pnl-trend", "equity", "distribution", "closed-trades", "periods"];
  const tops = await Promise.all(order.map(async name => (await boxOf(section(page, name))).y));
  expect([...tops].sort((a, b) => a - b)).toEqual(tops);
  // The full-width summary sets its facts two a row, so all twelve fit its frame.
  await expect(section(page, "performance-summary").locator(".fact")).toHaveCount(12);
  expect(await summaryFits(page)).toBe(true);
  for (const [first, second] of [["pnl-trend", "cumulative"], ["distribution", "trade-scatter"]]) {
    const [a, b] = [await boxOf(section(page, first)), await boxOf(section(page, second))];
    expect(Math.abs(a.y - b.y)).toBeLessThan(1);
    expect(a.x).toBeLessThan(b.x);
    expect(a.width).toBeCloseTo(b.width, 0);
  }
  expect(await noHorizontalScroll(page)).toBe(true);
});
