import { useEffect, useRef, useState } from "react";
import {
  loadDay,
  loadOperations,
  loadPerformance,
  loadStrategies,
  loadTrades,
} from "./api";
import {
  DataStatusNotice,
  DetailList,
  EmptyBlock,
  ErrorBlock,
  HistoricalTradeTable,
  LoadingBlock,
  MetricTile,
  OperationTable,
  Panel,
  PanelHeading,
  PerformanceChart,
  StatusBadge,
  TimelineSteps,
} from "./components";
import {
  formatMoney,
  formatNumber,
  formatPercent,
  formatTime,
  humanize,
  pnlTone,
  statusTone,
} from "./format";
import type {
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTrade,
  HistoricalTradesResponse,
  HistoryRange,
  StrategyPerformance,
} from "./types";
import "./styles.css";

type Tab = "overview" | "performance" | "trades" | "strategies" | "operations";
type AsyncState<T> = { data: T | null; loading: boolean; error: string | null };

const tabLabels: Record<Tab, [string, string]> = {
  overview: ["Overview", "總覽"],
  performance: ["Performance", "績效"],
  trades: ["Trades", "交易"],
  strategies: ["Strategies", "策略"],
  operations: ["Operations", "流程"],
};

const rangeOptions: Array<[HistoryRange, string]> = [
  ["all", "ALL"],
  ["today", "Today"],
  ["7d", "7D"],
  ["1m", "1M"],
  ["3m", "3M"],
  ["ytd", "YTD"],
];

function emptyState<T>(): AsyncState<T> {
  return { data: null, loading: false, error: null };
}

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

function requestErrorMessage(error: unknown): string {
  if (error instanceof Error && error.name === "AbortError") return "";
  if (error instanceof Error && error.message === "authentication_required")
    return "需要重新登入";
  return "目前無法讀取資料，請稍後再試";
}

function metricValue(value: number | null | undefined, suffix = ""): string {
  const formatted = formatMoney(value);
  return formatted === "—" ? formatted : `${formatted}${suffix}`;
}

function rangeQueryLabel(range: HistoryRange): string {
  return range === "custom"
    ? "自訂期間"
    : (rangeOptions.find(([value]) => value === range)?.[1] ??
        range.toUpperCase());
}

function App() {
  const mode = (document.body.dataset.mode ?? "unknown").toLowerCase();
  const [activeTab, setActiveTab] = useState<Tab>(readTab);
  const [selectedDate, setSelectedDate] = useState(todayInTaipei);
  const [refreshNonce, setRefreshNonce] = useState(0);
  const [overview, setOverview] = useState<
    AsyncState<{
      day: HistoricalDayResponse;
      performance: HistoricalPerformanceResponse | null;
    }>
  >(emptyState);
  const [performance, setPerformance] =
    useState<AsyncState<HistoricalPerformanceResponse>>(emptyState);
  const [trades, setTrades] =
    useState<AsyncState<HistoricalTradesResponse>>(emptyState);
  const [strategies, setStrategies] =
    useState<AsyncState<HistoricalStrategiesResponse>>(emptyState);
  const [operations, setOperations] =
    useState<AsyncState<HistoricalOperationsResponse>>(emptyState);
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

  useEffect(() => {
    const controller = new AbortController();
    setOverview((current) => ({ ...current, loading: true, error: null }));
    Promise.allSettled([
      loadDay(selectedDate, controller.signal),
      loadPerformance("all", undefined, undefined, controller.signal),
    ]).then((results) => {
      if (controller.signal.aborted) return;
      const dayResult = results[0];
      const performanceResult = results[1];
      if (dayResult.status === "rejected") {
        setOverview({
          data: null,
          loading: false,
          error: requestErrorMessage(dayResult.reason),
        });
        return;
      }
      setOverview({
        data: {
          day: dayResult.value,
          performance:
            performanceResult.status === "fulfilled"
              ? performanceResult.value
              : null,
        },
        loading: false,
        error: null,
      });
    });
    return () => controller.abort();
  }, [selectedDate, refreshNonce]);

  useEffect(() => {
    if (activeTab !== "performance") return undefined;
    const controller = new AbortController();
    setPerformance((current) => ({ ...current, loading: true, error: null }));
    loadPerformance(
      performanceRange,
      performanceRange === "custom" ? performanceFrom : undefined,
      performanceRange === "custom" ? performanceTo : undefined,
      controller.signal,
    )
      .then((data) => setPerformance({ data, loading: false, error: null }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setPerformance({
            data: null,
            loading: false,
            error: requestErrorMessage(error),
          });
      });
    return () => controller.abort();
  }, [
    activeTab,
    performanceRange,
    performanceFrom,
    performanceTo,
    refreshNonce,
  ]);

  useEffect(() => {
    if (activeTab !== "trades") return undefined;
    const controller = new AbortController();
    setTrades((current) => ({ ...current, loading: true, error: null }));
    loadTrades(
      appliedTradesRange,
      undefined,
      undefined,
      appliedTradesStrategy,
      controller.signal,
    )
      .then((data) => setTrades({ data, loading: false, error: null }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setTrades({
            data: null,
            loading: false,
            error: requestErrorMessage(error),
          });
      });
    return () => controller.abort();
  }, [activeTab, appliedTradesRange, appliedTradesStrategy, refreshNonce]);

  useEffect(() => {
    if (activeTab !== "strategies") return undefined;
    const controller = new AbortController();
    setStrategies((current) => ({ ...current, loading: true, error: null }));
    loadStrategies(strategiesRange, undefined, undefined, controller.signal)
      .then((data) => setStrategies({ data, loading: false, error: null }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setStrategies({
            data: null,
            loading: false,
            error: requestErrorMessage(error),
          });
      });
    return () => controller.abort();
  }, [activeTab, strategiesRange, refreshNonce]);

  useEffect(() => {
    if (activeTab !== "operations") return undefined;
    const controller = new AbortController();
    setOperations((current) => ({ ...current, loading: true, error: null }));
    loadOperations(operationsRange, undefined, undefined, controller.signal)
      .then((data) => setOperations({ data, loading: false, error: null }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted)
          setOperations({
            data: null,
            loading: false,
            error: requestErrorMessage(error),
          });
      });
    return () => controller.abort();
  }, [activeTab, operationsRange, refreshNonce]);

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
                    ? (index + 1) % 5
                    : (index + 4) % 5;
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

function TabPanel({
  id,
  tab,
  active,
  children,
}: {
  id: string;
  tab: Tab;
  active: boolean;
  children: React.ReactNode;
}) {
  const visible = active && readTab() === tab;
  return (
    <section
      id={id}
      className={`tab-panel ${visible ? "is-active" : ""}`}
      role="tabpanel"
      aria-labelledby={`tab-${tab}`}
      tabIndex={0}
      hidden={!visible}
    >
      {children}
    </section>
  );
}

function OverviewPanel({
  active,
  state,
  onGoTab,
  onSelectTrade,
}: {
  active: boolean;
  state: AsyncState<{
    day: HistoricalDayResponse;
    performance: HistoricalPerformanceResponse | null;
  }>;
  onGoTab: (tab: Tab) => void;
  onSelectTrade: (trade: HistoricalTrade) => void;
}) {
  return (
    <TabPanel id="panel-overview" tab="overview" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">
            Today ·{" "}
            <span>{state.data ? state.data.day.trading_date : "—"}</span>
          </div>
          <h2>今天發生了什麼</h2>
        </div>
        <div className="updated-stamp">
          {state.data ? formatTime(state.data.day.today.decision?.at) : "—"}
        </div>
      </div>
      {state.loading && !state.data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : state.data ? (
        <OverviewContent
          bundle={state.data}
          onGoTab={onGoTab}
          onSelectTrade={onSelectTrade}
        />
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function OverviewContent({
  bundle,
  onGoTab,
  onSelectTrade,
}: {
  bundle: {
    day: HistoricalDayResponse;
    performance: HistoricalPerformanceResponse | null;
  };
  onGoTab: (tab: Tab) => void;
  onSelectTrade: (trade: HistoricalTrade) => void;
}) {
  const { day, performance } = bundle;
  const today = day.today;
  const position = day.position.position;
  const pnl = day.pnl;
  const system = day.system_status;
  const positionText =
    position.contracts === null
      ? "未確認"
      : position.contracts === 0
        ? "空手"
        : `${formatNumber(position.contracts)} 口`;
  return (
    <>
      <section className="kpi-grid" aria-label="今日摘要">
        <MetricTile
          label="今日狀態"
          value={today.status ? humanize(today.status) : "未確認"}
          detail={
            today.status ? humanize(today.status_source) : "目前沒有足夠證據"
          }
          tone={statusTone(today.status)}
          className="metric-tile-status"
        />
        <MetricTile
          label="今日淨損益"
          value={metricValue(pnl.today_net_pnl_twd)}
          detail={
            pnl.today_net_pnl_twd === null
              ? "需要可靠損益證據"
              : "已實現 − 費用 + 現有部位"
          }
          tone={pnlTone(pnl.today_net_pnl_twd)}
        />
        <MetricTile
          label="目前部位"
          value={positionText}
          detail={`${humanize(position.direction)} · ${humanize(position.source)}`}
          tone={
            position.contracts && position.contracts !== 0
              ? statusTone(position.direction)
              : "neutral"
          }
        />
        <MetricTile
          label="系統"
          value={system.status === "normal" ? "正常" : "注意"}
          detail={
            system.status === "normal"
              ? "沒有需要處理的異常"
              : "請到 Operations 查看"
          }
          tone={statusTone(system.status)}
        />
      </section>
      <div className="overview-grid">
        <Panel className="panel-pnl">
          <PanelHeading
            eyebrow="Evidence line"
            title="今日損益脈絡"
            action={
              <StatusBadge tone={statusTone(day.data_status)}>
                {humanize(day.data_status)}
              </StatusBadge>
            }
          />
          <div className="pnl-summary">
            <div>
              <span className="summary-label">今日已實現</span>
              <strong className={`pnl-${pnlTone(pnl.today_realized_pnl_twd)}`}>
                {formatMoney(pnl.today_realized_pnl_twd)}
              </strong>
            </div>
            <div>
              <span className="summary-label">今日費用</span>
              <strong>{formatMoney(pnl.today_fees_twd, false)}</strong>
            </div>
            <div>
              <span className="summary-label">累計淨損益</span>
              <strong className={`pnl-${pnlTone(pnl.cumulative_pnl_twd)}`}>
                {formatMoney(pnl.cumulative_pnl_twd)}
              </strong>
            </div>
          </div>
          {performance ? (
            <PerformanceChart points={performance.daily} />
          ) : (
            <EmptyBlock message="目前沒有可靠的損益曲線資料" />
          )}
        </Panel>
        <Panel className="panel-position">
          <PanelHeading
            eyebrow="Current evidence"
            title="目前部位"
            action={
              <StatusBadge
                tone={
                  position.contracts === 0
                    ? "neutral"
                    : statusTone(position.direction)
                }
              >
                {position.contracts === 0
                  ? "空手"
                  : position.contracts === null
                    ? "未確認"
                    : humanize(position.direction)}
              </StatusBadge>
            }
          />
          {position.contracts === 0 ? (
            <div className="position-empty">
              <strong>目前沒有持倉</strong>
              <span>不佔用畫面空間，下一次有部位時會顯示細節。</span>
            </div>
          ) : (
            <DetailList
              items={[
                ["商品", position.product ?? "—"],
                ["合約", position.contract ?? "—"],
                [
                  "口數",
                  position.contracts === null
                    ? "—"
                    : `${formatNumber(position.contracts)} 口`,
                ],
                ["進場價", formatNumber(position.entry_price_twd)],
                ["Mark", formatNumber(position.current_price_twd)],
                ["未實現損益", formatMoney(position.unrealized_pnl_twd)],
                ["停損價", formatNumber(position.stop_price_twd)],
                ["證據", position.verified ? "已驗證" : "部分資料"],
              ]}
            />
          )}
        </Panel>
      </div>
      <Panel className="timeline-panel">
        <PanelHeading
          eyebrow="Execution path"
          title="今日交易流程"
          action={
            <StatusBadge tone={statusTone(day.data_status)}>
              {day.timeline.events.length}/{day.timeline.expected_stages.length}{" "}
              個階段
            </StatusBadge>
          }
        />
        <div className="panel-note">
          {day.timeline.missing_stages.length > 0
            ? `尚未出現：${day.timeline.missing_stages.map(humanize).join("、")}`
            : "預期階段都有紀錄"}
        </div>
        <TimelineSteps
          expected={day.timeline.expected_stages}
          events={day.timeline.events}
        />
      </Panel>
      <Panel className="decision-panel">
        <PanelHeading
          eyebrow="Secondary detail"
          title="Agent 決定"
          action={
            <button
              className="text-link"
              type="button"
              onClick={() => onGoTab("operations")}
            >
              查看流程
            </button>
          }
        />
        {today.decision ? (
          <DetailList
            items={[
              ["動作", humanize(today.decision.action)],
              [
                "策略",
                today.decision.strategy_id
                  ? `${today.decision.strategy_id}${today.decision.strategy_version ? ` · ${today.decision.strategy_version}` : ""}`
                  : "—",
              ],
              ["理由", today.decision.rationale ?? "—"],
              ["時間", formatTime(today.decision.at)],
              ["來源", humanize(today.decision.source)],
            ]}
          />
        ) : (
          <EmptyBlock message="今天尚未保存決策資料" />
        )}
      </Panel>
      <div className="lower-grid">
        <Panel>
          <PanelHeading
            eyebrow="Latest activity"
            title="最近交易"
            action={
              <button
                className="text-link"
                type="button"
                onClick={() => onGoTab("trades")}
              >
                查看全部
              </button>
            }
          />
          {day.trades.trades.length > 0 ? (
            <HistoricalTradeTable
              trades={day.trades.trades.slice(0, 5)}
              compact
              onSelect={(trade) => onSelectTrade(trade)}
            />
          ) : (
            <EmptyBlock message="今天沒有可靠交易資料" />
          )}
        </Panel>
        <Panel className="system-panel">
          <PanelHeading
            eyebrow="Guardrail"
            title="系統狀態"
            action={
              <StatusBadge tone={statusTone(system.status)}>
                {system.status === "normal" ? "正常" : "注意"}
              </StatusBadge>
            }
          />
          <p className="system-message">
            {system.status === "normal"
              ? "目前沒有需要你處理的異常。"
              : "系統有需要注意的項目，請到 Operations 查看技術細節。"}
          </p>
          {system.status !== "normal" && (
            <button
              className="button button-small"
              type="button"
              onClick={() => onGoTab("operations")}
            >
              前往 Operations
            </button>
          )}
        </Panel>
      </div>
    </>
  );
}

function RangeControls({
  range,
  setRange,
  includeCustom = false,
}: {
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  includeCustom?: boolean;
}) {
  return (
    <div className="range-controls" role="group" aria-label="資料期間">
      {rangeOptions.map(([value, label]) => (
        <button
          type="button"
          key={value}
          aria-pressed={range === value}
          onClick={() => setRange(value)}
        >
          {label}
        </button>
      ))}
      {includeCustom && (
        <button
          type="button"
          aria-pressed={range === "custom"}
          onClick={() => setRange("custom")}
        >
          自訂
        </button>
      )}
    </div>
  );
}

function PerformancePanel({
  active,
  state,
  range,
  setRange,
  from,
  to,
  setFrom,
  setTo,
}: {
  active: boolean;
  state: AsyncState<HistoricalPerformanceResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  from: string;
  to: string;
  setFrom: (value: string) => void;
  setTo: (value: string) => void;
}) {
  const metrics = state.data?.metrics;
  return (
    <TabPanel id="panel-performance" tab="performance" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Performance · evidenced realized line</div>
          <h2>長期績效</h2>
          <p className="page-description">
            只統計已完成且驗證的交易；帳戶權益曲線尚未有正式資料契約。
          </p>
        </div>
        <RangeControls range={range} setRange={setRange} includeCustom />
      </div>
      {range === "custom" && (
        <div className="custom-range">
          <label htmlFor="performance-from">
            從{" "}
            <input
              id="performance-from"
              type="date"
              value={from}
              onChange={(event) => setFrom(event.target.value)}
            />
          </label>
          <label htmlFor="performance-to">
            到{" "}
            <input
              id="performance-to"
              type="date"
              value={to}
              onChange={(event) => setTo(event.target.value)}
            />
          </label>
        </div>
      )}
      {state.loading && !state.data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : state.data ? (
        <>
          <DataStatusNotice
            status={state.data.data_status}
            message={state.data.data_message}
            missingDates={state.data.missing_dates}
          />
          <section className="metrics-grid" aria-label="績效指標">
            <MetricTile
              label="區間淨損益"
              value={formatMoney(metrics?.net_realized_pnl_twd)}
              detail="已實現 − 費用"
              tone={pnlTone(metrics?.net_realized_pnl_twd)}
            />
            <MetricTile
              label="勝率"
              value={formatPercent(metrics?.win_rate)}
              detail="只算完整交易"
            />
            <MetricTile
              label="交易數"
              value={formatNumber(metrics?.total_trades)}
              detail={`${formatNumber(metrics?.partial_records)} 筆部分資料`}
            />
            <MetricTile
              label="Profit Factor"
              value={formatNumber(metrics?.profit_factor)}
              detail="有虧損紀錄才可計算"
            />
            <MetricTile
              label="平均獲利"
              value={formatMoney(metrics?.average_win_twd)}
              detail="每筆完整獲利"
              tone="positive"
            />
            <MetricTile
              label="平均虧損"
              value={formatMoney(metrics?.average_loss_twd)}
              detail="每筆完整虧損"
              tone="negative"
            />
            <MetricTile
              label="目前已實現回撤"
              value={formatMoney(metrics?.realized_drawdown_twd, false)}
              detail="只代表 realized P&L 線"
            />
            <MetricTile
              label="最大已實現回撤"
              value={formatMoney(metrics?.max_realized_drawdown_twd, false)}
              detail="帳戶回撤尚未提供"
            />
          </section>
          <Panel className="chart-panel">
            <PanelHeading
              eyebrow="Daily points"
              title="累計已實現淨損益"
              action={
                <span className="panel-note">
                  {rangeQueryLabel(state.data.range)} ·{" "}
                  {state.data.requested_from || "—"} 至{" "}
                  {state.data.requested_to || "—"}
                </span>
              }
            />
            <PerformanceChart points={state.data.daily} />
          </Panel>
          {state.data.missing_dates.length > 0 && (
            <div className="callout callout-muted">
              這段期間有 {state.data.missing_dates.length}{" "}
              天沒有保存資料；圖表不會把它們補成 0。
            </div>
          )}
          <div className="two-column-notes">
            <Panel className="slim-panel">
              <h3>目前可回答</h3>
              <ul className="plain-list">
                <li>已驗證交易的 realized P&amp;L</li>
                <li>費用、勝率與交易結果</li>
                <li>已保存 realized 線的回撤</li>
              </ul>
            </Panel>
            <Panel className="slim-panel">
              <h3>目前不能假設</h3>
              <ul className="plain-list">
                <li>帳戶資產／現金與百分比報酬</li>
                <li>正式 Equity Curve、Sharpe</li>
                <li>沒有證據的日期為 0</li>
              </ul>
            </Panel>
          </div>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function SelectRange({
  id,
  value,
  setValue,
}: {
  id: string;
  value: HistoryRange;
  setValue: (value: HistoryRange) => void;
}) {
  return (
    <select
      id={id}
      value={value}
      onChange={(event) => setValue(event.target.value as HistoryRange)}
    >
      {rangeOptions.map(([option, label]) => (
        <option value={option} key={option}>
          {label}
        </option>
      ))}
    </select>
  );
}

function TradesPanel({
  active,
  state,
  range,
  setRange,
  strategy,
  setStrategy,
  onApply,
  onSelect,
}: {
  active: boolean;
  state: AsyncState<HistoricalTradesResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
  strategy: string;
  setStrategy: (value: string) => void;
  onApply: () => void;
  onSelect: (trade: HistoricalTrade) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-trades" tab="trades" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Trade ledger</div>
          <h2>交易紀錄</h2>
          <p className="page-description">
            完整交易與部分觀察分開標示；點擊一列查看細節。
          </p>
        </div>
        <div className="filter-row">
          <label htmlFor="trades-range">
            期間
            <SelectRange id="trades-range" value={range} setValue={setRange} />
          </label>
          <label htmlFor="trades-strategy">
            策略
            <input
              id="trades-strategy"
              type="search"
              placeholder="全部策略"
              value={strategy}
              onChange={(event) => setStrategy(event.target.value)}
            />
          </label>
          <button
            className="button button-primary"
            type="button"
            onClick={onApply}
          >
            套用
          </button>
        </div>
      </div>
      {state.loading && !data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : data ? (
        <>
          <DataStatusNotice
            status={data.data_status}
            message={data.data_message}
            missingDates={data.missing_dates}
          />
          <Panel>
            <div className="table-summary">
              <span>
                {data.total_records === null
                  ? "—"
                  : `${formatNumber(data.total_records)} 筆觀察`}
              </span>
              <span className="muted">
                完整 {formatNumber(data.verified_trades)} · 部分{" "}
                {formatNumber(data.partial_records)}
              </span>
            </div>
            <HistoricalTradeTable trades={data.trades} onSelect={onSelect} />
          </Panel>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function StrategiesPanel({
  active,
  state,
  range,
  setRange,
}: {
  active: boolean;
  state: AsyncState<HistoricalStrategiesResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-strategies" tab="strategies" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Strategy pool</div>
          <h2>策略表現</h2>
          <p className="page-description">
            只列出有保存使用紀錄的策略；沒有結果不代表表現為零。
          </p>
        </div>
        <div className="filter-row single-filter">
          <label htmlFor="strategies-range">
            期間
            <SelectRange
              id="strategies-range"
              value={range}
              setValue={setRange}
            />
          </label>
        </div>
      </div>
      {state.loading && !data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : data ? (
        <>
          <DataStatusNotice
            status={data.data_status}
            message={data.data_message}
            missingDates={data.missing_dates}
          />
          <Panel>
            {data.strategies.length > 0 ? (
              <StrategyTable strategies={data.strategies} />
            ) : (
              <EmptyBlock message="目前沒有可比較的策略使用資料" />
            )}
          </Panel>
          {data.unknown_strategy_records !== null &&
            data.unknown_strategy_records > 0 && (
              <div className="callout callout-muted">
                有 {data.unknown_strategy_records}{" "}
                筆交易沒有可靠的策略身分，因此沒有放進策略比較。
              </div>
            )}
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function StrategyTable({ strategies }: { strategies: StrategyPerformance[] }) {
  return (
    <div className="table-wrap">
      <table className="data-table strategies-table" aria-label="策略表現">
        <thead>
          <tr>
            <th>策略</th>
            <th>使用次數</th>
            <th>完整交易</th>
            <th>損益</th>
            <th>勝率</th>
            <th>回撤</th>
            <th>最近使用</th>
          </tr>
        </thead>
        <tbody>
          {strategies.map((strategy) => (
            <tr
              key={`${strategy.strategy_id}-${strategy.strategy_version ?? "unknown"}`}
            >
              <td>
                <strong>{strategy.strategy_id || "未確認"}</strong>
                {strategy.strategy_version && (
                  <span className="table-subline">
                    {strategy.strategy_version}
                  </span>
                )}
              </td>
              <td>{formatNumber(strategy.usage_count)}</td>
              <td>
                {formatNumber(strategy.verified_trades)}
                <span className="table-subline">
                  部分 {formatNumber(strategy.partial_records)}
                </span>
              </td>
              <td className={`pnl-${pnlTone(strategy.net_realized_pnl_twd)}`}>
                {formatMoney(strategy.net_realized_pnl_twd)}
              </td>
              <td>{formatPercent(strategy.win_rate)}</td>
              <td>{formatMoney(strategy.max_realized_drawdown_twd, false)}</td>
              <td>{formatTime(strategy.last_used_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function OperationsPanel({
  active,
  state,
  range,
  setRange,
}: {
  active: boolean;
  state: AsyncState<HistoricalOperationsResponse>;
  range: HistoryRange;
  setRange: (range: HistoryRange) => void;
}) {
  const data = state.data;
  return (
    <TabPanel id="panel-operations" tab="operations" active={active}>
      <div className="page-heading">
        <div>
          <div className="eyebrow">Operations · technical drill-down</div>
          <h2>執行流程</h2>
          <p className="page-description">
            這裡才顯示技術事件與錯誤代碼；首頁只保留白話狀態。
          </p>
        </div>
        <div className="filter-row single-filter">
          <label htmlFor="operations-range">
            期間
            <SelectRange
              id="operations-range"
              value={range}
              setValue={setRange}
            />
          </label>
        </div>
      </div>
      {state.loading && !data ? (
        <LoadingBlock />
      ) : state.error ? (
        <ErrorBlock message={state.error} />
      ) : data ? (
        <>
          <DataStatusNotice
            status={data.data_status}
            message={data.data_message}
            missingDates={data.missing_dates}
          />
          <Panel>
            <div className="table-summary">
              <span>
                {data.total_records === null
                  ? "—"
                  : `${formatNumber(data.total_records)} 個流程事件`}
              </span>
              <span className="muted">技術錯誤只在此處展開</span>
            </div>
            <OperationTable events={data.events} />
          </Panel>
        </>
      ) : (
        <EmptyBlock />
      )}
    </TabPanel>
  );
}

function TradeDialog({
  trade,
  onClose,
}: {
  trade: HistoricalTrade | null;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (trade && !dialog.open) dialog.showModal();
    if (!trade && dialog.open) dialog.close();
  }, [trade]);
  return (
    <dialog
      ref={ref}
      className="trade-dialog"
      onCancel={onClose}
      onClose={onClose}
      aria-labelledby="trade-dialog-title"
    >
      <div className="dialog-heading">
        <div>
          <div className="eyebrow">Trade detail</div>
          <h2 id="trade-dialog-title">交易明細</h2>
        </div>
        <button
          className="icon-button"
          type="button"
          aria-label="關閉交易明細"
          onClick={onClose}
        >
          ×
        </button>
      </div>
      {trade && (
        <>
          <div className="dialog-status">
            <StatusBadge
              tone={trade.verified ? statusTone(trade.result) : "warning"}
            >
              {trade.verified ? humanize(trade.result) : "部分資料"}
            </StatusBadge>
            <span>
              {trade.trading_date} · {trade.cycle_id}
            </span>
          </div>
          <DetailList
            items={[
              [
                "策略",
                trade.strategy_id
                  ? `${trade.strategy_id}${trade.strategy_version ? ` · ${trade.strategy_version}` : ""}`
                  : "—",
              ],
              [
                "商品／合約",
                `${trade.product ?? "—"}${trade.contract ? ` · ${trade.contract}` : ""}`,
              ],
              ["方向", humanize(trade.direction ?? trade.side)],
              [
                "數量",
                trade.quantity === null
                  ? "—"
                  : `${formatNumber(trade.quantity)} 口`,
              ],
              [
                "進場",
                `${formatTime(trade.entry_at)} · ${formatNumber(trade.entry_price_twd)}`,
              ],
              [
                "出場",
                `${formatTime(trade.exit_at)} · ${formatNumber(trade.exit_price_twd)}`,
              ],
              ["已實現損益", formatMoney(trade.realized_pnl_twd)],
              ["費用", formatMoney(trade.fee_twd, false)],
              ["資料來源", humanize(trade.source)],
            ]}
          />
          <p className="dialog-note">
            {trade.verified
              ? "這筆交易由可驗證的 Runtime audit 組成。"
              : "這筆是觀察紀錄，缺少完整成交證據；不納入績效統計。"}
          </p>
        </>
      )}
    </dialog>
  );
}

export default App;
