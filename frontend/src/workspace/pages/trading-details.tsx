import {
  EmptyBlock,
  Panel,
  PanelHeading,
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
  SessionOrderView,
  TradingSessionView,
} from "../../types";
export function TradingDetails({ day }: { day: HistoricalDayResponse }) {
  const session = day.session;
  const hasPosition = session.position.contracts !== null && session.position.contracts !== 0;
  return <div className="trading-details">
    {hasPosition && <ActiveTradeHero session={session} />}
    {session.price_series.length > 1 && <Panel className="session-chart-panel">
      <PanelHeading title="盤中價格與交易位置" action={<span className="panel-note">已保存的價格觀察</span>} />
      <SessionPriceChart session={session} />
    </Panel>}
    <details className="detail-disclosure" open={hasPosition}>
      <summary>風險與執行細節 <span>部位核對、委託、流程紀錄</span></summary>
      <div className="session-main-grid">
        <RiskPanel session={session} />
        <Panel><PanelHeading title="委託與成交" /><SessionOrders orders={session.orders} /></Panel>
      </div>
      <Panel className="timeline-panel"><PanelHeading title="已保存的交易階段" />
        <TimelineSteps expected={day.timeline.expected_stages} events={session.timeline} />
      </Panel>
    </details>
  </div>;
}

function ActiveTradeHero({ session }: { session: TradingSessionView }) {
  const position = session.position;
  const side = position.direction === "short" ? "SHORT" : position.direction === "long" ? "LONG" : "—";
  return (
    <section className={`active-trade-hero trade-${position.direction ?? "unknown"}`} aria-label="目前持倉">
      <div className="active-trade-identity">
        <div className="eyebrow">Active position</div>
        <div className="trade-contract">
          <span>{position.product ?? "—"}</span>
          <strong>{position.contract ?? "合約未確認"}</strong>
        </div>
        <div className="trade-direction-row">
          <span className="trade-direction">{side}</span>
          <span className="trade-quantity">
            {position.contracts === null ? "—" : `${Math.abs(position.contracts)} 口`}
          </span>
        </div>
      </div>
      <div className="active-trade-prices">
        <HeroMetric label="進場" value={formatNumber(position.entry_price_twd)} />
        <HeroMetric label="最近價格" value={formatNumber(position.current_price_twd)} />
        <HeroMetric label="停損價" value={formatNumber(position.stop_price_twd)} />
        <HeroMetric
          label="未實現"
          value={formatMoney(position.unrealized_pnl_twd)}
          tone={pnlTone(position.unrealized_pnl_twd)}
          emphasized
        />
        <HeroMetric label="今日已實現" value={formatMoney(session.today_realized_pnl_twd)} />
        <HeroMetric
          label="距離停損"
          value={
            session.distance_to_stop_points === null
              ? "—"
              : `${formatNumber(session.distance_to_stop_points)} 點`
          }
        />
      </div>
      <div className="active-trade-context">
        <div>
          <span>策略</span>
          <strong>{session.strategy ? strategyLabel(session.strategy.id) : "—"}</strong>
          {session.strategy?.version && <small>{session.strategy.version}</small>}
        </div>
        <div>
          <span>執行狀態</span>
          <StatusBadge tone={statusTone(session.state)}>{humanize(session.state)}</StatusBadge>
        </div>
        <div>
          <span>核對時持有時間</span>
          <strong>{holdingDuration(session)}</strong>
        </div>
        <div className="next-action">
          <span>下一個時點</span>
          <strong>{nextActionLabel(session)}</strong>
        </div>
      </div>
    </section>
  );
}

function HeroMetric({
  label,
  value,
  tone = "neutral",
  emphasized = false,
}: {
  label: string;
  value: string;
  tone?: "positive" | "negative" | "neutral";
  emphasized?: boolean;
}) {
  return (
    <div className={emphasized ? "hero-metric hero-metric-emphasis" : "hero-metric"}>
      <span>{label}</span>
      <strong className={tone}>{value}</strong>
    </div>
  );
}

function RiskPanel({ session }: { session: TradingSessionView }) {
  const risk = session.risk;
  return (
    <Panel className="session-risk-panel">
      <PanelHeading
        eyebrow="Risk guardrails"
        title="風險狀態"
        action={<StatusBadge tone={statusTone(risk.status)}>{humanize(risk.status)}</StatusBadge>}
      />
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
      <div className="risk-footer">
        <span>計畫損失上限</span>
        <strong>{formatMoney(risk.maximum_planned_loss_twd, false)}</strong>
        <small>{risk.as_of ? `證據 ${formatTime(risk.as_of)}` : "更新時間未確認"}</small>
      </div>
    </Panel>
  );
}

function RiskRow({ label, value, state }: { label: string; value: string; state: boolean | null }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className={state === null ? "neutral" : state ? "positive" : "negative"}>
        <span className="risk-dot" aria-hidden="true" />
        {value}
      </dd>
    </div>
  );
}

function SessionOrders({ orders }: { orders: SessionOrderView[] }) {
  if (orders.length === 0) return <EmptyBlock message="今天尚未出現可靠委託紀錄" />;
  return (
    <div className="table-wrap">
      <table className="data-table session-orders-table" aria-label="當日委託與成交">
        <thead>
          <tr>
            <th>階段</th><th>時間</th><th>委託</th><th>方向</th><th>數量</th><th>類型</th><th>價格</th><th>狀態</th>
          </tr>
        </thead>
        <tbody>
          {orders.map((order) => (
            <tr key={order.client_order_id}>
              <td>{order.effect === "exit" ? "出場" : "進場"}</td>
              <td>{formatTime(order.confirmed_at ?? order.submitted_at)}</td>
              <td className="order-id" title={order.client_order_id}>{shortOrderID(order.client_order_id)}</td>
              <td>{humanize(order.side)}</td>
              <td>{order.quantity === null ? "—" : formatNumber(order.quantity)}</td>
              <td>{order.price_type ?? "—"}</td>
              <td>{formatNumber(order.fill_price_twd ?? order.limit_price_twd)}</td>
              <td><StatusBadge tone={statusTone(order.status)}>{humanize(order.status)}</StatusBadge></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SessionPriceChart({ session }: { session: TradingSessionView }) {
  const points = session.price_series;
  if (points.length < 2) {
    return <EmptyBlock message="目前沒有足夠的可靠盤中價格序列；不會以假資料繪圖" />;
  }
  const width = 900;
  const height = 300;
  const pad = { top: 22, right: 64, bottom: 36, left: 64 };
  const values = points.map((point) => point.price_twd);
  if (session.position.stop_price_twd !== null) values.push(session.position.stop_price_twd);
  const minimum = Math.min(...values);
  const maximum = Math.max(...values);
  const spread = Math.max(maximum - minimum, Math.abs(maximum) * 0.002, 1);
  const low = minimum - spread * 0.12;
  const high = maximum + spread * 0.12;
  const times = points.map((point) => new Date(point.at).getTime());
  const start = Math.min(...times);
  const end = Math.max(...times);
  const x = (at: string) => pad.left + ((new Date(at).getTime() - start) / Math.max(end - start, 1)) * (width - pad.left - pad.right);
  const y = (price: number) => pad.top + ((high - price) / (high - low)) * (height - pad.top - pad.bottom);
  const path = points.map((point, index) => `${index === 0 ? "M" : "L"}${x(point.at).toFixed(1)},${y(point.price_twd).toFixed(1)}`).join(" ");
  const entry = session.orders.find((order) => order.effect === "entry" && order.fill_price_twd !== null && order.confirmed_at);
  const exit = session.orders.find((order) => order.effect === "exit" && order.fill_price_twd !== null && order.confirmed_at);
  const last = points[points.length - 1];
  return (
    <div className="session-chart-frame">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="當日價格、進出場與停損位置">
        {[0, 0.5, 1].map((fraction) => {
          const price = high - (high - low) * fraction;
          const vertical = pad.top + (height - pad.top - pad.bottom) * fraction;
          return <g key={fraction}><line className="chart-gridline" x1={pad.left} x2={width - pad.right} y1={vertical} y2={vertical} /><text className="chart-label" x={8} y={vertical + 4}>{formatNumber(price)}</text></g>;
        })}
        {session.position.stop_price_twd !== null && (
          <g><line className="session-stop-line" x1={pad.left} x2={width - pad.right} y1={y(session.position.stop_price_twd)} y2={y(session.position.stop_price_twd)} /><text className="session-stop-label" x={width - pad.right + 7} y={y(session.position.stop_price_twd) + 4}>STOP</text></g>
        )}
        <path className="session-price-line" d={path} />
        {entry && <ChartMarker kind="entry" x={x(entry.confirmed_at as string)} y={y(entry.fill_price_twd as number)} label="ENTRY" />}
        {exit && <ChartMarker kind="exit" x={x(exit.confirmed_at as string)} y={y(exit.fill_price_twd as number)} label="EXIT" />}
        <circle className="session-current-dot" cx={x(last.at)} cy={y(last.price_twd)} r="5"><title>{`Current ${formatNumber(last.price_twd)}`}</title></circle>
        <text className="chart-date chart-date-start" x={pad.left} y={height - 10}>{formatTime(points[0].at)}</text>
        <text className="chart-date chart-date-end" x={width - pad.right} y={height - 10}>{formatTime(last.at)}</text>
      </svg>
    </div>
  );
}

function ChartMarker({ kind, x, y, label }: { kind: "entry" | "exit"; x: number; y: number; label: string }) {
  return <g><circle className={`session-marker session-marker-${kind}`} cx={x} cy={y} r="6" /><text className="session-marker-label" x={x + 9} y={y - 9}>{label}</text></g>;
}

function holdingDuration(session: TradingSessionView): string {
  if (!session.holding_since) return "—";
  const start = new Date(session.holding_since).getTime();
  const end = session.position.as_of ? new Date(session.position.as_of).getTime() : Date.now();
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "—";
  const minutes = Math.floor((end - start) / 60_000);
  if (minutes < 60) return `${minutes} 分鐘`;
  return `${Math.floor(minutes / 60)} 小時 ${minutes % 60} 分`;
}

function nextActionLabel(session: TradingSessionView): string {
  const base = humanize(session.next_expected_action);
  if (session.next_expected_action === "stop_or_eod_flat" && session.eod_flat_at) {
    return `${base} ${new Intl.DateTimeFormat("zh-TW", { timeZone: "Asia/Taipei", hour: "2-digit", minute: "2-digit", hour12: false }).format(new Date(session.eod_flat_at))}`;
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
