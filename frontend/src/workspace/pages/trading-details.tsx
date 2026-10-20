import { SessionPriceChart } from "../../charts/session-price-chart";
import {
  EmptyBlock,
  Facts,
  Panel,
  StatusBadge,
  StatusLight,
} from "../../components";
import {
  formatClock,
  formatMoney,
  formatNumber,
  formatTime,
  humanize,
  pnlClass,
  statusTone,
} from "../../format";
import type {
  DecisionSummary,
  HistoricalTrade,
  SessionOrderView,
  TradingSessionView,
} from "../../types";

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

// FreqUI's open trades table: one row per open position, flush to the frame.
export function PositionDetail({ session }: { session: TradingSessionView }) {
  const position = session.position;
  const side = position.direction === "short" ? "空單" : position.direction === "long" ? "多單" : "—";
  return (
    <Panel title="目前部位" height={3} section="position-detail" className="position-panel">
      <table className="data-table position-table" aria-label="目前持倉">
        <thead>
          <tr><th>合約</th><th>方向</th><th>口數</th><th>進場</th><th>最近價格</th><th>停損價</th><th>距停損</th><th>券商回報未實現</th><th>持有</th><th>策略</th></tr>
        </thead>
        <tbody>
          <tr>
            <td data-label="合約">{position.product ?? "—"} · {position.contract ?? "合約未確認"}</td>
            <td data-label="方向">{side}</td>
            <td data-label="口數">{position.contracts === null ? "—" : Math.abs(position.contracts)}</td>
            <td data-label="進場">{formatNumber(position.entry_price_twd)}</td>
            <td data-label="最近價格">{formatNumber(position.current_price_twd)}</td>
            <td data-label="停損價">{formatNumber(position.stop_price_twd)}</td>
            <td data-label="距停損">{session.distance_to_stop_points === null ? "—" : `${formatNumber(session.distance_to_stop_points)} 點`}</td>
            <td data-label="券商回報未實現" className={pnlClass(position.unrealized_pnl_twd)}>{formatMoney(position.unrealized_pnl_twd)}</td>
            <td data-label="持有">{holdingDuration(session)}</td>
            <td data-label="策略">{session.strategy ? strategyLabel(session.strategy.id) : "—"}{session.strategy?.version ? ` · ${session.strategy.version}` : ""}</td>
          </tr>
        </tbody>
      </table>
      <p className="table-footnote">
        執行狀態 <StatusBadge tone={statusTone(session.state)}>{humanize(session.state)}</StatusBadge>
        <span> · 今日已實現 <strong className={pnlClass(session.today_realized_pnl_twd)}>{formatMoney(session.today_realized_pnl_twd)}</strong></span>
        <span> · 下一個時點 <strong>{nextActionLabel(session)}</strong></span>
      </p>
    </Panel>
  );
}

export function RiskPanel({ session }: { session: TradingSessionView }) {
  const risk = session.risk;
  return (
    <Panel title="風險狀態" span={4} height={6} pad section="risk" className="session-risk-panel"
      action={<StatusBadge tone={statusTone(risk.status)}>{humanize(risk.status)}</StatusBadge>}>
      <dl className="risk-list">
        <RiskRow
          label="口數"
          value={
            risk.position_contracts === null
              ? "未確認"
              : `${Math.abs(risk.position_contracts)} / ${risk.maximum_contracts ?? "—"}`
          }
          state={risk.position_contracts === null ? null : true}
        />
        <RiskRow label="停損保護" value={booleanLabel(risk.stop_active, "已啟用", "未啟用")} state={risk.stop_active} />
        <RiskRow label="當日損失" value={booleanLabel(risk.daily_loss_within_limit, "上限內", "已達上限")} state={risk.daily_loss_within_limit} />
        <RiskRow label="收盤歸零" value={booleanLabel(risk.eod_flat_armed, "已有排程紀錄", "尚未確認")} state={risk.eod_flat_armed} />
        <RiskRow label="券商連線" value={booleanLabel(risk.broker_connected, "已核對", "尚未確認")} state={risk.broker_connected} />
      </dl>
      <Facts rows={[{ name: "計畫損失上限", value: formatMoney(risk.maximum_planned_loss_twd, false), note: risk.as_of ? `證據 ${formatTime(risk.as_of)}` : "更新時間未確認" }]} />
    </Panel>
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

export function OrdersPanel({ orders }: { orders: SessionOrderView[] }) {
  return <Panel title={`委託與成交 [${orders.length}]`} span={8} height={6} section="orders"><SessionOrders orders={orders} /></Panel>;
}

function SessionOrders({ orders }: { orders: SessionOrderView[] }) {
  if (orders.length === 0) return <EmptyBlock message="今天尚未出現可靠委託紀錄" />;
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

function strategyLabel(value: string): string {
  return value.split("-").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}
