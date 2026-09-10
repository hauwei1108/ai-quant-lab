import { useEffect, useRef, useState } from "react";
import type { HistoricalTrade, HistoryRange } from "./types";
import {
  OperationsPanel,
  OverviewPanel,
  PerformancePanel,
  StrategiesPanel,
  TradeDialog,
  TradesPanel,
} from "./workspace/dashboard-pages";
import type { Tab } from "./workspace/types";
import {
  useOperationsData,
  useOverviewData,
  usePerformanceData,
  useStrategiesData,
  useTradesData,
} from "./workspace/use-dashboard-data";
import "./styles.css";

const tabLabels: Record<Tab, [string, string]> = {
  overview: ["交易總覽", "TODAY"],
  performance: ["績效", "PERFORMANCE"],
  trades: ["交易紀錄", "TRADES"],
  strategies: ["策略研究", "STRATEGIES"],
  operations: ["執行診斷", "OPERATIONS"],
};

function todayInTaipei(): string {
  if (import.meta.env.DEV && document.body.dataset.previewDate) return document.body.dataset.previewDate;
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Taipei",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: string) =>
    parts.find((part) => part.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

function readTab(): Tab {
  const value = window.location.hash.replace(/^#/, "") as Tab;
  return Object.prototype.hasOwnProperty.call(tabLabels, value)
    ? value
    : "overview";
}

function App() {
  const mode = (document.body.dataset.mode ?? "unknown").toLowerCase();
  const [activeTab, setActiveTab] = useState<Tab>(readTab);
  const [selectedDate, setSelectedDate] = useState(todayInTaipei);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [performanceRange, setPerformanceRange] = useState<HistoryRange>("all");
  const [performanceFrom, setPerformanceFrom] = useState(selectedDate);
  const [performanceTo, setPerformanceTo] = useState(selectedDate);
  const [tradesRange, setTradesRange] = useState<HistoryRange>("all");
  const [tradesStrategy, setTradesStrategy] = useState("");
  const [appliedTradesRange, setAppliedTradesRange] =
    useState<HistoryRange>("all");
  const [appliedTradesStrategy, setAppliedTradesStrategy] = useState("");
  const [strategiesRange, setStrategiesRange] = useState<HistoryRange>("all");
  const [operationsRange, setOperationsRange] = useState<HistoryRange>("all");
  const [selectedTrade, setSelectedTrade] = useState<HistoricalTrade | null>(
    null,
  );
  const previousToday = useRef(todayInTaipei());
  useEffect(() => {
    const timer = window.setInterval(() => {
      const today = todayInTaipei();
      const precedingToday = previousToday.current;
      setSelectedDate((date) => date === precedingToday ? today : date);
      previousToday.current = today;
      setRefreshNonce((value) => value + 1);
    }, 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const selectTab = (tab: Tab) => {
    setActiveTab(tab);
    window.history.replaceState(null, "", `#${tab}`);
  };

  useEffect(() => {
    const onHashChange = () => setActiveTab(readTab());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const overview = useOverviewData(selectedDate, refreshNonce);
  const performance = usePerformanceData(
    activeTab === "performance",
    performanceRange,
    performanceFrom,
    performanceTo,
    refreshNonce,
  );
  const trades = useTradesData(
    activeTab === "trades",
    appliedTradesRange,
    appliedTradesStrategy,
    refreshNonce,
  );
  const strategies = useStrategiesData(
    activeTab === "strategies",
    strategiesRange,
    refreshNonce,
  );
  const operations = useOperationsData(
    activeTab === "operations",
    operationsRange,
    refreshNonce,
  );

  const anyLoading =
    overview.loading ||
    (activeTab === "performance" && performance.loading) ||
    (activeTab === "trades" && trades.loading) ||
    (activeTab === "strategies" && strategies.loading) ||
    (activeTab === "operations" && operations.loading);
  const activeState = { overview, performance, trades, strategies, operations }[activeTab];
  const notice = anyLoading
    ? "正在讀取最新資料…"
    : activeState.error ? "本次讀取失敗，請重新整理"
    : activeState.fetchedAt === null ? "尚未取得資料"
    : `頁面讀取 ${new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", hour12: false, timeStyle: "medium" }).format(activeState.fetchedAt)} · 每分鐘自動更新`;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true">
            AQ
          </div>
          <div>
            <div className="eyebrow">AI QUANT LAB / PERSONAL QUANT</div>
            <h1>
              量化交易工作台{" "}
              <span className="mode" aria-label="執行模式">
                {mode.toUpperCase()}
              </span>
            </h1>
            <div className="header-subline">
              <span className="environment-label">
                {mode === "paper"
                  ? "Simulation"
                  : mode === "live"
                    ? "Live read-only"
                    : "唯讀環境"}
              </span>
              <span className="dot-separator" aria-hidden="true">
                ·
              </span>
              <span>唯讀觀察</span>
            </div>
          </div>
        </div>
        <div className="header-actions">
          {activeTab === "overview" && <label className="date-control" htmlFor="trading-date">
            <span>交易日</span>
            <input
              id="trading-date"
              type="date"
              value={selectedDate}
              onChange={(event) => setSelectedDate(event.target.value)}
            />
          </label>}
          <button
            id="refresh"
            className="button button-primary"
            type="button"
            onClick={() => setRefreshNonce((value) => value + 1)}
          >
            <span aria-hidden="true">↻</span>立即重新整理
          </button>
          <a className="button button-quiet" href="/auth/logout">
            登出
          </a>
        </div>
      </header>
      <nav className="tab-nav" role="tablist" aria-label="Dashboard 主要頁面">
        {(Object.keys(tabLabels) as Tab[]).map((tab, index) => (
          <button
            id={`tab-${tab}`}
            className={`tab-button ${activeTab === tab ? "is-active" : ""}`}
            key={tab}
            role="tab"
            aria-selected={activeTab === tab}
            aria-controls={`panel-${tab}`}
            tabIndex={activeTab === tab ? 0 : -1}
            onClick={() => selectTab(tab)}
            onKeyDown={(event) => {
              if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
                event.preventDefault();
                const next =
                  event.key === "ArrowRight"
                    ? (index + 1) % Object.keys(tabLabels).length
                    : (index + Object.keys(tabLabels).length - 1) %
                      Object.keys(tabLabels).length;
                selectTab((Object.keys(tabLabels) as Tab[])[next]);
                document
                  .getElementById(
                    `tab-${(Object.keys(tabLabels) as Tab[])[next]}`,
                  )
                  ?.focus();
              }
            }}
          >
            {tabLabels[tab][0]}
            <span>{tabLabels[tab][1]}</span>
          </button>
        ))}
      </nav>
      <div id="notice" className="notice" role="status" aria-live="polite">
        {notice}
      </div>
      <main id="main-content">
        <OverviewPanel
          active={activeTab === "overview"}
          state={overview}
          onGoTab={selectTab}
          onSelectTrade={setSelectedTrade}
        />
        <PerformancePanel
          active={activeTab === "performance"}
          state={performance}
          range={performanceRange}
          setRange={setPerformanceRange}
          from={performanceFrom}
          to={performanceTo}
          setFrom={setPerformanceFrom}
          setTo={setPerformanceTo}
        />
        <TradesPanel
          active={activeTab === "trades"}
          state={trades}
          range={tradesRange}
          setRange={setTradesRange}
          strategy={tradesStrategy}
          setStrategy={setTradesStrategy}
          onApply={() => {
            setAppliedTradesRange(tradesRange);
            setAppliedTradesStrategy(tradesStrategy);
          }}
          onSelect={setSelectedTrade}
        />
        <StrategiesPanel
          active={activeTab === "strategies"}
          state={strategies}
          range={strategiesRange}
          setRange={setStrategiesRange}
        />
        <OperationsPanel
          active={activeTab === "operations"}
          state={operations}
          range={operationsRange}
          setRange={setOperationsRange}
        />
      </main>
      <TradeDialog
        trade={selectedTrade}
        onClose={() => setSelectedTrade(null)}
      />
    </div>
  );
}

export default App;
