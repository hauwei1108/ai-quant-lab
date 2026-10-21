import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type {
  HistoricalTrade,
  APIDataStatus,
  TimelineEvent,
  TimelineStage,
} from "./types";
import {
  codeLabel,
  dataStatusLabel,
  formatClock,
  formatDate,
  formatMoney,
  formatNumber,
  humanize,
  pnlClass,
  statusTone,
  strategyLabel,
} from "./format";
import type { StatusTone } from "./workspace/page-status";

export type GridSpan = 3 | 4 | 6 | 8 | 12;
/** Fixed panel height in 50px units, as in FreqUI's grid; omit to follow the content. */
export type PanelHeight = 5 | 6 | 7 | 8 | 10;

// FreqUI panel chrome: a centred grey title bar over a 1px frame. On wide screens
// a fixed height keeps rows aligned and the content scrolls inside the frame;
// on phones the frame follows its content. Children of a .grid span the 12-column
// grid, which collapses to 6 and 1 columns.
export function Panel({
  title,
  info,
  action,
  children,
  className = "",
  span = 12,
  height,
  section,
  pad = false,
  flush = false,
}: {
  title: string;
  /** A longer explanation, opened from the ⓘ in the title bar. */
  info?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
  span?: GridSpan;
  height?: PanelHeight;
  section?: string;
  /** Text content gets an inner margin; tables stay flush to the frame. */
  pad?: boolean;
  /** Lay the body out as a column so a chart can take the remaining height. */
  flush?: boolean;
}) {
  const titleId = useId();
  const infoId = useId();
  const [infoOpen, setInfoOpen] = useState(false);
  const classes = ["panel", "span-" + span, height ? "h-" + height : "", className].filter(Boolean).join(" ");
  return (
    <article className={classes} aria-labelledby={titleId} data-section={section}>
      <header className="panel-bar">
        <div className="panel-title">
          <h3 id={titleId}>{title}</h3>
          {info && (
            <button type="button" className="info-button" aria-label={"說明：" + title} aria-expanded={infoOpen}
              aria-controls={infoOpen ? infoId : undefined} title={info} onClick={() => setInfoOpen((open) => !open)}
              onKeyDown={(event) => closeOnEscape(event, infoOpen, () => setInfoOpen(false))}>ⓘ</button>
          )}
        </div>
        {action && <div className="panel-action">{action}</div>}
      </header>
      <div className={"panel-body" + (pad ? " panel-pad" : "") + (flush ? " panel-column" : "")}>
        {info && infoOpen && <p id={infoId} className="info-text panel-info">{info}</p>}
        {children}
      </div>
    </article>
  );
}

// Escape on an open ⓘ closes only that explanation: it must not also close a dialog
// around it (the dialog's own Escape is the keydown's default action).
function closeOnEscape(event: KeyboardEvent, open: boolean, close: () => void) {
  if (event.key !== "Escape" || !open) return;
  event.preventDefault();
  event.stopPropagation();
  close();
}

// An inline ⓘ for a longer explanation: hover shows it (title); a click, tap, Enter
// or Space opens it below the line and Escape closes it. The text is a sibling of
// the button, so in a wrapping flex line it takes a row of its own.
export function InfoTip({ text, label = "說明" }: { text: string; label?: string }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  return (
    <>
      <button type="button" className="info-button" aria-label={label} aria-expanded={open} aria-controls={open ? id : undefined}
        title={text} onClick={() => setOpen((value) => !value)}
        onKeyDown={(event) => closeOnEscape(event, open, () => setOpen(false))}>ⓘ</button>
      {open && <span id={id} className="info-text">{text}</span>}
    </>
  );
}

export interface TabItem<T extends string> {
  id: T;
  label: ReactNode;
}

// FreqUI's tab strip (WAI-ARIA tabs with automatic activation): arrow keys, Home and
// End move between tabs. Only the active tab's content is mounted.
export function Tabs<T extends string>({ label, items, active, onSelect, className = "", children }: {
  label: string;
  items: Array<TabItem<T>>;
  active: T;
  onSelect: (id: T) => void;
  className?: string;
  children: ReactNode;
}) {
  const prefix = useId();
  const buttons = useRef(new Map<T, HTMLButtonElement | null>());
  const move = (event: KeyboardEvent, index: number) => {
    const target = event.key === "ArrowRight" ? (index + 1) % items.length
      : event.key === "ArrowLeft" ? (index - 1 + items.length) % items.length
      : event.key === "Home" ? 0 : event.key === "End" ? items.length - 1 : -1;
    if (target < 0) return;
    event.preventDefault();
    onSelect(items[target].id);
    buttons.current.get(items[target].id)?.focus();
  };
  return (
    <div className={("tabs " + className).trim()}>
      <div className="tab-list" role="tablist" aria-label={label}>
        {items.map((item, index) => (
          <button key={item.id} ref={(element) => { buttons.current.set(item.id, element); }} type="button" role="tab" className="tab"
            id={prefix + "tab-" + item.id} aria-selected={item.id === active} aria-controls={prefix + "panel"} tabIndex={item.id === active ? 0 : -1}
            onClick={() => onSelect(item.id)} onKeyDown={(event) => move(event, index)}>{item.label}</button>
        ))}
      </div>
      <div className="tab-panel" role="tabpanel" id={prefix + "panel"} aria-labelledby={prefix + "tab-" + active} tabIndex={0}>
        {children}
      </div>
    </div>
  );
}

// A machine code shown as its Chinese label; the code itself stays one hover or
// tap away. An unknown code is shown as-is rather than given an invented meaning.
export function CodeLabel({ code }: { code: string | null | undefined }) {
  if (!code) return <>未確認</>;
  const label = codeLabel(code);
  if (!label) return <code className="technical-code">{code}</code>;
  return <span className="code-label">{label}<InfoTip text={"代碼：" + code} label={"代碼：" + label} /></span>;
}

// A label and its technical code together, for drill-down details.
export function CodeWithLabel({ code }: { code: string | null | undefined }) {
  if (!code) return <>未確認</>;
  const label = codeLabel(code);
  return label ? <>{label} <code className="technical-code">({code})</code></> : <code className="technical-code">{code}</code>;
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

export function StatusLight({ tone }: { tone: StatusTone }) {
  return <span className={"status-light tone-" + tone} aria-hidden="true" />;
}

// Net TWD with FreqUI's ▲▼ and a 2px border in the Taiwan P&L colour (profit red,
// loss green). The sign is always part of the text; unknown is a neutral —.
export function PnlTag({ value, className = "" }: { value: number | null | undefined; className?: string }) {
  return <span className={`pnl-tag ${pnlClass(value)} ${className}`.trimEnd()}>{formatMoney(value)}</span>;
}

export interface Fact {
  name: ReactNode;
  value: ReactNode;
  /** One line under the value: why it is — or where it comes from. */
  note?: ReactNode;
  info?: string;
  metric?: string;
  section?: string;
  key?: string;
}

// "Name: value" rows with the value in bold, instead of big metric tiles.
export function Facts({ rows, className = "" }: { rows: Fact[]; className?: string }) {
  return (
    <dl className={("facts " + className).trim()}>
      {rows.map((row, index) => (
        <div className="fact" key={row.key ?? (typeof row.name === "string" ? row.name : index)} data-metric={row.metric} data-section={row.section}>
          <dt>{row.name}</dt>
          <dd>
            <span className="fact-value">{row.value}</span>
            {row.info && <InfoTip text={row.info} />}
            {row.note !== undefined && <span className="fact-note">{row.note}</span>}
          </dd>
        </div>
      ))}
    </dl>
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

// The one-line evidence status of a history read; it never hides missing dates.
export function DataStatusNotice({
  status,
  message,
  missingDates = [],
}: {
  status: APIDataStatus;
  message: string;
  missingDates?: string[];
}) {
  return (
    <div className={`data-notice data-${status}`}>
      <span className="data-notice-title">{dataStatusLabel(status)}</span>
      <span>{message}</span>
      {missingDates.length > 0 && (
        <span>{missingDates.length} 個交易日無法確認</span>
      )}
    </div>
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

// The standard stages top to bottom, each with its latest recorded status and time.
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
        return (
          <li className={"timeline-step " + (event ? "is-complete" : "is-pending")} key={stage}>
            <span className="timeline-dot" aria-hidden="true">{event ? "✓" : "·"}</span>
            <span className="timeline-step-label">{stageLabels[stage]}</span>
            <span className="timeline-step-status">{event ? humanize(event.status) + " · " + formatClock(event.at) : "等待資料"}</span>
          </li>
        );
      })}
    </ol>
  );
}

// A trade result is not a session state: "flat" here means it broke even.
const resultLabels: Record<string, string> = { win: "獲利", loss: "虧損", flat: "持平" };
function tradeResultLabel(result: string | null): string {
  return result && resultLabels[result] ? resultLabels[result] : humanize(result);
}

export function TradeResult({ trade }: { trade: HistoricalTrade }) {
  return (
    <StatusBadge tone={trade.verified ? statusTone(trade.result) : "warning"}>
      {trade.verified ? tradeResultLabel(trade.result) : "部分資料"}
    </StatusBadge>
  );
}

// FreqUI trade table: centred, flush to the panel frame, the selected row in light
// teal. A selectable row is clicked anywhere; for the keyboard its date is a button
// that says which row is current. In a narrow frame (phones) each row becomes a
// two-line card (styles.css places the cells by data-col). A record without an exit
// says so rather than passing for a closed trade.
export function HistoricalTradeTable({
  trades,
  compact = false,
  onSelect,
  selectedId,
}: {
  trades: HistoricalTrade[];
  compact?: boolean;
  onSelect?: (trade: HistoricalTrade) => void;
  selectedId?: string | null;
}) {
  if (trades.length === 0) return <EmptyBlock message="這段期間沒有交易資料" />;
  return (
    <table className={`data-table trade-table ${compact ? "compact-table" : "trades-table"}`} aria-label={compact ? "最近交易" : "歷史交易"}>
      <thead>
        <tr>
          <th>日期</th>
          {!compact && <th>策略</th>}
          <th>{compact ? "商品" : "商品／合約"}</th>
          <th>方向</th>
          {!compact && <th>進場</th>}
          {!compact && <th>出場</th>}
          <th>淨損益</th>
          <th>結果</th>
        </tr>
      </thead>
      <tbody>
        {trades.map((trade) => {
          const selected = trade.id === selectedId;
          const noExit = trade.exit_at === null && trade.exit_price_twd === null;
          return (
            <tr className={(onSelect ? "clickable-row" : "") + (selected ? " is-selected" : "")} key={trade.id}
              onClick={onSelect ? () => onSelect(trade) : undefined}>
              <td data-label="日期" data-col="date">
                {onSelect
                  // The button's click (also from Enter and Space) reaches the row's handler.
                  ? <button type="button" className="row-select" aria-current={selected ? "true" : undefined}>{formatDate(trade.trading_date)}</button>
                  : formatDate(trade.trading_date)}
              </td>
              {!compact && <td data-label="策略" data-col="strategy">{strategyLabel(trade.strategy_id, trade.strategy_version)}</td>}
              <td data-label={compact ? "商品" : "商品／合約"} data-col="product">
                <span className="trade-product">{trade.product ?? "—"}</span>
                {!compact && trade.contract ? <span className="trade-contract"><span className="trade-separator"> · </span>{trade.contract}</span> : null}
              </td>
              <td data-label="方向" data-col="side">{humanize(trade.direction ?? trade.side)}</td>
              {!compact && <td data-label="進場" data-col="entry">{formatNumber(trade.entry_price_twd)}</td>}
              {!compact && <td data-label="出場" data-col="exit">{noExit ? <>— <span className="no-exit">未記錄出場</span></> : formatNumber(trade.exit_price_twd)}</td>}
              <td data-label="淨損益" data-col="pnl"><PnlTag value={trade.net_pnl_twd} /></td>
              <td data-label="結果" data-col="result"><TradeResult trade={trade} /></td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

/** The current page of a paged table; back to the first page when `scope` (the filter or period) changes. */
export function usePage(total: number, pageSize: number, scope: string): [number, (page: number) => void] {
  const [state, setState] = useState({ scope, page: 0 });
  const last = Math.max(0, Math.ceil(total / pageSize) - 1);
  const page = state.scope === scope ? Math.min(state.page, last) : 0;
  return [page, (next) => setState({ scope, page: Math.max(0, Math.min(next, last)) })];
}

// FreqUI's pager under a table, at the bottom right: the rows shown, previous, page, next.
export function Pager({ label, page, pageSize, total, onPage }: {
  label: string;
  page: number;
  pageSize: number;
  total: number;
  onPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <nav className="pager" aria-label={label}>
      <span className="pager-range">{total ? `第 ${page * pageSize + 1}–${Math.min(total, (page + 1) * pageSize)} 筆，共 ${total} 筆` : "沒有資料"}</span>
      <button type="button" className="button button-small" aria-label="上一頁" disabled={page <= 0} onClick={() => onPage(page - 1)}>‹</button>
      <span className="pager-page">{page + 1} / {pages}</span>
      <button type="button" className="button button-small" aria-label="下一頁" disabled={page >= pages - 1} onClick={() => onPage(page + 1)}>›</button>
    </nav>
  );
}

// A panel whose widget arrives with Phase 2b: the title says what it will show, the bar
// says why it is empty, and nothing is drawn in its place (no 0, no flat line).
export function PhasePanel({ title, phase = "2b", reason, span, height, section }: {
  title: string;
  phase?: string;
  reason: string;
  span?: GridSpan;
  height?: PanelHeight;
  section?: string;
}) {
  return (
    <Panel title={title} span={span} height={height} section={section} className="phase-panel" action={<StatusBadge>Phase {phase} 顯示</StatusBadge>}>
      <p className="phase-note"><strong>Phase {phase} 顯示</strong><span>{reason}</span></p>
    </Panel>
  );
}
