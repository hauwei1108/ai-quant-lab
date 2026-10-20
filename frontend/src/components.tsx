import type { ReactNode } from "react";
import type {
  HistoricalOperation,
  HistoricalTrade,
  HistoryDataStatus,
  TimelineEvent,
  TimelineStage,
} from "./types";
import {
  dataStatusLabel,
  formatDate,
  formatMoney,
  formatNumber,
  formatTime,
  humanize,
  pnlClass,
  statusTone,
} from "./format";

export type GridSpan = 3 | 4 | 6 | 8 | 12;

// Children of a .grid span the 12-column grid; the layout collapses to 6 and 1 columns.
export function Panel({
  children,
  className = "",
  labelledBy,
  span = 12,
  section,
}: {
  children: ReactNode;
  className?: string;
  labelledBy?: string;
  span?: GridSpan;
  section?: string;
}) {
  return (
    <article className={`panel span-${span} ${className}`} aria-labelledby={labelledBy} data-section={section}>
      {children}
    </article>
  );
}

export function PanelHeading({
  eyebrow,
  title,
  action,
}: {
  eyebrow?: string;
  title: string;
  action?: ReactNode;
}) {
  return (
    <div className="panel-heading">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h3>{title}</h3>
      </div>
      {action}
    </div>
  );
}

export function StatusBadge({
  children,
  tone = "neutral",
}: {
  children: ReactNode;
  tone?: "positive" | "negative" | "warning" | "neutral";
}) {
  return <span className={`status-badge status-${tone}`}>{children}</span>;
}

export function MetricTile({
  label,
  value,
  detail,
  pnl,
  span = 3,
  metric,
  section,
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  /** Pass the P&L number to colour the value (profit red, loss green); omit for non-P&L values. */
  pnl?: number | null;
  span?: GridSpan;
  metric?: string;
  section?: string;
}) {
  return (
    <article className={`metric-tile span-${span}`} data-metric={metric} data-section={section}>
      <div className="metric-label">{label}</div>
      <div className={`metric-value ${pnl === undefined ? "" : pnlClass(pnl)}`}>{value}</div>
      {detail !== undefined && <div className="metric-detail">{detail}</div>}
    </article>
  );
}

export function LoadingBlock({ message = "載入中…" }: { message?: string }) {
  return (
    <div className="state-block" role="status" aria-live="polite">
      <span className="loader" aria-hidden="true"></span>
      {message}
    </div>
  );
}

export function ErrorBlock({
  onRetry,
  message = "目前無法讀取資料",
}: {
  onRetry?: () => void;
  message?: string;
}) {
  const retry = onRetry ?? (() => window.location.reload());
  return (
    <div className="state-block state-error" role="alert">
      <span>{message}</span>
      <button className="button button-small" type="button" onClick={retry}>
        再試一次
      </button>
    </div>
  );
}

export function EmptyBlock({
  message = "這段期間沒有可用資料",
}: {
  message?: string;
}) {
  return <div className="state-block state-empty">{message}</div>;
}

export function DataStatusNotice({
  status,
  message,
  missingDates = [],
}: {
  status: HistoryDataStatus;
  message: string;
  missingDates?: string[];
}) {
  return (
    <div className={`data-notice data-${status}`}>
      <span className="data-notice-title">{dataStatusLabel(status)}</span>
      <span>{message}</span>
      {missingDates.length > 0 && (
        <span>{missingDates.length} 個日曆日無紀錄（包含非交易日）</span>
      )}
    </div>
  );
}

export function DetailList({ items }: { items: Array<[string, ReactNode]> }) {
  return (
    <dl className="detail-list">
      {items.map(([name, value]) => (
        <div className="detail-row" key={name}>
          <dt>{name}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const stageLabels: Record<TimelineStage, string> = {
  preparation: "資料準備",
  runtime: "交易程序",
  decision: "決策",
  gap_check: "缺口檢查",
  risk: "風險",
  order: "委託",
  fill: "成交",
  exit: "出場",
  eod: "收盤安全",
  reconcile: "對帳",
};

export function TimelineSteps({
  expected,
  events,
}: {
  expected: TimelineStage[];
  events: TimelineEvent[];
}) {
  const latest = new Map<TimelineStage, TimelineEvent>();
  for (const event of events) latest.set(event.stage, event);
  return (
    <ol className="timeline-steps">
      {expected.map((stage) => {
        const event = latest.get(stage);
        const complete = Boolean(event);
        return (
          <li
            className={`timeline-step ${complete ? "is-complete" : "is-pending"}`}
            key={stage}
          >
            <span className="timeline-dot" aria-hidden="true">
              {complete ? "✓" : "·"}
            </span>
            <span className="timeline-step-label">{stageLabels[stage]}</span>
            <span className="timeline-step-status">
              {complete ? humanize(event?.status) : "等待資料"}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function HistoricalTradeTable({
  trades,
  compact = false,
  onSelect,
}: {
  trades: HistoricalTrade[];
  compact?: boolean;
  onSelect?: (trade: HistoricalTrade) => void;
}) {
  if (trades.length === 0) return <EmptyBlock message="這段期間沒有交易資料" />;
  return (
    <div className="table-wrap">
      <table
        className={`data-table ${compact ? "compact-table" : ""}`}
        aria-label={compact ? "最近交易" : "歷史交易"}
      >
        <thead>
          <tr>
            {compact ? (
              <>
                <th>日期</th>
                <th>方向</th>
                <th>商品</th>
                <th>結果</th>
              </>
            ) : (
              <>
                <th>日期</th>
                <th>策略</th>
                <th>商品／合約</th>
                <th>方向</th>
                <th>進場</th>
                <th>出場</th>
                <th>淨損益</th>
                <th>結果</th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {trades.map((trade) => (
            <tr
              className="clickable-row"
              key={trade.id}
              tabIndex={onSelect ? 0 : undefined}
              onClick={() => onSelect?.(trade)}
              onKeyDown={(event) => {
                if (onSelect && (event.key === "Enter" || event.key === " ")) {
                  event.preventDefault();
                  onSelect(trade);
                }
              }}
            >
              {compact ? (
                <>
                  <td>{formatDate(trade.trading_date)}</td>
                  <td>{humanize(trade.direction ?? trade.side)}</td>
                  <td>{trade.product ?? "—"}</td>
                  <td>
                    <StatusBadge
                      tone={
                        trade.verified ? statusTone(trade.result) : "warning"
                      }
                    >
                      {trade.verified ? humanize(trade.result) : "部分資料"}
                    </StatusBadge>
                  </td>
                </>
              ) : (
                <>
                  <td>{formatDate(trade.trading_date)}</td>
                  <td>
                    {trade.strategy_id
                      ? `${trade.strategy_id}${trade.strategy_version ? ` · ${trade.strategy_version}` : ""}`
                      : "—"}
                  </td>
                  <td>
                    {trade.product ?? "—"}
                    {trade.contract ? ` · ${trade.contract}` : ""}
                  </td>
                  <td>{humanize(trade.direction ?? trade.side)}</td>
                  <td>
                    {trade.entry_price_twd === null
                      ? "—"
                      : formatNumber(trade.entry_price_twd)}
                  </td>
                  <td>
                    {trade.exit_price_twd === null
                      ? "—"
                      : formatNumber(trade.exit_price_twd)}
                  </td>
                  <td className={pnlClass(trade.net_pnl_twd)}>
                    {formatMoney(trade.net_pnl_twd)}
                  </td>
                  <td>
                    <StatusBadge
                      tone={
                        trade.verified ? statusTone(trade.result) : "warning"
                      }
                    >
                      {trade.verified ? humanize(trade.result) : "部分資料"}
                    </StatusBadge>
                  </td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function OperationTable({ events }: { events: HistoricalOperation[] }) {
  if (events.length === 0) return <EmptyBlock message="這段期間沒有流程事件" />;
  return (
    <div className="table-wrap">
      <table className="data-table operations-table" aria-label="歷史執行流程">
        <thead>
          <tr>
            <th>時間</th>
            <th>階段</th>
            <th>狀態</th>
            <th>來源</th>
            <th>技術代碼</th>
          </tr>
        </thead>
        <tbody>
          {events.map((event) => (
            <tr key={`${event.id}-${event.at}`}>
              <td>{formatTime(event.at)}</td>
              <td>{humanize(event.stage)}</td>
              <td>
                <StatusBadge tone={statusTone(event.status)}>
                  {event.human_status || humanize(event.status)}
                </StatusBadge>
              </td>
              <td>{humanize(event.source)}</td>
              <td
                className={event.error_code ? "technical-code" : "muted-cell"}
              >
                {event.error_code || "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
