import { useSyncExternalStore } from "react";
import { setDisplayTimeZone } from "./format";

export type ThemeChoice = "dark" | "light" | "system";
export type TimeZoneChoice = "Asia/Taipei" | "UTC" | "browser";
export type ResolvedTheme = "dark" | "light";

export interface Settings {
  theme: ThemeChoice;
  timeZone: TimeZoneChoice;
}

// What the UI actually uses after "system" and "browser" are resolved.
export interface SettingsSnapshot extends Settings {
  resolvedTheme: ResolvedTheme;
  displayTimeZone: string;
}

export const themeChoices: Array<[ThemeChoice, string]> = [
  ["dark", "深色"],
  ["light", "亮色"],
  ["system", "跟隨系統"],
];
export const timeZoneChoices: Array<[TimeZoneChoice, string]> = [
  ["Asia/Taipei", "台北時間 (Asia/Taipei)"],
  ["UTC", "UTC"],
  ["browser", "瀏覽器時區"],
];

export const defaultSettings: Settings = { theme: "dark", timeZone: "Asia/Taipei" };
const storageKey = "aiql.dashboard.settings.v1";

function isTheme(value: unknown): value is ThemeChoice {
  return themeChoices.some(([choice]) => choice === value);
}
function isTimeZone(value: unknown): value is TimeZoneChoice {
  return timeZoneChoices.some(([choice]) => choice === value);
}

// Every storage access is guarded: private mode, blocked storage and corrupt
// JSON must fall back to defaults instead of breaking the page.
function readStored(): Settings {
  try {
    const parsed: unknown = JSON.parse(window.localStorage.getItem(storageKey) ?? "null");
    const record = typeof parsed === "object" && parsed !== null ? (parsed as Record<string, unknown>) : {};
    return {
      theme: isTheme(record.theme) ? record.theme : defaultSettings.theme,
      timeZone: isTimeZone(record.timeZone) ? record.timeZone : defaultSettings.timeZone,
    };
  } catch {
    return { ...defaultSettings };
  }
}

function writeStored(settings: Settings): void {
  try {
    window.localStorage.setItem(storageKey, JSON.stringify(settings));
  } catch {
    // Settings still apply for this page view.
  }
}

function systemTheme(): ResolvedTheme {
  try {
    return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  } catch {
    return "dark";
  }
}

function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function resolve(settings: Settings): SettingsSnapshot {
  return {
    ...settings,
    resolvedTheme: settings.theme === "system" ? systemTheme() : settings.theme,
    displayTimeZone: settings.timeZone === "browser" ? browserTimeZone() : settings.timeZone,
  };
}

let snapshot: SettingsSnapshot = resolve(defaultSettings);
const listeners = new Set<() => void>();

function apply(next: SettingsSnapshot): void {
  snapshot = next;
  // The attribute and the formatter are updated before subscribers render, so
  // chart palettes read from CSS variables always see the new theme.
  document.documentElement.dataset.theme = next.resolvedTheme;
  setDisplayTimeZone(next.displayTimeZone);
  for (const listener of listeners) listener();
}

// Runs from main.tsx before the first render (CSP forbids an inline script).
export function initSettings(): void {
  apply(resolve(readStored()));
  try {
    window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", () => {
      if (snapshot.theme === "system") apply(resolve(snapshot));
    });
  } catch {
    // Without matchMedia, "system" stays dark.
  }
}

export function updateSettings(patch: Partial<Settings>): void {
  const next: Settings = {
    theme: patch.theme ?? snapshot.theme,
    timeZone: patch.timeZone ?? snapshot.timeZone,
  };
  writeStored(next);
  apply(resolve(next));
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useSettings(): SettingsSnapshot {
  return useSyncExternalStore(subscribe, () => snapshot);
}
