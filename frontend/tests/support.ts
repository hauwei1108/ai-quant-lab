import { test as base, expect, type Locator, type Page } from "@playwright/test";
import type { ChartPalette } from "../src/charts/palette";

// Shared by the Dashboard browser specs: every page is limited to the local preview
// (anything else is aborted) and must end without an uncaught page error.
export const test = base.extend<{ guardPage: void }>({
  guardPage: [async ({ page }, use) => {
    const failures: string[] = [];
    page.on("pageerror", error => failures.push(error.message));
    await page.route("**/*", route => new URL(route.request().url()).hostname === "127.0.0.1" ? route.continue() : route.abort());
    await use();
    expect(failures).toEqual([]);
  }, { auto: true }],
});
export { expect };

export const readPaletteForTest = (): ChartPalette => ({ ink: "#111", muted: "#222", line: "#333", lineStrong: "#444", surface: "#555", panel: "#565656", accent: "#0aa", price: "#777", warn: "#fa0",
  pnlUp: "#f00", pnlDown: "#0f0", fillLong: "#06f", fillShort: "#a0f", bandDay: "#010101", bandNight: "#020202", holding: "#030303", zoomFill: "#040404", font: "sans-serif" });

export const nav = (page: Page) => page.getByRole("navigation", { name: "Dashboard 主要頁面" });
// Nav names overlap ("交易" is part of "交易紀錄"), so links are matched exactly.
export const navLink = (page: Page, name: string) => nav(page).getByRole("link", { name, exact: true });
// Settings lives in the AQ menu (FreqUI), not among the five navbar links.
export async function openSettings(page: Page) {
  await page.locator("#account-menu-button").click();
  await page.locator("#account-menu").getByRole("link", { name: "設定" }).click();
  await expect(page.locator('[data-page="settings"]')).toBeVisible();
}
// The status pill: in the navbar row, or on phones the row under the sticky bar.
export const pill = (page: Page) => page.locator(".status-pill").filter({ visible: true });
// The home page's left column (總覽) and its tabs.
export const overview = (page: Page) => page.locator('[data-page="home"] .home-overview');
export async function openOverviewTab(page: Page, name: string) {
  await overview(page).getByRole("tab", { name, exact: true }).click();
  await expect(overview(page).getByRole("tab", { name, exact: true })).toHaveAttribute("aria-selected", "true");
}
export const sectionsIn = (locator: Locator) => locator.locator("[data-section]").evaluateAll(elements => elements.map(element => element.getAttribute("data-section")));
export const section = (page: Page, name: string) => page.locator(`[data-section="${name}"]`);
export const boxOf = async (locator: Locator) => (await locator.boundingBox())!;
// A selectable table row is current when its date button says so.
export const currentRow = (rows: Locator) => rows.filter({ has: rows.page().locator('.row-select[aria-current="true"]') });

// Resolve a CSS colour (a custom property value) to the browser's computed rgb string.
export async function resolvedColor(page: Page, variable: string): Promise<string> {
  return page.evaluate(name => {
    const probe = document.createElement("span");
    probe.style.color = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    document.body.append(probe);
    const color = getComputedStyle(probe).color;
    probe.remove();
    return color;
  }, variable);
}
export const rgb = (color: string) => color.match(/\d+/g)!.slice(0, 3).map(Number);
export const colorOf = (locator: Locator) => locator.evaluate(element => getComputedStyle(element).color);
export const gridColumns = (locator: Locator) => locator.evaluate(element => getComputedStyle(element).gridTemplateColumns.split(" ").length);
export const noHorizontalScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
export const noPageScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollHeight <= window.innerHeight);
// The preview's fixture banner sits above the app; measurements against the window's
// bottom edge take it out first (the production page has no banner).
export async function withoutFixtureBanner(page: Page) {
  await expect(page.locator("#fixture-preview")).toContainText("合成資料");
  await page.evaluate(() => document.querySelector("#fixture-preview")?.remove());
}
