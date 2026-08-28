import {
  DetailList,
  EmptyBlock,
  ErrorBlock,
  HistoricalTradeTable,
  LoadingBlock,
  MetricTile,
  Panel,
  PanelHeading,
  PerformanceChart,
  StatusBadge,
  TimelineSteps,
} from "../../components";
import {
  formatMoney,
  formatNumber,
  formatTime,
  humanize,
  pnlTone,
  statusTone,
} from "../../format";
import type {
  HistoricalDayResponse,
  HistoricalPerformanceResponse,
  HistoricalTrade,
} from "../../types";
import type { AsyncState, Tab } from "../types";
import { metricValue, TabPanel } from "../page-primitives";

export function OverviewPanel({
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
