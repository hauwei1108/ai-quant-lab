import type { ReactNode } from "react";
import { SessionPriceChart } from "../../charts/session-price-chart";
import { HistoricalTradeTable, Panel, StatusBadge, StatusLight } from "../../components";
import { formatMoney, formatNumber, formatShortDate, formatTime, humanize, pnlClass, positionKind, statusTone } from "../../format";
import { routeHash } from "../../router";
import type { DecisionSummary, HistoricalTrade, SessionRiskView, TradingSessionView } from "../../types";
import { useIsPhone } from "../page-primitives";
import { booleanLabel, distanceText, holdingDuration, nextActionLabel, positionSideText, sessionStrategyText, TradeDetail, unrealizedFact, type DetailSubject } from "./trade-detail";

// FreqUI's chart pane, always the full pane height. Without data (a read failure or
// the first load) the pane keeps its frame and holds that state instead.
export function PriceChartPanel(props: {
  session: TradingSessionView;
  decision: DecisionSummary | null | undefined;
  trades: HistoricalTrade[];
  tradingDate: string;
  isToday: boolean;
}) {
  return <PriceFrame><SessionPriceChart {...props} /></PriceFrame>;
}

export function PriceFrame({ children }: { children: ReactNode }) {
  return <Panel title="價格圖" flush section="price" className="price-panel">{children}</Panel>;
}

// FreqUI's open trades table, one row per open position. UNKNOWN, an unverified zero,
// flat and open are distinct: only a reconciled zero is "沒有部位".
export function PositionPanel({ session, dayLabel, onOpenDetail }: { session: TradingSessionView; dayLabel: string; onOpenDetail: () => void }) {
  const position = session.position;
  const kind = positionKind(position);
  const checked = position.as_of ? formatTime(position.as_of) + (position.verified ? " 核對" : " 回報") : "核對時間未確認";
  const unrealized = unrealizedFact(session);
  return (
    <Panel title="目前部位" height={5} section="position-detail" className="position-panel"
      action={<button type="button" className="text-link mobile-only" onClick={onOpenDetail}>明細 ›</button>}>
      {kind === "unknown" ? (
        <p className="panel-line"><strong>部位 UNKNOWN</strong><span>尚未取得可核對的部位，不能當成空手。</span></p>
      ) : kind === "unverified" ? (
        <p className="panel-line"><strong>部位未核對</strong><span>0 口 · 未核對，不能當成空手 · {checked}</span></p>
      ) : kind === "flat" ? (
        <p className="panel-line"><strong>目前沒有部位</strong><span>0 口 · {checked}</span></p>
      ) : (
        <table className="data-table position-table" aria-label="目前持倉">
          <thead>
            <tr><th>合約</th><th>方向</th><th>口數</th><th>進場</th><th>最近價格</th><th>停損價</th><th>距停損</th><th>券商回報未實現</th><th>持有</th><th>策略</th></tr>
          </thead>
          <tbody>
            <tr>
              <td data-label="合約">{position.product ?? "—"} · {position.contract ?? "合約未確認"}</td>
              <td data-label="方向">{positionSideText(position.direction)}</td>
              <td data-label="口數">{Math.abs(position.contracts ?? 0)}{position.verified ? "" : "（未核對）"}</td>
              <td data-label="進場">{formatNumber(position.entry_price_twd)}</td>
              <td data-label="最近價格">{formatNumber(position.current_price_twd)}</td>
              <td data-label="停損價">{formatNumber(position.stop_price_twd)}</td>
              <td data-label="距停損">{distanceText(session)}</td>
              <td data-label="券商回報未實現" className={pnlClass(unrealized.value)}>
                {unrealized.text}{unrealized.note && <span className="fact-note">{unrealized.note}</span>}
              </td>
              <td data-label="持有">{holdingDuration(session)}</td>
              <td data-label="策略">{sessionStrategyText(session)}</td>
            </tr>
          </tbody>
        </table>
      )}
      <p className="table-footnote">
        執行狀態 <StatusBadge tone={statusTone(session.state)}>{humanize(session.state)}</StatusBadge>
        <span> · {dayLabel}已實現 <strong className={pnlClass(session.today_realized_pnl_twd)}>{formatMoney(session.today_realized_pnl_twd)}</strong></span>
        <span> · 下一個時點 <strong>{nextActionLabel(session)}</strong></span>
      </p>
    </Panel>
  );
}

export function TradeDetailPanel(props: { subject: DetailSubject; session: TradingSessionView; dayLabel: string }) {
  return (
    <Panel title="交易明細" height={6} flush section="trade-detail" className="trade-detail-panel desktop-only">
      <TradeDetail {...props} />
    </Panel>
  );
}

// Wide screens list five of the date's trades; phones show three cards.
const recentRows = { wide: 5, phone: 3 };

// FreqUI's closed trades: the date's trades (newest first), the full list one link away.
export function RecentTradesPanel({ trades, date, dayLabel, failed, selectedId, onSelect }: {
  trades: HistoricalTrade[];
  date: string;
  dayLabel: string;
  failed: boolean;
  selectedId: string | null;
  onSelect: (trade: HistoricalTrade) => void;
}) {
  const rows = useIsPhone() ? recentRows.phone : recentRows.wide;
  return (
    <Panel title="最近交易" height={6} section="trades" className="recent-trades"
      action={<a className="text-link" href={routeHash({ name: "trades" })}>全部 →</a>}>
      {trades.length ? <>
        <HistoricalTradeTable trades={trades.slice(0, rows)} compact onSelect={onSelect} selectedId={selectedId} />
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
