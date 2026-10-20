import { useState } from "react";
import { SessionPriceChart } from "../../charts/session-price-chart";
import { CodeLabel, EmptyBlock, Facts, HistoricalTradeTable, Panel, StatusBadge, StatusLight, Tabs } from "../../components";
import { formatClock, formatMoney, formatNumber, formatShortDate, formatTime, humanize, pnlClass, statusTone, strategyName } from "../../format";
import { routeHash } from "../../router";
import type { DecisionSummary, HistoricalTrade, SessionOrderView, SessionRiskView, TradingSessionView } from "../../types";
import { MissingFields, TradeFacts } from "./trade-detail";

// FreqUI's chart pane. It stays on a day without price marks, so the toolbar and the
// one-line reason are visible instead of a missing panel.
export function PriceChartPanel(props: {
  session: TradingSessionView;
  decision: DecisionSummary | null | undefined;
  trades: HistoricalTrade[];
  tradingDate: string;
  isToday: boolean;
}) {
  return (
    <Panel title="價格圖" flush section="price" className="price-panel">
      <SessionPriceChart {...props} />
    </Panel>
  );
}

const sideLabel = (direction: string | null) => (direction === "short" ? "空單" : direction === "long" ? "多單" : "—");
const strategyText = (session: TradingSessionView) =>
  session.strategy ? `${strategyName(session.strategy.id)}${session.strategy.version ? " · " + session.strategy.version : ""}` : "—";

// FreqUI's open trades table, one row per open position. Flat and unknown are one
// line each: an unreconciled position is UNKNOWN, never shown as flat.
export function PositionPanel({ session, onOpenDetail }: { session: TradingSessionView; onOpenDetail: () => void }) {
  const position = session.position;
  return (
    <Panel title="目前部位" height={5} section="position-detail" className="position-panel"
      action={<button type="button" className="text-link mobile-only" onClick={onOpenDetail}>明細 ›</button>}>
      {position.contracts === null ? (
        <p className="panel-line"><strong>部位 UNKNOWN</strong><span>尚未取得可核對的部位，不能當成空手。</span></p>
      ) : position.contracts === 0 ? (
        <p className="panel-line"><strong>目前沒有部位</strong><span>0 口 · {position.as_of ? formatTime(position.as_of) + " 核對" : "核對時間未確認"}</span></p>
      ) : (
        <table className="data-table position-table" aria-label="目前持倉">
          <thead>
            <tr><th>合約</th><th>方向</th><th>口數</th><th>進場</th><th>最近價格</th><th>停損價</th><th>距停損</th><th>券商回報未實現</th><th>持有</th><th>策略</th></tr>
          </thead>
          <tbody>
            <tr>
              <td data-label="合約">{position.product ?? "—"} · {position.contract ?? "合約未確認"}</td>
              <td data-label="方向">{sideLabel(position.direction)}</td>
              <td data-label="口數">{Math.abs(position.contracts)}</td>
              <td data-label="進場">{formatNumber(position.entry_price_twd)}</td>
              <td data-label="最近價格">{formatNumber(position.current_price_twd)}</td>
              <td data-label="停損價">{formatNumber(position.stop_price_twd)}</td>
              <td data-label="距停損">{distanceText(session)}</td>
              <td data-label="券商回報未實現" className={pnlClass(position.unrealized_pnl_twd)}>{formatMoney(position.unrealized_pnl_twd)}</td>
              <td data-label="持有">{holdingDuration(session)}</td>
              <td data-label="策略">{strategyText(session)}</td>
            </tr>
          </tbody>
        </table>
      )}
      <p className="table-footnote">
        執行狀態 <StatusBadge tone={statusTone(session.state)}>{humanize(session.state)}</StatusBadge>
        <span> · 今日已實現 <strong className={pnlClass(session.today_realized_pnl_twd)}>{formatMoney(session.today_realized_pnl_twd)}</strong></span>
        <span> · 下一個時點 <strong>{nextActionLabel(session)}</strong></span>
      </p>
    </Panel>
  );
}

/** What the trade detail shows: the selected trade, else the open position, else why there is none. */
export type DetailSubject =
  | { kind: "trade"; trade: HistoricalTrade }
  | { kind: "position" }
  | { kind: "flat" }
  | { kind: "unknown" };

// The day's newest trade first (FreqUI opens the current trade), then the open position.
export function defaultSubject(trades: HistoricalTrade[], session: TradingSessionView): DetailSubject {
  if (trades.length) return { kind: "trade", trade: trades[0] };
  const contracts = session.position.contracts;
  return contracts === null ? { kind: "unknown" } : contracts === 0 ? { kind: "flat" } : { kind: "position" };
}

type DetailTab = "general" | "stop" | "orders";

// FreqUI's trade detail: 一般 | 停損 (with the distance to the stop) | 委託 [n], and for a
// closed trade the fields its record is missing. Stop and orders come from the date's
// trading session; while that is not read (the trades page reads it per trade), they
// say so instead of showing an empty list.
export function TradeDetail({ subject, session, dayLabel, sessionNote = null }: {
  subject: DetailSubject;
  session: TradingSessionView | null;
  dayLabel: string;
  sessionNote?: string | null;
}) {
  const [tab, setTab] = useState<DetailTab>("general");
  const unread = <p className="panel-pad detail-empty"><strong>—</strong><span>{sessionNote ?? "沒有當日 Session 紀錄"}</span></p>;
  return <>
    <Tabs label="交易明細" active={tab} onSelect={setTab} className="detail-tabs"
      items={[{ id: "general", label: "一般" }, { id: "stop", label: "停損" }, { id: "orders", label: `委託 [${session ? session.orders.length : "—"}]` }]}>
      {tab === "general" ? <div className="panel-pad">{subject.kind === "trade" ? <TradeFacts trade={subject.trade} /> : session ? <SubjectGeneral subject={subject} session={session} dayLabel={dayLabel} /> : unread}</div>
        : !session ? unread
        : tab === "stop" ? <div className="panel-pad"><StopFacts session={session} /></div>
        : <SessionOrders orders={session.orders} />}
    </Tabs>
    {subject.kind === "trade" && <MissingFields trade={subject.trade} />}
  </>;
}

export function TradeDetailPanel(props: { subject: DetailSubject; session: TradingSessionView; dayLabel: string }) {
  return (
    <Panel title="交易明細" height={6} flush section="trade-detail" className="trade-detail-panel desktop-only">
      <TradeDetail {...props} />
    </Panel>
  );
}

function SubjectGeneral({ subject, session, dayLabel }: { subject: Exclude<DetailSubject, { kind: "trade" }>; session: TradingSessionView; dayLabel: string }) {
  if (subject.kind === "unknown") return <p className="detail-empty"><strong>部位 UNKNOWN</strong><span>尚未取得可核對的部位，不能判斷{dayLabel}是否有持倉（不是空手）。</span></p>;
  if (subject.kind === "flat") return <p className="detail-empty"><strong>{dayLabel}沒有交易，也沒有持倉</strong><span>執行狀態：{humanize(session.state)}。</span></p>;
  const position = session.position;
  return (
    <>
      <Facts className="detail-facts" rows={[
        { name: "策略", value: strategyText(session) },
        { name: "合約", value: `${position.product ?? "—"} · ${position.contract ?? "合約未確認"}` },
        { name: "部位", value: position.contracts === null ? "—" : `${Math.abs(position.contracts)} 口 · ${sideLabel(position.direction)}` },
        { name: "進場價", value: formatNumber(position.entry_price_twd) },
        { name: "最近價格", value: formatNumber(position.current_price_twd), note: position.as_of ? formatTime(position.as_of) + " 核對" : "核對時間未確認" },
        { name: "券商回報未實現", value: <span className={pnlClass(position.unrealized_pnl_twd)}>{formatMoney(position.unrealized_pnl_twd)}</span> },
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
        { name: "停損價", value: formatNumber(position.stop_price_twd), note: position.stop_price_twd !== null ? undefined : position.contracts === 0 ? "已平倉，部位不再保留停損價" : "停損價未確認" },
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

function SessionOrders({ orders }: { orders: SessionOrderView[] }) {
  if (orders.length === 0) return <EmptyBlock message="這個交易日沒有可靠的委託紀錄" />;
  return (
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
  );
}

// FreqUI's closed trades: the date's trades (newest first), five rows, the full list one link away.
export function RecentTradesPanel({ trades, date, dayLabel, failed, selectedId, onSelect }: {
  trades: HistoricalTrade[];
  date: string;
  dayLabel: string;
  failed: boolean;
  selectedId: string | null;
  onSelect: (trade: HistoricalTrade) => void;
}) {
  return (
    <Panel title="最近交易" height={6} section="trades" className="recent-trades"
      action={<a className="text-link" href={routeHash({ name: "trades" })}>全部 →</a>}>
      {trades.length ? <>
        <HistoricalTradeTable trades={trades.slice(0, 5)} compact onSelect={onSelect} selectedId={selectedId} />
        <p className="table-footnote">{formatShortDate(date)} 的交易，共 {trades.length} 筆；其他日期見「全部 →」</p>
      </> : <p className="panel-line"><strong>{dayLabel}沒有交易紀錄</strong><span>{failed ? "當日流程未成功執行。" : "請與左側決策一起判讀；其他日期見「全部 →」。"}</span></p>}
    </Panel>
  );
}

// The system-level limits only; the stop and the planned loss belong to the trade detail.
export function RiskLimits({ risk }: { risk: SessionRiskView }) {
  return (
    <>
      <p className="tab-line">風控狀態 <StatusBadge tone={statusTone(risk.status)}>{humanize(risk.status)}</StatusBadge></p>
      <dl className="risk-list">
        <RiskRow label="口數上限" value={risk.position_contracts === null ? "未確認" : `${Math.abs(risk.position_contracts)} / ${risk.maximum_contracts ?? "—"}`}
          state={risk.position_contracts === null ? null : true} />
        <RiskRow label="當日損失" value={booleanLabel(risk.daily_loss_within_limit, "上限內", "已達上限")} state={risk.daily_loss_within_limit} />
        <RiskRow label="收盤歸零" value={booleanLabel(risk.eod_flat_armed, "已有排程紀錄", "尚未確認")} state={risk.eod_flat_armed} />
        <RiskRow label="券商連線" value={booleanLabel(risk.broker_connected, "已核對", "尚未確認")} state={risk.broker_connected} />
      </dl>
      <p className="tab-note">{risk.as_of ? `證據 ${formatTime(risk.as_of)}` : "更新時間未確認"} · Dashboard 只顯示，不能改變任何限制。</p>
    </>
  );
}

function RiskRow({ label, value, state }: { label: string; value: string; state: boolean | null }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={state === null ? "text-muted" : state ? "text-ok" : "text-bad"}>
        <StatusLight tone={state === null ? "unknown" : state ? "ok" : "error"} />
        {value}
      </dd>
    </div>
  );
}

function distanceText(session: TradingSessionView): string {
  return session.distance_to_stop_points === null ? "—" : `${formatNumber(session.distance_to_stop_points)} 點`;
}

function holdingDuration(session: TradingSessionView): string {
  if (!session.holding_since) return "—";
  const start = new Date(session.holding_since).getTime();
  const end = session.position.as_of ? new Date(session.position.as_of).getTime() : Date.now();
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "—";
  const minutes = Math.floor((end - start) / 60_000);
  if (minutes < 60) return `${minutes} 分鐘`;
  if (minutes < 24 * 60) return `${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`;
  return `${Math.floor(minutes / 1440)} 天 ${Math.floor((minutes % 1440) / 60)} 小時`;
}

function nextActionLabel(session: TradingSessionView): string {
  const base = humanize(session.next_expected_action);
  if (session.next_expected_action === "stop_or_eod_flat" && session.eod_flat_at) {
    return `${base} ${formatClock(session.eod_flat_at)}`;
  }
  return base;
}

function booleanLabel(value: boolean | null, yes: string, no: string): string {
  if (value === null) return "尚未確認";
  return value ? yes : no;
}

function shortOrderID(value: string): string {
  if (value.length <= 22) return value;
  return `${value.slice(0, 12)}…${value.slice(-7)}`;
}
