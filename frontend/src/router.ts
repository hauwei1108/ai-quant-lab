import { useEffect, useMemo, useSyncExternalStore } from "react";

// Go serves the page only at "/", so every route lives in the URL hash.
export type Route =
  | { name: "home" }
  | { name: "dashboard" }
  | { name: "day"; date: string }
  | { name: "performance" }
  | { name: "trades"; strategy?: string }
  | { name: "strategies" }
  | { name: "logs"; date?: string }
  | { name: "settings" };

export type RouteName = Route["name"];

// Page names: the (screen-reader) page heading and the browser tab title.
export const routeLabels: Record<RouteName, string> = {
  home: "交易總覽",
  dashboard: "儀表板",
  day: "交易日檢視",
  performance: "績效",
  trades: "交易紀錄",
  strategies: "策略研究",
  logs: "日誌",
  settings: "設定",
};
// The six navbar links (FreqUI keeps Settings in the account menu).
export const navRoutes = ["home", "dashboard", "performance", "trades", "strategies", "logs"] as const;
export type NavRoute = (typeof navRoutes)[number];
export const navLabels: Record<NavRoute, { label: string; short: string }> = {
  home: { label: "交易", short: "交易" },
  dashboard: { label: "儀表板", short: "儀表" },
  performance: { label: "績效", short: "績效" },
  trades: { label: "交易紀錄", short: "紀錄" },
  strategies: { label: "策略", short: "策略" },
  logs: { label: "日誌", short: "日誌" },
};
const staticRoutes = ["dashboard", "performance", "trades", "strategies", "logs", "settings"] as const;

function isTradingDate(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const parsed = new Date(value + "T00:00:00Z");
  return !Number.isNaN(parsed.getTime()) && parsed.toISOString().slice(0, 10) === value;
}

// Unknown or malformed hashes (including a missing leading "/") fall back to home
// instead of rendering nothing; useRoute then rewrites the address bar to match.
export function parseRoute(hash: string): Route {
  const path = hash.replace(/^#/, "").replace(/\/+$/, "");
  const day = /^\/day\/(.+)$/.exec(path);
  if (day) return isTradingDate(day[1]) ? { name: "day", date: day[1] } : { name: "home" };
  // The Logs page preset to one trading date (#/logs/YYYY-MM-DD).
  const logs = /^\/logs\/(.+)$/.exec(path);
  if (logs) return isTradingDate(logs[1]) ? { name: "logs", date: logs[1] } : { name: "home" };
  // The trades page preset to one strategy (#/trades/<strategy id>), FreqUI's bot switch.
  const trades = /^\/trades\/([A-Za-z0-9._-]+)$/.exec(path);
  if (trades) return { name: "trades", strategy: trades[1] };
  const match = staticRoutes.find((candidate) => path === "/" + candidate);
  return match ? { name: match } : { name: "home" };
}

export function routeHash(route: Route): string {
  if (route.name === "home") return "#/";
  if (route.name === "day") return "#/day/" + route.date;
  if (route.name === "logs" && route.date) return "#/logs/" + route.date;
  if (route.name === "trades" && route.strategy) return "#/trades/" + route.strategy;
  return "#/" + route.name;
}

function subscribe(listener: () => void): () => void {
  window.addEventListener("hashchange", listener);
  return () => window.removeEventListener("hashchange", listener);
}

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  const route = useMemo(() => parseRoute(hash), [hash]);
  useEffect(() => {
    // Replace, not push: the bad address was never a page, so Back must skip it.
    if (hash !== "" && hash !== routeHash(route)) window.history.replaceState(null, "", routeHash(route));
  }, [hash, route]);
  return route;
}

// replace keeps a fast sequence of edits (typing a date) from filling the history.
export function navigate(route: Route, options: { replace?: boolean } = {}): void {
  if (options.replace) window.location.replace(routeHash(route));
  else window.location.hash = routeHash(route);
}
