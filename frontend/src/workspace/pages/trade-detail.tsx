import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { CodeLabel, EmptyBlock, Facts, PnlTag, StatusBadge, Tabs, TradeResult } from "../../components";
import {
  formatClock, formatMoney, formatNumber, formatSignedNumber, formatTime, grossPoints, humanize, pnlClass, positionKind, sideName, sideSign, statusTone, strategyLabel,
} from "../../format";
import { markReasonText, markTimeNote } from "../../mark-reason";
import type { HistoricalTrade, SessionOrderView, TradingSessionView } from "../../types";

// FreqUI's trade detail and the session facts it is built from: the home page's
// 交易明細 panel, the trades page's side panel and, on phones, the dialog.

const missingFieldLabels: Record<string, string> = {
  strategy_id: "策略身分", strategy_version: "策略版本", product: "商品", contract: "合約", side: "買賣別", direction: "方向", quantity: "數量",
  entry_at: "進場時間", entry_price_twd: "進場成交價", exit_at: "出場時間", exit_price_twd: "出場成交價",
  realized_pnl_twd: "已實現損益", fee_twd: "交易費用", net_pnl_twd: "扣費後淨損益", result: "交易結果", verified_execution_evidence: "可核對的完整成交資料",
  trading_date: "交易日", entry_trading_date: "進場交易日", exit_trading_date: "出場交易日", entry_recorded_at: "進場記錄時間", exit_reason: "出場原因",
  "exit_trading_date.late_confirmation": "平倉晚一個 cycle 才確認（仍算在委託當天）", "exit_trading_date.fill_session_mismatch": "成交時段與委託交易日不符",
  "exit_trading_date.calendar_unavailable": "缺交易日曆，無法核對出場交易日", "exit_trading_date.intent_cycle_unparsable": "平倉委託的交易日無法辨識",
  "portfolio.ledger_integrity": "帳本完整性未通過驗證",
};

// The fields this trade's record does not have, always shown. The names flow as text
// so line breaking never starts a line with "、"; an unfamiliar field name is shown
// as-is rather than given a meaning. A partial record that lists no field is not
// called complete.
export function MissingFields({ trade }: { trade: HistoricalTrade }) {
  const fields = [...new Set(trade.unknown_fields)];
  return (
    <p className="missing-fields" data-testid="missing-fields">
      <span className="missing-label">缺漏欄位：</span>
      {fields.length ? fields.map((field, index) => <span key={field} className="missing-field">{index > 0 && "、"}{missingFieldLabels[field] ?? <code className="technical-code">{field}</code>}</span>)
        : trade.verified ? <strong>無</strong> : <strong>未列出（缺少完整成交證據）</strong>}
    </p>
  );
}

// A fill as "time · price"; a fill with neither is one —.
const fill = (at: string | null, price: number | null) => (at === null && price === null ? "—" : `${formatTime(at)} · ${formatNumber(price)}`);

// The "一般" part of a closed trade: TWD is net of fees, points are gross, so the two
// are separate rows rather than one number in two units.
export function TradeFacts({ trade }: { trade: HistoricalTrade }) {
  const points = grossPoints(sideSign(trade.direction ?? trade.side), trade.entry_price_twd, trade.exit_price_twd);
  return (
    <>
      <div className="detail-status">
        <TradeResult trade={trade} />
        <span>{trade.trading_date} · {trade.cycle_id}</span>
      </div>
      <Facts
        className="detail-facts"
        rows={[
          { name: "策略", value: strategyLabel(trade.strategy_id, trade.strategy_version) },
          { name: "商品／合約", value: `${trade.product ?? "—"}${trade.contract ? ` · ${trade.contract}` : ""}` },
          { name: "方向", value: humanize(trade.direction ?? trade.side) },
          { name: "數量", value: trade.quantity === null ? "—" : `${formatNumber(trade.quantity)} 口` },
          { name: "進場", value: fill(trade.entry_at, trade.entry_price_twd), note: trade.entry_at === null && trade.entry_authorized_at ? "成交時間未記錄；Risk 授權 " + formatTime(trade.entry_authorized_at) : undefined },
          { name: "出場", value: fill(trade.exit_at, trade.exit_price_twd), note: trade.exit_at === null && trade.exit_price_twd === null ? "未記錄出場" : undefined },
          { name: "點數（扣費前）", value: <span className={pnlClass(points)}>{points === null ? "—" : formatSignedNumber(points) + " 點"}</span> },
          { name: "已實現損益", value: <span className={pnlClass(trade.realized_pnl_twd)}>{formatMoney(trade.realized_pnl_twd)}</span> },
          { name: "費用", value: formatMoney(trade.fee_twd, false) },
          { name: "扣費後淨損益", value: <PnlTag value={trade.net_pnl_twd} /> },
          { name: "資料來源", value: humanize(trade.source) },
        ]}
      />
      <p className="detail-note">
        {trade.lifecycle === "open"
          ? "尚未平倉；平倉並確認成交後才計入績效統計。"
          : trade.verified
            ? trade.source === "portfolio_ledger" ? "這筆交易由 Portfolio 帳本已確認的進出場組成。" : "這筆交易由可驗證的 Runtime audit 組成。"
            : "這筆是觀察紀錄，缺少完整成交證據；不納入績效統計。"}
      </p>
    </>
  );
}

// A modal detail (the trade table's drill-down; on phones, the home page's trade
// detail). Escape, the close button and the backdrop's cancel all close it.
export function DetailDialog({ open, title, onClose, children }: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog ref={ref} className="detail-dialog" onCancel={onClose} onClose={onClose} aria-labelledby={titleId}>
      <div className="panel-bar dialog-bar">
        <div className="panel-title"><h2 id={titleId}>{title}</h2></div>
        <div className="panel-action">
          <button className="nav-icon-button dialog-close" type="button" aria-label={"關閉" + title} onClick={onClose}>×</button>
        </div>
      </div>
      {open && <div className="dialog-body">{children}</div>}
    </dialog>
  );
}

// Session facts shared by the position table and the detail.
export const positionSideText = (direction: string | null) => sideName(direction) ?? "—";
export const sessionStrategyText = (session: TradingSessionView) => strategyLabel(session.strategy?.id, session.strategy?.version);

export function distanceText(session: TradingSessionView): string {
  return session.distance_to_stop_points === null ? "—" : `${formatNumber(session.distance_to_stop_points)} 點`;
}

// The open position's unrealized P&L. When the server withholds it (mark_reason), it
// is UNKNOWN with that reason, never a number and never 0; a shown value names the
// mark that prices it.
export function unrealizedFact(session: TradingSessionView): { text: string; note: string | null; value: number | null } {
  const position = session.position;
  const value = position.unrealized_pnl_twd;
  if (value !== null) return { text: formatMoney(value), note: markTimeNote(position.mark_captured_at, position.mark_basis), value };
  const reason = markReasonText(position.mark_reason, position.mark_captured_at, position.mark_basis);
  return reason === null ? { text: "—", note: null, value: null } : { text: "UNKNOWN", note: reason, value: null };
}

// From the entry to the position's evidence time, never past now (a clock ahead of
// the reader's records an as_of after now).
export function holdingDuration(session: TradingSessionView): string {
  if (!session.holding_since) return "—";
  const start = new Date(session.holding_since).getTime();
  const now = Date.now();
  const end = Math.min(session.position.as_of ? new Date(session.position.as_of).getTime() : now, now);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "—";
  const minutes = Math.floor((end - start) / 60_000);
  if (minutes < 60) return `${minutes} 分鐘`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`;
  return `${Math.floor(minutes / 1440)} 天 ${Math.floor((minutes % 1440) / 60)} 小時`;
}

export function nextActionLabel(session: TradingSessionView): string {
  const base = humanize(session.next_expected_action);
  if (session.next_expected_action === "stop_or_eod_flat" && session.eod_flat_at) {
    return `${base} ${formatClock(session.eod_flat_at)}`;
  }
  return base;
}

export function booleanLabel(value: boolean | null, yes: string, no: string): string {
  if (value === null) return "尚未確認";
  return value ? yes : no;
}

/** What the trade detail shows: the selected trade, else the open position, else why there is none. */
export type DetailSubject =
  | { kind: "trade"; trade: HistoricalTrade }
  | { kind: "position" }
  | { kind: "flat" }
  | { kind: "unknown" };

// The day's newest trade first (FreqUI opens the current trade), then the open
// position. An unverified zero is not flat, so its detail is unknown.
export function defaultSubject(trades: HistoricalTrade[], session: TradingSessionView): DetailSubject {
  if (trades.length) return { kind: "trade", trade: trades[0] };
  const kind = positionKind(session.position);
  return kind === "open" ? { kind: "position" } : kind === "flat" ? { kind: "flat" } : { kind: "unknown" };
}

type DetailTab = "general" | "stop" | "orders";

// FreqUI's trade detail: 一般 | 停損 (with the distance to the stop) | 委託 [n], and for a
// closed trade the fields its record is missing. Stop and orders come from the date's
// trading session; while that is not read (the trades page reads it per trade), they
// say so instead of showing an empty list. `ordersNote` says when the list is only
// part of the session's orders.
export function TradeDetail({ subject, session, dayLabel, sessionNote = null, ordersNote = null }: {
  subject: DetailSubject;
  session: TradingSessionView | null;
  dayLabel: string;
  sessionNote?: string | null;
  ordersNote?: string | null;
}) {
  const [tab, setTab] = useState<DetailTab>("general");
  const unread = <p className="panel-pad detail-empty"><strong>—</strong><span>{sessionNote ?? "沒有當日 Session 紀錄"}</span></p>;
  return <>
    <Tabs label="交易明細" active={tab} onSelect={setTab} className="detail-tabs"
      items={[{ id: "general", label: "一般" }, { id: "stop", label: "停損" }, { id: "orders", label: `委託 [${session ? session.orders.length : "—"}]` }]}>
      {tab === "general" ? <div className="panel-pad">{subject.kind === "trade" ? <TradeFacts trade={subject.trade} /> : session ? <SubjectGeneral subject={subject} session={session} dayLabel={dayLabel} /> : unread}</div>
        : !session ? unread
        : tab === "stop" ? <div className="panel-pad"><StopFacts session={session} /></div>
        : <SessionOrders orders={session.orders} note={ordersNote} />}
    </Tabs>
    {subject.kind === "trade" && <MissingFields trade={subject.trade} />}
  </>;
}

function SubjectGeneral({ subject, session, dayLabel }: { subject: Exclude<DetailSubject, { kind: "trade" }>; session: TradingSessionView; dayLabel: string }) {
  if (subject.kind === "unknown") return <p className="detail-empty"><strong>部位 UNKNOWN</strong><span>尚未取得已核對的部位，不能判斷{dayLabel}是否有持倉（不是空手）。</span></p>;
  if (subject.kind === "flat") return <p className="detail-empty"><strong>{dayLabel}沒有交易，也沒有持倉</strong><span>執行狀態：{humanize(session.state)}。</span></p>;
  const position = session.position;
  const unrealized = unrealizedFact(session);
  return (
    <>
      <Facts className="detail-facts" rows={[
        { name: "策略", value: sessionStrategyText(session) },
        { name: "合約", value: `${position.product ?? "—"} · ${position.contract ?? "合約未確認"}` },
        { name: "部位", value: position.contracts === null ? "—" : `${Math.abs(position.contracts)} 口 · ${positionSideText(position.direction)}`, note: position.verified ? undefined : "未核對" },
        { name: "進場價", value: formatNumber(position.entry_price_twd) },
        { name: "最近價格", value: formatNumber(position.current_price_twd), note: position.as_of ? formatTime(position.as_of) + (position.verified ? " 核對" : " 回報 · 未核對") : "核對時間未確認" },
        { name: "券商回報未實現", value: <span className={pnlClass(unrealized.value)}>{unrealized.text}</span>, note: unrealized.note ?? undefined },
        { name: "持有", value: holdingDuration(session) },
        { name: "執行狀態", value: humanize(session.state), note: "下一個時點：" + nextActionLabel(session) },
      ]} />
      <p className="detail-note">尚未平倉；平倉並核對後，這裡改成那筆交易的明細。</p>
    </>
  );
}

function StopFacts({ session }: { session: TradingSessionView }) {
  const risk = session.risk;
  const position = session.position;
  const exit = [...session.orders].reverse().find((order) => order.effect === "exit");
  return (
    <>
      <Facts className="detail-facts" rows={[
        { name: "停損價", value: formatNumber(position.stop_price_twd), note: position.stop_price_twd !== null ? undefined : positionKind(position) === "flat" ? "已平倉，部位不再保留停損價" : "停損價未確認" },
        { name: "目前距停損", value: distanceText(session), note: session.distance_to_stop_points === null ? "只在持倉中、且有最近價格與停損價時計算" : undefined },
        { name: "停損保護", value: booleanLabel(risk.stop_active, "已啟用", "未啟用") },
        { name: "計畫損失上限", value: formatMoney(risk.maximum_planned_loss_twd, false) },
        { name: "出場原因", value: exit ? <CodeLabel code={exit.exit_reason} /> : "—", note: exit ? formatTime(exit.confirmed_at ?? exit.submitted_at) : "沒有出場委託紀錄" },
        { name: "證據時間", value: formatTime(risk.as_of) },
      ]} />
      <p className="detail-note">停損來自當日交易 Session 的最新狀態，不是每筆交易各自保存的值。</p>
    </>
  );
}

const orderIdLength = { full: 22, head: 12, tail: 7 };
function shortOrderID(value: string): string {
  if (value.length <= orderIdLength.full) return value;
  return `${value.slice(0, orderIdLength.head)}…${value.slice(-orderIdLength.tail)}`;
}

function SessionOrders({ orders, note }: { orders: SessionOrderView[]; note: string | null }) {
  if (orders.length === 0) return <EmptyBlock message={note ?? "這個交易日沒有可靠的委託紀錄"} />;
  return (
    <>
      {note && <p className="panel-pad tab-note orders-note">{note}</p>}
      <table className="data-table session-orders-table" aria-label="當日委託與成交">
        <thead>
          <tr>
            <th>階段</th><th>時間</th><th>委託</th><th>方向</th><th>數量</th><th>類型</th><th>價格</th><th>狀態</th>
          </tr>
        </thead>
        <tbody>
          {orders.map((order) => (
            <tr key={order.client_order_id}>
              <td data-label="階段">{order.effect === "exit" ? "出場" : "進場"}</td>
              <td data-label="時間">{formatTime(order.confirmed_at ?? order.submitted_at)}</td>
              <td data-label="委託" className="order-id" title={order.client_order_id}>{shortOrderID(order.client_order_id)}</td>
              <td data-label="方向">{humanize(order.side)}</td>
              <td data-label="數量">{order.quantity === null ? "—" : formatNumber(order.quantity)}</td>
              <td data-label="類型">{order.price_type ?? "—"}</td>
              <td data-label="價格">{formatNumber(order.fill_price_twd ?? order.limit_price_twd)}</td>
              <td data-label="狀態"><StatusBadge tone={statusTone(order.status)}>{humanize(order.status)}</StatusBadge></td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
