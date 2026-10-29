import type { Page } from "@playwright/test";
import { colorOf, expect, navLink, openOverviewTab, pill, resolvedColor, rgb, section, test } from "./support";

// Safety semantics: missing evidence is UNKNOWN or —, never 0, flat or complete; cash is
// not missing data; an unreconciled zero is not flat; a Risk refusal names its reason;
// profit is red and loss green with the sign; status lights are never green.

test("incomplete data does not become a completed day or zero profit", async ({ page }) => {
  await page.goto("/?scenario=incomplete");
  await expect(page.locator("#fixture-preview")).toContainText("合成資料");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("尚未完成");
  await expect(page.locator('[data-section="pnl"] .pnl-evidence')).toContainText("已取得券商 Snapshot");
  await expect(page.locator('[data-metric="today-realized"]')).toHaveText("—");
  await expect(page.locator('[data-metric="today-net"] .pnl-tag')).toHaveText("—");
  await expect(page.locator('[data-section="decision"]')).toContainText("TX 市場狀態");
  await expect(page.locator('[data-section="decision"]')).toContainText("盤前判斷");
  // 30 history days are complete; today is not counted as one.
  await expect(page.locator('[data-metric="observations"]')).toContainText("30 已完成日盤");
  // The system line is not shown as normal, and its unknowns are named on the line.
  await expect(page.locator('[data-section="system"] .status-value')).toHaveText("注意");
  await expect(page.locator('[data-section="system"] .status-note')).toContainText("Host 排程與 Gate UNKNOWN");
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
  await expect(page.locator('[data-section="cumulative"]')).toContainText("尚未有足夠資料繪製成果曲線");
  await expect(page.locator('[data-chart="cumulative-pnl"]')).toHaveCount(0);
  await expect(page.locator('[data-section="pnl-trend"]')).toContainText("這段期間沒有可靠的損益，不畫長條");
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveCount(0);
  // The per-day table lists the recorded days with — for their P&L, never 0.
  const dayTags = page.locator('[data-section="periods"] tbody .pnl-tag');
  await expect(dayTags.first()).toBeVisible();
  expect(new Set(await dayTags.allInnerTexts())).toEqual(new Set(["—"]));
  // The recorded-days list shows those days as unknown (—), never as 0.
  await navLink(page, "交易").click();
  await openOverviewTab(page, "交易日");
  const tags = page.locator(".day-list .pnl-tag");
  await expect(tags.first()).toBeVisible();
  expect(new Set(await tags.allInnerTexts())).toEqual(new Set(["—"]));
});

test("a week holding an unknown day is never a 0 bar: the label counts it as 未知 and the table reads 未知", async ({ page }) => {
  // One known day of the 08-17 week becomes unknown; the rest of its week is known.
  await page.route("**/api/history/performance?*", async route => {
    const response = await route.fetch();
    const performance = await response.json();
    performance.daily = performance.daily.map((point: Record<string, unknown>) => (point.trading_date === "2026-08-19"
      ? { ...point, data_status: "unknown", day_evidence: "unknown", unknown_reason: "day_not_closed", realized_pnl_twd: null, fees_twd: null, net_realized_pnl_twd: null, cumulative_net_realized_pnl_twd: null }
      : point));
    await route.fulfill({ response, json: performance });
  });
  await page.goto("/?scenario=completed#/performance");
  await section(page, "pnl-trend").getByRole("group", { name: "彙總期間" }).getByRole("button", { name: "週" }).click();
  await expect(page.locator('[data-chart="pnl-trend"]')).toHaveAttribute("aria-label", /未知 1；/);
  const week = section(page, "periods").locator("tbody tr", { hasText: "2026/08/17–08/21" });
  await expect(week).toContainText("未知（交易日未結算）");
  await expect(week.locator("td").nth(1)).toHaveText("未知");
  await expect(week.locator("td").nth(2)).toHaveText("—");
  await expect(week).not.toContainText("0 TWD");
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
  const evidence = page.locator('[data-section="evidence"]');
  await expect(evidence).toContainText("日盤");
  await expect(evidence).toContainText("夜盤");
  // The 07:45 daily review is retired; per-strategy results live on the strategies page.
  await expect(page.locator('[data-section="review"]')).toHaveCount(0);
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText("完整 28 · 部分 1");
  await expect(page.locator("#page-trades tbody tr", { hasText: "2026/08/26" })).toHaveCount(0);
});

test("completed trade shows net PnL, supports navigation and trade details", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.getByRole("region", { name: "當日執行結果" })).toContainText("已完成");
  // The whole Paper period: the history plus today's +2,320.
  await expect(page.locator('[data-metric="period-net"] .pnl-tag')).toHaveText("+17,970 TWD");
  await expect(page.locator('[data-section="pnl"]')).toContainText("成交與費稅報告");
  await expect(page.locator('[data-section="decision"]')).toContainText("Sideway");
  await openOverviewTab(page, "覆盤");
  await expect(page.locator('[data-section="evidence"]')).toContainText("日盤");
  await expect(page.locator('[data-section="review"]')).toHaveCount(0);
  await navLink(page, "交易紀錄").click();
  await expect(page.locator("#page-trades")).toContainText("完整 29 · 部分 1");
  // Newest first: today's winning round trip, selected and shown in the detail beside the list.
  const first = page.locator("#page-trades tbody tr").first();
  await expect(first).toContainText("2026/08/26");
  await expect(first.locator(".row-select")).toHaveAttribute("aria-current", "true");
  const detail = page.locator('#page-trades [data-section="trade-detail"]');
  // Both P&L rows of the detail carry the profit colour as well as the sign.
  await expect(detail.locator(".fact", { hasText: "扣費後淨損益" }).locator(".pnl-tag.pnl-up")).toHaveText(/^\+/);
  await expect(detail.locator(".fact", { hasText: "已實現損益" }).locator(".pnl-up")).toHaveText(/^\+/);
  // Trade results are words, not raw codes.
  await expect(detail.locator(".detail-status")).toContainText("獲利");
  // Gross points sit in their own row, apart from the net TWD.
  await expect(detail.locator(".fact", { hasText: "點數（扣費前）" })).toContainText("+240 點");
  await expect(page.getByRole("dialog")).toHaveCount(0);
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
  // The run line at the top of the page names the refusal and its reason before any tab is
  // opened; the Runtime's "strategy chose cash" message would contradict it, so it is not shown.
  await expect(page.getByRole("heading", { name: "風控拒絕進場", exact: true })).toBeVisible();
  const runNote = page.getByRole("region", { name: "當日執行結果" }).locator(".status-note");
  await expect(runNote).toContainText("風控原因（日盤）：已達當日新增風險限制");
  await expect(runNote).not.toContainText("策略");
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

test("a cash day whose session reads failed says the Risk and cash reasons are unread", async ({ page }) => {
  // Only the session reads carry a Risk refusal; when they fail (for example 504 while
  // queued behind the history reads), the Runtime's "strategy chose cash" message could
  // contradict a refusal that was not read, so the unread state is stated instead.
  await page.route("**/api/paper/session?*", route => route.fulfill({ status: 504, json: { error: "request_timeout" } }));
  await page.goto("/?scenario=cash");
  await expect(page.getByRole("heading", { name: "空手原因讀取未完成", exact: true })).toBeVisible();
  const runNote = page.getByRole("region", { name: "當日執行結果" }).locator(".status-note");
  await expect(runNote).toContainText("風控與空手原因讀取未完成");
  await expect(runNote).not.toContainText("策略");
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

test("an unreconciled zero (account not reconciled or an order pending) is not shown as flat", async ({ page }) => {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    for (const position of [day.position.position, day.session.position]) Object.assign(position, { contracts: 0, direction: null, verified: false });
    day.trades.trades = [];
    await route.fulfill({ response, json: day });
  });
  await page.goto("/?scenario=holding");
  const line = page.locator('[data-metric="position"]');
  await expect(line.locator(".status-value")).toHaveText("0 口 · 未核對");
  await expect(line.locator(".status-note")).toContainText("不能當成空手");
  await expect(pill(page).locator(".pill-label")).toHaveText("部位未核對");
  await expect(page).toHaveTitle("(—) AI Quant Lab");
  // The detail does not claim "no trade and no position".
  const detail = section(page, "trade-detail");
  await expect(detail).toContainText("部位 UNKNOWN");
  await expect(detail).not.toContainText("沒有交易，也沒有持倉");
  // A past day's position panel is the day's session row (today's is the model ledger's book).
  await page.goto("/?scenario=holding#/day/2026-08-25");
  await expect(page.locator('[data-page="home"]')).toContainText("回到今天");
  const position = section(page, "position-detail");
  await expect(position).toContainText("部位未核對");
  await expect(position).toContainText("0 口 · 未核對，不能當成空手");
  await expect(position).not.toContainText("目前沒有部位");
});

test("an open position that is not reconciled says so in words, not only by the light", async ({ page }) => {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    day.position.position.verified = false;
    await route.fulfill({ response, json: day });
  });
  await page.goto("/?scenario=holding");
  await expect(page.locator('[data-metric="position"] .status-value')).toHaveText("1 口 · 多單 · 未核對");
  await expect(page.locator('[data-metric="position"] .status-note')).toContainText("回報");
  await expect(page.locator('[data-metric="position"] .status-note')).not.toContainText("核對");
});

// Withholds the held position's unrealized P&L in every daily view of the routed day,
// as the server does (mark_status.go): mark_reason with the mark's time and kind.
async function withholdMark(page: Page, mark: { reason: string; captured: string | null; basis: string | null; asOf: string }) {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    for (const position of [day.today.position, day.position.position, day.session.position]) {
      Object.assign(position, { unrealized_pnl_twd: null, verified: false, as_of: day.trading_date + mark.asOf, mark_reason: mark.reason,
        mark_captured_at: mark.captured && day.trading_date + mark.captured, mark_basis: mark.basis });
    }
    for (const body of [day, day.today, day.position, day.session]) {
      body.unknown_fields = [...new Set([...body.unknown_fields, "position.unrealized_mark", "position.unrealized_pnl_twd"])];
    }
    day.trades.trades = [];
    await route.fulfill({ response, json: day });
  });
}

// The position table's and the detail's unrealized P&L: UNKNOWN with its reason, never
// a number, a TWD amount or a P&L colour.
async function expectWithheld(page: Page, reason: string | RegExp, absent: Array<string | RegExp>) {
  const cell = section(page, "position-detail").locator('td[data-label="券商回報未實現"]');
  const fact = section(page, "trade-detail").locator(".fact").filter({ has: page.locator("dt", { hasText: "券商回報未實現" }) });
  for (const locator of [cell, fact]) {
    await expect(locator).toContainText("UNKNOWN");
    await expect(locator).toContainText(reason);
    await expect(locator).not.toContainText("TWD");
    for (const text of absent) await expect(locator).not.toContainText(text);
  }
  await expect(cell).toHaveClass(/pnl-flat/);
  await expect(fact.locator(".fact-value > span")).toHaveClass(/pnl-flat/);
}

test("a held position whose account snapshot is stale shows its unrealized P&L as UNKNOWN, never a number", async ({ page }) => {
  await withholdMark(page, { reason: "snapshot_stale", captured: "T09:29:59+08:00", basis: "account_snapshot", asOf: "T09:29:59+08:00" });
  await page.goto("/?scenario=holding#/day/2026-08-25");
  await expectWithheld(page, /帳戶快照 \S* ?09:29 已過期，不是目前損益/, []);
  // The snapshot time is a report, not a reconciliation.
  await expect(section(page, "position-detail")).toContainText("1（未核對）");
});

// Each reason on a past day's session table and on the trade detail: the text names
// the mark only when one exists, by its kind.
for (const { name, mark, reason, absent } of [
  { name: "a pending order names no snapshot time", mark: { reason: "pending_order", captured: "T09:29:59+08:00", basis: "account_snapshot", asOf: "T09:29:59+08:00" },
    reason: "有未完成委託，部位可能正在變動", absent: ["已過期", "快照"] },
  { name: "a snapshot after now is not current", mark: { reason: "snapshot_after_now", captured: "T09:29:59+08:00", basis: "account_snapshot", asOf: "T09:29:59+08:00" },
    reason: /帳戶快照 \S* ?09:29 晚於目前時間，不能當成目前損益/, absent: ["已過期"] },
  // as_of is then the ledger row's time, which prices nothing. Without a mark the position
  // has no basis, so the text names neither a snapshot nor an observation as the missing one.
  { name: "a position without a mark names no time and no evidence kind", mark: { reason: "no_snapshot", captured: null, basis: null, asOf: "T10:05:00+08:00" },
    reason: "沒有可用的帳戶快照或部位觀測", absent: ["部位變動後尚無帳戶快照", "沒有可用的部位觀測時間", /帳戶快照 \S* ?\d{2}:\d{2}/, "時間未知", "10:05"] },
  { name: "a non-Portfolio observation is named as one", mark: { reason: "snapshot_stale", captured: "T09:29:00+08:00", basis: "observation", asOf: "T09:29:00+08:00" },
    reason: /觀測 \S* ?09:29 已過期，不是目前損益/, absent: ["帳戶快照"] },
]) {
  test(`a withheld unrealized P&L: ${name}`, async ({ page }) => {
    await withholdMark(page, mark);
    await page.goto("/?scenario=holding#/day/2026-08-25");
    await expect(page.locator('[data-page="home"]')).toContainText("回到今天");
    await expectWithheld(page, reason, absent);
  });
}

test("a known unrealized P&L names the snapshot that prices it", async ({ page }) => {
  await page.goto("/?scenario=holding#/day/2026-08-25");
  const cell = section(page, "position-detail").locator('td[data-label="券商回報未實現"]');
  await expect(cell).toContainText("TWD");
  await expect(cell.locator(".fact-note")).toHaveText(/^帳戶快照 \S* ?\d{2}:\d{2}$/);
  // Today's lot is priced by the model account's snapshot as well.
  await page.goto("/?scenario=holding");
  const lot = section(page, "position-detail").locator('td[data-label="未實現"]');
  await expect(lot.locator(".pnl-tag")).toHaveText("+3,680 TWD");
  await expect(lot.locator(".fact-note")).toHaveText(/^帳戶快照 \S* ?12:36$/);
});

test("a position whose evidence time is after now is held at most until now", async ({ page }) => {
  await page.route("**/api/history/day?*", async route => {
    const response = await route.fetch();
    const day = await response.json();
    const now = Date.now();
    day.session.holding_since = new Date(now - 90.5 * 60_000).toISOString();
    for (const position of [day.today.position, day.position.position, day.session.position]) position.as_of = new Date(now + 24 * 3_600_000).toISOString();
    day.trades.trades = [];
    await route.fulfill({ response, json: day });
  });
  await page.goto("/?scenario=holding#/day/2026-08-25");
  await expect(section(page, "position-detail").locator('td[data-label="持有"]')).toHaveText("1 小時 30 分");
});

test("a partial trade record that lists no missing field is not called complete", async ({ page }) => {
  await page.route("**/api/history/trades?*", async route => {
    const response = await route.fetch();
    const history = await response.json();
    history.trades[0].unknown_fields = [];
    await route.fulfill({ response, json: history });
  });
  await page.goto("/?scenario=holding#/trades");
  const detail = section(page, "trade-detail");
  await expect(detail.locator(".detail-status")).toContainText("部分資料");
  await expect(detail.getByTestId("missing-fields")).toHaveText("缺漏欄位：未列出（缺少完整成交證據）");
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
