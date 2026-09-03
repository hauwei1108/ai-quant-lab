import { useEffect, useState } from "react";
import type { HistoricalTrade, HistoryRange } from "./types";
import {
  OperationsPanel,
  OverviewPanel,
  PerformancePanel,
  StrategiesPanel,
  TradingSessionPanel,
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
  overview: ["Overview", "總覽"],
  session: ["Trading Session", "交易進行"],
  performance: ["Performance", "績效"],
  trades: ["Trades", "交易"],
  strategies: ["Strategies", "策略"],
  operations: ["Operations", "流程"],
};

function todayInTaipei(): string {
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
  const notice = anyLoading
    ? `更新中 · ${mode.toUpperCase()} · ${selectedDate}`
    : `最後更新：${new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", hour12: false, dateStyle: "medium", timeStyle: "short" }).format(new Date())}`;

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand-block">
          <div className="brand-mark" aria-hidden="true">
            AQ
          </div>
          <div>
            <div className="eyebrow">AI Quant Lab · Trading Desk</div>
            <h1>
              日常交易觀察{" "}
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
              <span>不提供交易控制</span>
            </div>
          </div>
        </div>
        <div className="header-actions">
          <label className="date-control" htmlFor="trading-date">
            <span>交易日</span>
            <input
              id="trading-date"
              type="date"
              value={selectedDate}
              onChange={(event) => setSelectedDate(event.target.value)}
            />
          </label>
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
        <TradingSessionPanel
          active={activeTab === "session"}
          state={overview}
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
