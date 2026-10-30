import { boxOf, expect, gridColumns, nav, navLink, noHorizontalScroll, noPageScroll, openOverviewTab, openSettings, overview, pill, section, test, withoutFixtureBanner } from "./support";

// The shell: routes, the sticky navbar with the PAPER badge, refresh, the account menu,
// themes, time zones and read failures.

test("history routes request only their own data", async ({ page }) => {
  const paths: string[] = [];
  // The shell's clock (/api/status) is read on every route; a page reads only its own data.
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith("/api/") && path !== "/api/status") paths.push(path);
  });
  // Performance lists the period's trades and reads the model equity; the trades page reads
  // the selected trade's day for its stop and orders; strategies counts the period's trades
  // by the performance days; logs reads only the Operation Log rows.
  for (const [route, endpoints, ready] of [
    ["performance", ["/api/history/performance", "/api/history/trades", "/api/portfolio/equity"], '[data-section="closed-trades"] tbody tr'],
    ["trades", ["/api/history/day", "/api/history/trades"], '[data-section="trade-detail"] [role="tab"]:has-text("委託 [2]")'],
    ["strategies", ["/api/history/performance", "/api/history/strategies", "/api/history/trades"], '[data-section="strategy-list"] button'],
    ["logs", ["/api/logs"], ".log-line"],
  ] as const) {
    paths.length = 0;
    await page.goto(`/?scenario=completed#/${route}`);
    await expect(page.locator(`#page-${route} #notice`)).toContainText("頁面讀取");
    await expect(page.locator(`#page-${route}`).locator(ready).first()).toBeVisible();
    // React StrictMode may abort and replay the initial effect in preview.
    expect([...new Set(paths)].sort()).toEqual(endpoints);
  }
});

test("only the active route's page is mounted", async ({ page }) => {
  await page.goto("/?scenario=completed");
  await expect(page.locator("[data-page]")).toHaveCount(1);
  await expect(page.locator('[data-page="home"]')).toBeVisible();
  // The navbar has exactly the six FreqUI-style text links.
  await expect(nav(page).getByRole("link")).toHaveText(["交易", "儀表板", "績效", "交易紀錄", "策略", "日誌"], { useInnerText: true });
  for (const [name, route] of [["儀表板", "dashboard"], ["績效", "performance"], ["交易紀錄", "trades"], ["策略", "strategies"], ["日誌", "logs"], ["交易", "home"]]) {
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
    await expect(page.getByRole("link", { name: "登出" })).toHaveAttribute("href", "/cdn-cgi/access/logout");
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
  const clockReads: string[] = [];
  // Besides the page's data, the shell reads its clock (/api/status) on the tick and on ↻.
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path === "/api/status") clockReads.push(path);
    else if (path.startsWith("/api/")) paths.push(path);
  });
  await page.goto("/?scenario=completed#/trades");
  await expect(page.locator("#page-trades #notice")).toContainText("頁面讀取");

  await expect(page.locator('#page-trades [data-section="trade-detail"] [role="tab"]', { hasText: "委託 [2]" })).toBeVisible();

  // The trades and the selected trade's day, nothing else.
  const both = () => Promise.all(["/api/history/trades", "/api/history/day"].map(path => page.waitForResponse(response => new URL(response.url()).pathname === path)));
  paths.length = 0;
  clockReads.length = 0;
  let reloaded = both();
  await page.clock.fastForward(60_000);
  await reloaded;
  expect([...new Set(paths)].sort()).toEqual(["/api/history/day", "/api/history/trades"]);
  expect(clockReads.length).toBeGreaterThan(0);

  paths.length = 0;
  reloaded = both();
  await page.locator("#refresh").click();
  await reloaded;
  expect([...new Set(paths)].sort()).toEqual(["/api/history/day", "/api/history/trades"]);

  // Settings shows the shell's /api/status read: the tick reads that, and no page data.
  await openSettings(page);
  await expect(page.locator("#refresh")).toBeEnabled();
  paths.length = 0;
  clockReads.length = 0;
  await page.clock.fastForward(60_000);
  await expect.poll(() => clockReads.length).toBeGreaterThan(0);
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

  // On a phone a trade opens as a dialog; it belongs to the trades page and goes with it.
  await page.setViewportSize({ width: 390, height: 844 });
  await navLink(page, "紀錄").click();
  await page.locator("#page-trades tbody tr").nth(1).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  // The open trade's row is the selected (light teal) row.
  await expect(page.locator("#page-trades tbody tr").nth(1).locator(".row-select")).toHaveAttribute("aria-current", "true");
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
    expect(await noHorizontalScroll(page), route).toBe(true);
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

test("the navbar pill keeps event time and read time apart, and its Runtime part names the newest command without claiming online", async ({ page }) => {
  await page.goto("/?scenario=holding");
  await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
  await expect(pill(page).locator(".pill-label")).toHaveText("持倉中");
  await expect(pill(page).locator(".pill-event")).toHaveText(/^事件截至 2026\/08\/26 \d{2}:\d{2}$/);
  await expect(pill(page).locator(".pill-read")).toHaveText(/^讀取 \d{2}:\d{2}$/);
  // The browser's clock is not the preview day, so the command time is its date.
  await expect(pill(page).locator(".pill-runtime")).toHaveText(/^Runtime (\d{2}:\d{2}|08\/26) 完成$/);
  await expect(pill(page)).not.toContainText("在線");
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

test("phones get a short top bar and a fixed bottom bar for the six routes", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?scenario=holding");
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();
  // The status pill is the row under the bar (it scrolls away); the bar keeps one row.
  await expect(page.locator(".navbar .status-pill")).toBeHidden();
  await expect(page.locator(".phone-status .status-pill .pill-label")).toHaveText("持倉中");
  expect(Math.round((await page.locator(".navbar").boundingBox())!.height)).toBe(50);
  await expect(pill(page).locator(".pill-event")).toBeHidden();
  const bar = nav(page);
  expect(await bar.evaluate(element => getComputedStyle(element).position)).toBe("fixed");
  const box = await bar.boundingBox();
  expect(Math.round(box!.y + box!.height)).toBe(844);
  // Phones show the short labels of 儀表板 and 交易紀錄 under their icons.
  await expect(bar.getByRole("link")).toHaveText(["交易", "儀表", "績效", "紀錄", "策略", "日誌"], { useInnerText: true });
  await bar.getByRole("link", { name: "紀錄", exact: true }).click();
  await expect(page.locator('[data-page="trades"]')).toBeVisible();
  // ≡ holds the full status, settings and logout.
  await page.locator("#account-menu-button").click();
  const menu = page.locator("#account-menu");
  await expect(menu).toContainText("最近指令 盤中風控輪詢 完成");
  await expect(menu).toContainText("主機是否在線：UNKNOWN");
  await expect(menu).toContainText("每分鐘自動更新");
  await expect(menu.getByRole("link", { name: "登出" })).toBeVisible();
  expect(await noHorizontalScroll(page)).toBe(true);
  // A trade is a two-line card: date, direction, strategy and net P&L, then product, entry → exit and the result.
  await page.keyboard.press("Escape");
  const card = page.locator("#page-trades tbody tr").nth(1);
  await expect(card).toContainText("2026/08/20");
  const [date, pnl, entry, result] = await Promise.all(["date", "pnl", "entry", "result"].map(col => card.locator(`td[data-col="${col}"]`).boundingBox()));
  expect(Math.abs(date!.y - pnl!.y)).toBeLessThan(6);
  expect(entry!.y).toBeGreaterThan(date!.y + date!.height - 2);
  expect(Math.abs(entry!.y - result!.y)).toBeLessThan(6);
  expect((await card.boundingBox())!.height).toBeLessThan(80);
  expect(await card.locator('td[data-col="exit"]').evaluate(element => getComputedStyle(element, "::before").content)).toBe('"→ "');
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

test("the PAPER badge stays on screen after scrolling to the bottom, on phones, tablets and desktops", async ({ page }) => {
  for (const [width, height] of [[390, 844], [800, 900], [1440, 900]]) {
    await page.setViewportSize({ width, height });
    for (const route of ["", "performance"]) {
      await page.goto(`/?scenario=holding#/${route}`);
      await expect(page.locator(`[data-page="${route || "home"}"] #notice`)).toContainText("頁面讀取");
      await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
      await expect.poll(() => page.evaluate(() => window.scrollY), `${width} ${route}`).toBeGreaterThan(40);
      const badge = page.locator(".mode-badge");
      await expect(badge).toBeInViewport();
      const box = (await badge.boundingBox())!;
      expect(box.y, `${width} ${route}`).toBeGreaterThanOrEqual(0);
      expect(box.y + box.height).toBeLessThanOrEqual(50);
    }
  }
});

test("on laptop widths the navbar keeps one row; what does not fit moves into the AQ menu", async ({ page }) => {
  for (const width of [990, 1024, 1100, 1280, 1340, 1366, 1440]) {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/?scenario=holding");
    await expect(page.locator("#page-home #notice")).toContainText("頁面讀取");
    expect(Math.round((await page.locator(".navbar").boundingBox())!.height), String(width)).toBe(50);
    expect(await noHorizontalScroll(page), String(width)).toBe(true);
    // The badge, the six links, the pill's state and read time, ↻ and AQ are always in the row.
    for (const locator of [page.locator(".mode-badge"), nav(page), pill(page).locator(".pill-label"), pill(page).locator(".pill-read"), page.locator("#refresh"), page.locator("#account-menu-button")]) {
      await expect(locator).toBeInViewport();
    }
    const wide = width >= 1366;
    await expect(page.getByText("每分鐘自動更新", { exact: true })).toBeVisible({ visible: wide });
    await expect(pill(page).locator(".pill-runtime")).toBeVisible({ visible: wide });
    if (!wide) {
      await page.locator("#account-menu-button").click();
      const menu = page.locator("#account-menu");
      await expect(menu).toContainText("每分鐘自動更新");
      await expect(menu).toContainText("最近指令 盤中風控輪詢 完成");
      await expect(menu).toContainText("主機是否在線：UNKNOWN");
      await expect(menu).toContainText(/事件截至 2026\/08\/26/);
      // The navbar has the theme icon at these widths, so the menu does not repeat it.
      await expect(menu.getByRole("button", { name: "切換主題" })).toBeHidden();
      await page.keyboard.press("Escape");
    }
  }
});

test("under 1280px the home page splits 4 + 8; at 1280px the trades page fits the window without sideways scrolling", async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 800 });
  await page.goto("/?scenario=holding");
  const [left, right] = [(await overview(page).boundingBox())!, (await page.locator(".home-main").boundingBox())!];
  expect(left.width / (left.width + right.width)).toBeCloseTo(4 / 12, 1);
  // The open position is a grid of cards in the 8-column panel, not a table wider than its frame.
  const position = section(page, "position-detail");
  await expect(position.locator("tbody tr")).toHaveCount(1);
  expect(await position.locator(".panel-body").evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  const [strategy, body] = [await boxOf(position.locator('td[data-label="策略"]')), await boxOf(position.locator(".panel-body"))];
  expect(strategy.x + strategy.width).toBeLessThanOrEqual(body.x + body.width + 1);

  await page.setViewportSize({ width: 1280, height: 800 });
  await navLink(page, "交易紀錄").click();
  const list = section(page, "closed-trades");
  await expect(list.locator("tbody tr")).toHaveCount(20);
  expect(await list.locator(".table-scroll").evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
  await expect(list.locator("thead th", { hasText: "結果" })).toBeInViewport();
  // Both panels end at the bottom of the window; the page itself does not scroll.
  await withoutFixtureBanner(page);
  for (const name of ["closed-trades", "trade-detail"]) {
    const box = (await section(page, name).boundingBox())!;
    expect(Math.round(box.y + box.height), name).toBe(800 - 6);
  }
  expect(await noPageScroll(page)).toBe(true);
  expect(await gridColumns(page.locator('[data-page="trades"] > .grid'))).toBe(12);
});
