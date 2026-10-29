import { useEffect, useRef, useState } from "react";
import { loadStatus } from "./api";
import { Panel } from "./components";
import { useRoute, type RouteName } from "./router";
import { useSettings } from "./settings";
import { PageFrame } from "./workspace/page-primitives";
import { DashboardPage } from "./workspace/pages/dashboard-page";
import { HomePage } from "./workspace/pages/home-page";
import { LogsPage } from "./workspace/pages/logs-page";
import { PerformancePage } from "./workspace/pages/performance-page";
import { SettingsPage } from "./workspace/pages/settings-page";
import { StrategiesPage } from "./workspace/pages/strategies-page";
import { TradesPage } from "./workspace/pages/trades-page";
import { publishRuntimeStatus } from "./workspace/runtime-status";
import { Shell } from "./workspace/shell";
import type { StatusResponse } from "./types";
import type { AsyncState } from "./workspace/types";
import "./styles.css";

// "Today" is the server's current cycle trading day (/api/status clock): it turns to
// the next trading day at 15:00 and skips holidays, so it is never the browser's civil
// date. Until the server confirms it (or when the read fails or the calendar is
// missing) the home page says so and reads no day data. Each settled read is also
// published for the Runtime status consumers (workspace/runtime-status.ts).
interface TradingClock {
  today: string | null;
  read: AsyncState<StatusResponse>;
}

const pendingClock: TradingClock = { today: null, read: { data: null, loading: true, error: null, fetchedAt: null } };

function useTradingClock(nonce: number): TradingClock {
  const [clock, setClock] = useState<TradingClock>(pendingClock);
  useEffect(() => {
    const controller = new AbortController();
    setClock((current) => ({ ...current, read: { ...current.read, loading: true } }));
    loadStatus(controller.signal)
      .then((status) => {
        if (controller.signal.aborted) return;
        const read = { data: status, loading: false, error: null, fetchedAt: Date.now() };
        setClock({ today: status.clock.current_trading_date, read });
        publishRuntimeStatus(read);
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        const read = { data: null, loading: false, error: "status_unavailable", fetchedAt: null };
        setClock({ today: null, read });
        publishRuntimeStatus(read);
      });
    return () => controller.abort();
  }, [nonce]);
  return clock;
}

function TradingDayUnconfirmed({ clock }: { clock: TradingClock }) {
  const reason = clock.read.loading
    ? "正在向伺服器確認目前的交易日…"
    : clock.read.error
      ? "伺服器狀態讀取失敗，無法確認目前的交易日；本頁不讀取當日資料，請稍後重新整理。"
      : "伺服器沒有可用的交易所日曆，無法確認目前的交易日；本頁不讀取當日資料。";
  return <PageFrame page="home" title="交易總覽" state={clock.read} status={{ tone: "unknown", label: "交易日未確認" }}>
    <div className="grid">
      <Panel title="交易日未確認" pad section="trading-day-unconfirmed">
        <p data-testid="trading-day-unconfirmed">交易日未確認：{reason}</p>
      </Panel>
    </div>
  </PageFrame>;
}

function App() {
  const route = useRoute();
  // Subscribing here re-renders every page when the display time zone or theme
  // changes, so formatTime callers need no subscription of their own.
  useSettings();
  // Every read: the minute tick and ↻. Manual: ↻ only (for reads of a past day).
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [manualNonce, setManualNonce] = useState(0);
  const clock = useTradingClock(refreshNonce);
  const today = clock.today;

  useEffect(() => {
    const timer = window.setInterval(() => {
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

  // A page that only compares dates with today gets "" (no date) while it is unconfirmed.
  const knownToday = today ?? "";
  const refresh = () => {
    setRefreshNonce((value) => value + 1);
    setManualNonce((value) => value + 1);
  };

  return (
    <Shell route={route} onRefresh={refresh}>
      {route.name === "day" ? (
        <HomePage date={route.date} today={knownToday} refreshNonce={refreshNonce} />
      ) : route.name === "home" ? (
        today === null ? <TradingDayUnconfirmed clock={clock} /> : <HomePage date={today} today={today} refreshNonce={refreshNonce} />
      ) : route.name === "dashboard" ? (
        <DashboardPage refreshNonce={refreshNonce} />
      ) : route.name === "performance" ? (
        <PerformancePage today={knownToday} refreshNonce={refreshNonce} />
      ) : route.name === "trades" ? (
        <TradesPage key={route.strategy ?? ""} initialStrategy={route.strategy ?? ""} today={knownToday} refreshNonce={refreshNonce} manualNonce={manualNonce} />
      ) : route.name === "strategies" ? (
        <StrategiesPage refreshNonce={refreshNonce} />
      ) : route.name === "logs" ? (
        <LogsPage date={route.date} refreshNonce={refreshNonce} onRefresh={refresh} />
      ) : (
        <SettingsPage />
      )}
    </Shell>
  );
}

export default App;
