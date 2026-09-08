import type { ReactNode } from "react";
import type {
  HistoricalOperation,
  HistoricalTrade,
  HistoryDataStatus,
  PerformancePoint,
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
  pnlTone,
  statusTone,
} from "./format";

export function Panel({
  children,
  className = "",
  labelledBy,
}: {
  children: ReactNode;
  className?: string;
  labelledBy?: string;
}) {
  return (
    <article className={`panel ${className}`} aria-labelledby={labelledBy}>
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
  tone = "neutral",
  className = "",
}: {
  label: string;
  value: ReactNode;
  detail?: ReactNode;
  tone?: "positive" | "negative" | "warning" | "neutral";
  className?: string;
}) {
  return (
    <article className={`metric-tile ${className}`}>
      <div className="metric-label">{label}</div>
      <div className={`metric-value ${tone}`}>{value}</div>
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

export function PerformanceChart({ points }: { points: PerformancePoint[] }) {
  const known = points
    .map((point, index) => ({ point, index }))
    .filter(
      ({ point }) =>
        point.cumulative_net_realized_pnl_twd !== null &&
        point.cumulative_net_realized_pnl_twd !== undefined,
    );
  if (known.length === 0)
    return <EmptyBlock message="目前沒有可靠的損益曲線資料" />;
  const width = 760;
  const height = 270;
  const left = 54;
  const right = 20;
  const top = 22;
  const bottom = 42;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const values = known.map(
    ({ point }) => point.cumulative_net_realized_pnl_twd as number,
  );
  const min = Math.min(0, ...values);
  const max = Math.max(0, ...values);
  const spread = max - min || 1;
  const x = (index: number) =>
    left +
    (points.length <= 1
      ? plotWidth / 2
      : (index / (points.length - 1)) * plotWidth);
  const y = (value: number) => top + ((max - value) / spread) * plotHeight;
  let path = "";
  let previousIndex = -2;
  for (const { point, index } of known) {
    const value = point.cumulative_net_realized_pnl_twd as number;
    path +=
      index === previousIndex + 1
        ? ` L ${x(index)} ${y(value)}`
        : ` M ${x(index)} ${y(value)}`;
    previousIndex = index;
  }
  return (
    <div className="chart-frame">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label="累計已實現淨損益曲線"
        preserveAspectRatio="none"
      >
        <line
          className="chart-gridline"
          x1={left}
          x2={width - right}
          y1={y(0)}
          y2={y(0)}
        />
        <line
          className="chart-axis"
          x1={left}
          x2={left}
          y1={top}
          y2={height - bottom}
        />
        <path className="chart-line" d={path} />
        <text className="chart-label" x="8" y={y(max) + 4}>
          {formatMoney(max, false)}
        </text>
        <text className="chart-label" x="8" y={y(min) + 4}>
          {formatMoney(min, false)}
        </text>
        {known.map(({ point, index }) => (
          <circle
            className={`chart-point ${pnlTone(point.cumulative_net_realized_pnl_twd)}`}
            key={`${point.trading_date}-${index}`}
            cx={x(index)}
            cy={y(point.cumulative_net_realized_pnl_twd as number)}
            r="4"
          >
            <title>{`${formatDate(point.trading_date)} ${formatMoney(point.cumulative_net_realized_pnl_twd)}`}</title>
          </circle>
        ))}
        <text className="chart-date chart-date-start" x={left} y={height - 12}>
          {formatDate(points[0]?.trading_date)}
        </text>
        <text
          className="chart-date chart-date-end"
          x={width - right}
          y={height - 12}
        >
          {formatDate(points[points.length - 1]?.trading_date)}
        </text>
      </svg>
    </div>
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
                  <td className={`pnl-${pnlTone(trade.net_pnl_twd)}`}>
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
