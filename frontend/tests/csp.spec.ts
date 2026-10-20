import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const policy = readFileSync(fileURLToPath(new URL("../contract/content-security-policy.txt", import.meta.url)), "utf8").trim();

test.beforeEach(async ({ page }) => {
  await page.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
});

test("the production bundle draws ECharts canvases under the production CSP", async ({ page }) => {
  const consoleMessages: string[] = [];
  const pageErrors: string[] = [];
  page.on("console", message => consoleMessages.push(message.text()));
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.addInitScript(() => {
    const violations: string[] = [];
    (window as unknown as { __cspViolations: string[] }).__cspViolations = violations;
    document.addEventListener("securitypolicyviolation", event => violations.push(event.violatedDirective + " " + event.blockedURI));
  });

  // The production bundle reads the real clock, so it opens the fixture's trading date explicitly.
  const response = await page.goto("/?scenario=holding#/day/2026-08-26");
  expect(response?.headers()["content-security-policy"]).toBe(policy);
  // This is the built page, not the fixture dev server.
  await expect(page.locator("#fixture-preview")).toHaveCount(0);
  await expect(page.getByText("PAPER · SIMULATION")).toBeVisible();

  // The performance page draws the cumulative step line and the P&L trend (line over bars).
  for (const [route, name] of [["#/day/2026-08-26", "session-price"], ["#/performance", "cumulative-pnl"], ["#/performance", "pnl-trend"]]) {
    if (route !== "#/day/2026-08-26") await page.goto("/?scenario=holding" + route);
    const chart = page.locator(`[data-chart="${name}"]`);
    await expect(chart).toHaveAttribute("role", "img");
    await expect(chart).toHaveAttribute("aria-label", /.+/);
    const canvas = chart.locator("canvas").first();
    await expect(canvas).toBeVisible();
    // A canvas element alone proves little; require drawn pixels.
    await expect.poll(() => canvas.evaluate(element => {
      const target = element as HTMLCanvasElement;
      const context = target.getContext("2d");
      if (!context || target.width === 0 || target.height === 0) return 0;
      return context.getImageData(0, 0, target.width, target.height).data.reduce((count, value) => count + (value === 0 ? 0 : 1), 0);
    })).toBeGreaterThan(0);
    // Hovering opens the richText tooltip, which must not need inline styles. The tooltip
    // is painted on the canvas, so the hover must change the pixels; otherwise it never opened.
    const snapshot = () => canvas.evaluate(element => (element as HTMLCanvasElement).toDataURL());
    const before = await snapshot();
    const box = await chart.boundingBox();
    await chart.hover({ position: { x: Math.round(box!.width * 0.5), y: Math.round(box!.height * 0.5) } });
    await expect.poll(snapshot, { message: name + " tooltip never drew" }).not.toBe(before);
  }

  // Other routes under the same policy.
  for (const route of ["performance", "trades", "strategies", "logs", "settings"]) {
    await page.goto(`/?scenario=holding#/${route}`);
    await expect(page.locator(`[data-page="${route}"]`)).toBeVisible();
  }
  await page.goto("/?scenario=holding#/performance");
  await expect(page.locator('[data-chart="cumulative-pnl"] canvas').first()).toBeVisible();

  expect(await page.evaluate(() => (window as unknown as { __cspViolations: string[] }).__cspViolations)).toEqual([]);
  expect(consoleMessages.filter(text => text.includes("Content Security Policy"))).toEqual([]);
  expect(pageErrors).toEqual([]);
});
