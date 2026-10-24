import type { ReactNode } from "react";
import { SessionPriceChart } from "../../charts/session-price-chart";
import { CodeLabel, HistoricalTradeTable, Panel, PnlTag, StatusBadge, StatusLight } from "../../components";
import {
  codeLabel, formatEventTime, formatMoney, formatNumber, formatShortDate, formatTime, humanize, laneLabel, pnlClass, positionKind, sideName, statusTone, strategyLabel,
} from "../../format";
import { markReasonText, markTimeNote } from "../../mark-reason";
import { routeHash } from "../../router";
import type { DecisionSummary, HistoricalTrade, PortfolioLot, PortfolioPositionsResponse, SessionRiskView, TradingSessionView } from "../../types";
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

// FreqUI's open trades table for a past day or Live: the day's session position, one
// row. UNKNOWN, an unverified zero, flat and open are distinct: only a reconciled zero
// is "沒有部位".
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
            <tr><th>合約</th><th>方向</th><th>口數</th><th>進場（點）</th><th>最近價格（點）</th><th>停損（點）</th><th>距停損</th><th>券商回報未實現</th><th>持有</th><th>策略</th></tr>
          </thead>
          <tbody>
            <tr>
              <td data-label="合約">{position.product ?? "—"} · {position.contract ?? "合約未確認"}</td>
              <td data-label="方向">{positionSideText(position.direction)}</td>
              <td data-label="口數">{Math.abs(position.contracts ?? 0)}{position.verified ? "" : "（未核對）"}</td>
              <td data-label="進場（點）">{formatNumber(position.entry_price_twd)}</td>
              <td data-label="最近價格（點）">{formatNumber(position.current_price_twd)}</td>
              <td data-label="停損（點）">{formatNumber(position.stop_price_twd)}</td>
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

const positionsInfo = "目前部位來自模型帳本（/api/portfolio/positions），每分鐘讀取；左側「部位」一行來自當日證據，兩者讀取時間可能差幾秒。逐口沒有保存最新價格，只在能由帳戶快照精確推出時顯示逐口未實現。";
const otherProgram = "UNKNOWN（當日有其他程式的 Paper 交易，帳戶快照不只含模型帳本）";

// FreqUI's open trades table for today in Paper: the model ledger's lots from
// /api/portfolio/positions. Every status but flat and holding leads with 部位 UNKNOWN,
// and an unknown book is never an empty table. The account line above the table is
// the model account (200,000 TWD capital): its equity is never called current unless
// the unrealized part is known, and another program's Paper activity makes both the
// equity and the unrealized part unknown, since the account snapshot then holds more
// than the model ledger.
export function CurrentPositionsPanel({ positions, onOpenDetail }: { positions: PortfolioPositionsResponse | null; onOpenDetail: () => void }) {
  const lots = positions?.positions ?? [];
  const banners = positions ? positionBanners(positions) : [];
  const grow = lots.length > 1 || banners.length > 0;
  return (
    <Panel title="目前部位" height={grow ? undefined : 5} section="position-detail" className={"position-panel" + (grow ? " panel-grow" : "")} info={positionsInfo}
      action={<button type="button" className="text-link mobile-only" onClick={onOpenDetail}>明細 ›</button>}>
      {!positions ? <p className="panel-line"><strong>部位 UNKNOWN</strong><span>持倉讀取失敗，不能當成空手</span></p> : <>
        {positions.status === "flat" ? <p className="panel-line"><strong>目前沒有部位</strong><span>（帳本證明）· 帳本第 {positions.ledger.revision ?? "—"} 版 {formatEventTime(positions.ledger.recorded_at)}</span></p>
          : positions.status !== "holding" || !lots.length ? <p className="panel-line"><strong>部位 UNKNOWN</strong>{unknownDetail(positions)}</p> : null}
        {banners.length > 0 && <ul className="position-banners" aria-label="部位無法確認的原因">{banners.map(banner => <li key={banner}>{banner}</li>)}</ul>}
        <AccountLine positions={positions} />
        {lots.length > 0 && positions.status !== "flat" && <LotTable positions={positions} />}
      </>}
    </Panel>
  );
}

const effectLabels = { Open: "開倉", Close: "平倉" } as const;

function positionBanners(positions: PortfolioPositionsResponse): string[] {
  const banners: string[] = [];
  const pending = positions.pending_order;
  if (positions.status_reasons.includes("pending_order")) {
    banners.push(pending
      ? "委託待確認：" + effectLabels[pending.position_effect] + " · " + laneLabel(pending.lane) + " · 授權 " + formatEventTime(pending.authorized_at)
        + (pending.close_reason ? " · " + (codeLabel(pending.close_reason) ?? pending.close_reason) : "") + "；部位可能正在變動"
      : "委託待確認；部位可能正在變動");
  }
  if (positions.status_reasons.includes("non_portfolio_position_source")) banners.push("當日有模型帳本以外的 Paper 交易證據，部位以 UNKNOWN 處理");
  return banners;
}

// The line under 部位 UNKNOWN: why the book cannot be read, or what the ledger last proved.
function unknownDetail(positions: PortfolioPositionsResponse): ReactNode {
  if (positions.status === "unavailable") return <span><CodeLabel code={positions.status_reasons[0]} /></span>;
  if (positions.positions === null) {
    const state = positions.last_verified_state;
    return <>
      <span>{positions.status_reasons.includes("ledger_untrusted") ? "帳本完整性未通過驗證" : <CodeLabel code={positions.status_reasons[0]} />}</span>
      <span>{state ? "最後可信狀態：" + state.lot_count + " 口 · 第 " + state.revision + " 版 · " + formatEventTime(state.recorded_at) + (state.pending_order ? " · 當時有待處理委託" : "") : "沒有最後可信狀態"}</span>
    </>;
  }
  // No confirmed lot is not flat while the book is unknown (a pending open, another program's trades).
  return positions.positions.length ? null : <span>帳本沒有已確認的口數，但部位無法確認</span>;
}

const otherProgramActivity = (positions: PortfolioPositionsResponse) => positions.status_reasons.includes("non_portfolio_position_source");

function AccountLine({ positions }: { positions: PortfolioPositionsResponse }) {
  const account = positions.account;
  const other = otherProgramActivity(positions);
  const current = account.unrealized_status === "known" || account.unrealized_status === "zero_flat";
  const snapshot = account.captured_at
    ? "（帳戶快照 " + formatEventTime(account.captured_at) + (account.snapshot_age_seconds === null ? "" : "，" + account.snapshot_age_seconds + " 秒前") + (current ? "" : "；不是目前權益") + "）"
    : "";
  const unrealizedReason = markReasonText(account.unrealized_reason, account.captured_at, "account_snapshot");
  return (
    <p className="position-account" data-testid="position-account">
      <span>模型權益 <strong>{other ? otherProgram : account.verified_equity_twd === null ? "—" : formatMoney(account.verified_equity_twd, false) + snapshot}</strong></span>
      <span>自帳本開始已實現（淨） <PnlTag value={account.realized_pnl_twd} /></span>
      <span>未實現合計 {other ? <strong>{otherProgram}</strong>
        : account.unrealized_pnl_twd !== null ? <PnlTag value={account.unrealized_pnl_twd} />
        : <><strong>UNKNOWN</strong>{unrealizedReason && <span className="fact-note">{unrealizedReason}</span>}</>}</span>
    </p>
  );
}

// One row per lot. Per-lot marks are not persisted: a lot's unrealized P&L is shown only
// when the account snapshot determines it, and is UNKNOWN with the account's reason otherwise.
function LotTable({ positions }: { positions: PortfolioPositionsResponse }) {
  const other = otherProgramActivity(positions);
  return (
    <table className="data-table position-table" aria-label="目前持倉">
      <thead>
        <tr><th>持倉類型</th><th>策略</th><th>合約</th><th>方向</th><th>口數</th><th>進場（點）</th><th>停損（點）</th><th>計畫損失</th><th>持有</th><th>開倉確認</th><th>未實現</th></tr>
      </thead>
      <tbody>
        {(positions.positions ?? []).map(lot => {
          const unrealized = lotUnrealized(lot, positions, other);
          return (
            <tr key={lot.lane + ":" + lot.position_id}>
              <td data-label="持倉類型">{laneLabel(lot.lane)}</td>
              <td data-label="策略">{strategyLabel(lot.strategy_id, lot.strategy_version)}</td>
              <td data-label="合約">{lot.product} · {lot.contract ?? "合約未確認"}</td>
              <td data-label="方向">{sideName(lot.side) ?? "—"}</td>
              <td data-label="口數">{lot.contracts}</td>
              <td data-label="進場（點）">{formatNumber(lot.entry_price_twd)}</td>
              <td data-label="停損（點）">{formatNumber(lot.stop_price_twd)}</td>
              <td data-label="計畫損失">{formatMoney(lot.planned_loss_twd, false)}</td>
              <td data-label="持有">{lot.holding_trading_days}/{lot.maximum_holding_days} 日</td>
              <td data-label="開倉確認">{formatTime(lot.entry_recorded_at)}</td>
              <td data-label="未實現" className={pnlClass(unrealized.value)}>
                {unrealized.value === null ? "UNKNOWN" : <PnlTag value={unrealized.value} />}{unrealized.note && <span className="fact-note">{unrealized.note}</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function lotUnrealized(lot: PortfolioLot, positions: PortfolioPositionsResponse, other: boolean): { value: number | null; note: string | null } {
  const account = positions.account;
  // The lot's value comes from the account snapshot, which then holds more than the model ledger.
  if (other) return { value: null, note: "當日有其他程式的 Paper 交易，帳戶快照不只含模型帳本" };
  if (lot.unrealized_pnl_twd !== null) {
    const notes = [lot.unrealized_status === "last_session_mark" ? "上個時段收盤 " + formatTime(account.captured_at) : markTimeNote(account.captured_at, "account_snapshot"),
      ...(lot.unrealized_basis === "shared_mark_solved" ? ["同合約同方向共用 mark"] : [])];
    return { value: lot.unrealized_pnl_twd, note: notes.filter(Boolean).join(" · ") || null };
  }
  if (lot.unknown_fields.includes("per_lot_mark_not_persisted")) return { value: null, note: "不同合約或方向，無法逐口拆分；帳戶合計見上方" };
  return { value: null, note: markReasonText(account.unrealized_reason, account.captured_at, "account_snapshot") };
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
