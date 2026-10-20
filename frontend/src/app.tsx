import { useEffect, useRef, useState } from "react";
import { exchangeTimeZone } from "./format";
import { routeHash, useRoute, type RouteName } from "./router";
import { useSettings } from "./settings";
import type { HistoricalTrade } from "./types";
import { HomePage } from "./workspace/pages/home-page";
import { LogsPage } from "./workspace/pages/logs-page";
import { PerformancePage } from "./workspace/pages/performance-page";
import { SettingsPage } from "./workspace/pages/settings-page";
import { StrategiesPage } from "./workspace/pages/strategies-page";
import { DetailDialog, TradeFacts } from "./workspace/pages/trade-detail";
import { TradesPage } from "./workspace/pages/trades-page";
import { Shell } from "./workspace/shell";
import "./styles.css";

// Trading dates are exchange (Asia/Taipei) dates, whatever the display time zone.
function todayInTaipei(): string {
  if (import.meta.env.DEV && document.body.dataset.previewDate) return document.body.dataset.previewDate;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: exchangeTimeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: string) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function App() {
  const route = useRoute();
  // Subscribing here re-renders every page when the display time zone or theme
  // changes, so formatTime callers need no subscription of their own.
  useSettings();
  const [today, setToday] = useState(todayInTaipei);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [selectedTrade, setSelectedTrade] = useState<HistoricalTrade | null>(null);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setToday(todayInTaipei());
      setRefreshNonce((value) => value + 1);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  // A day view is the home page for another date, so changing the date keeps focus and scroll.
  const page: RouteName = route.name === "day" ? "home" : route.name;
  const previousPage = useRef<RouteName | null>(null);
  useEffect(() => {
    // The shell sets the tab title from the page's own status.
    window.scrollTo(0, 0);
    // Move focus to the new page heading on navigation, not on the first load
    // (a StrictMode replay of this effect sees the same page and does nothing).
    if (previousPage.current !== null && previousPage.current !== page) document.querySelector<HTMLElement>("[data-page] > h2")?.focus({ preventScroll: true });
    previousPage.current = page;
  }, [page]);

  // Back/forward must not leave a trade dialog open over another page.
  const routeKey = routeHash(route);
  useEffect(() => { setSelectedTrade(null); }, [routeKey]);
  const homeDate = route.name === "day" ? route.date : today;

  return (
    <Shell route={route} onRefresh={() => setRefreshNonce((value) => value + 1)}>
      {route.name === "home" || route.name === "day" ? (
        <HomePage date={homeDate} today={today} refreshNonce={refreshNonce} />
      ) : route.name === "performance" ? (
        <PerformancePage today={today} refreshNonce={refreshNonce} />
      ) : route.name === "trades" ? (
        <TradesPage refreshNonce={refreshNonce} onSelect={setSelectedTrade} selectedTradeId={selectedTrade?.id ?? null} />
      ) : route.name === "strategies" ? (
        <StrategiesPage refreshNonce={refreshNonce} />
      ) : route.name === "logs" ? (
        <LogsPage refreshNonce={refreshNonce} />
      ) : (
        <SettingsPage />
      )}
      {/* The trade table's drill-down; the home page keeps its own trade detail. */}
      <DetailDialog open={selectedTrade !== null} title="交易明細" onClose={() => setSelectedTrade(null)}>
        {selectedTrade && <TradeFacts trade={selectedTrade} />}
      </DetailDialog>
    </Shell>
  );
}

export default App;
