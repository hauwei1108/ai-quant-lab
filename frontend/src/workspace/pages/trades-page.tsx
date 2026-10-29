import { useState } from "react";
import { priceGapMilliseconds } from "../../charts/options/session-price";
import { DataStatusNotice, EmptyBlock, HistoricalTradeTable, LoadingBlock, Pager, Panel, usePage } from "../../components";
import { formatNumber, formatShortDate, formatTime } from "../../format";
import { routeHash } from "../../router";
import type { HistoricalDayResponse, HistoricalTrade, HistoryRange, SessionOrderView, TradingSessionView } from "../../types";
import { historyStatus, PageFrame, PageReadError, SelectRange, useIsPhone } from "../page-primitives";
import type { AsyncState } from "../types";
import { useTradeDayData, useTradesData } from "../use-dashboard-data";
import { DetailDialog, TradeDetail } from "./trade-detail";

const tradesPerPage = 20;

// FreqUI's trade list. Left 8 columns: the trades, 20 a page, scrolling inside the
// frame (a record without an exit says so; it is not called closed). Right 4 columns:
// the selected trade's detail (一般｜停損｜委託 [n]) with the fields its record is
// missing. The newest trade is selected first. Both end at the bottom of the window.
// The selected trade's day is read again every minute only when it is today; an
// earlier day is read again on ↻.
// A strategy in the address (#/trades/<id>, from the Dashboard page) starts the filter on it.
export function TradesPage({ initialStrategy = "", today, refreshNonce, manualNonce }: { initialStrategy?: string; today: string; refreshNonce: number; manualNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [strategy, setStrategy] = useState(initialStrategy);
  const [applied, setApplied] = useState<{ range: HistoryRange; strategy: string }>({ range: "all", strategy: initialStrategy });
  const state = useTradesData(applied.range, applied.strategy, refreshNonce);
  const data = state.data;
  const trades = data?.trades ?? [];
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const isPhone = useIsPhone();
  // A selection that the current list no longer has falls back to the newest trade.
  const selected = trades.find(trade => trade.id === selectedId) ?? trades[0] ?? null;
  const dayDate = selected?.trading_date ?? null;
  const day = useTradeDayData(dayDate, dayDate === today ? refreshNonce : manualNonce);
  const [page, setPage] = usePage(trades.length, tradesPerPage, applied.range + "|" + applied.strategy);
  const capped = data && data.total_records !== null && data.total_records > trades.length;
  return (
    <PageFrame page="trades" title="交易紀錄" state={state} status={historyStatus(data)} fill
      toolbar={<>
        <div className="filter-row">
          <label htmlFor="trades-range">期間<SelectRange id="trades-range" value={range} setValue={setRange} /></label>
          <label htmlFor="trades-strategy">策略
            <input id="trades-strategy" type="search" placeholder="全部策略" value={strategy} onChange={(event) => setStrategy(event.target.value)} />
          </label>
          <button className="button button-primary" type="button" onClick={() => setApplied({ range, strategy })}>套用</button>
        </div>
        {data && <span className="toolbar-note">{data.total_records === null ? "—" : `${formatNumber(data.total_records)} 筆`} · 完整 {formatNumber(data.verified_trades)} · 部分 {formatNumber(data.partial_records)}</span>}
      </>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <PageReadError message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel title="交易紀錄" span={8} flush section="closed-trades" className="page-fill"
            info="完整交易與部分觀察分開標示；沒有出場紀錄的列寫「未記錄出場」，不當成已平倉。點一列查看明細。部分紀錄缺少完整成交證據，不納入績效統計。">
            <div className="table-scroll">
              <HistoricalTradeTable trades={trades.slice(page * tradesPerPage, (page + 1) * tradesPerPage)} selectedId={selected?.id ?? null}
                onSelect={(trade) => {
                  setSelectedId(trade.id);
                  if (isPhone) setDialogOpen(true);
                }} />
            </div>
            {trades.length > 0 && <div className="table-footer">
              {capped && <span className="table-footnote-text">只列出最近 {trades.length} 筆，共 {formatNumber(data.total_records)} 筆</span>}
              <Pager label="交易紀錄分頁" page={page} pageSize={tradesPerPage} total={trades.length} onPage={setPage} />
            </div>}
          </Panel>
          <Panel title={selected ? "交易明細 · " + formatShortDate(selected.trading_date) : "交易明細"} span={4} flush section="trade-detail" className="page-fill trade-detail-side desktop-only"
            action={selected && <a className="text-link" href={chartHash(selected, today)}>當日圖表 →</a>}>
            {selected ? <SelectedTrade trade={selected} day={day} /> : <EmptyBlock message="這段期間沒有交易可查看" />}
          </Panel>
          <DetailDialog open={dialogOpen && selected !== null} title="交易明細" onClose={() => setDialogOpen(false)}>
            {selected && <SelectedTrade trade={selected} day={day} />}
          </DetailDialog>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}

// The price chart with the trade's levels is on the day page of its exit (or its only)
// trading day; today's is the home page.
function chartHash(trade: HistoricalTrade, today: string): string {
  const date = trade.exit_trading_date ?? trade.trading_date;
  return routeHash(date === today ? { name: "home" } : { name: "day", date });
}

// The stop and the orders live in the trading day's session, not in the trade record,
// so they come from that day's read. Of the day's orders, the ones inside this trade's
// entry-to-exit window are listed (another trade the same day has its own), and the
// detail says when that leaves some out.
function SelectedTrade({ trade, day }: { trade: HistoricalTrade; day: AsyncState<HistoricalDayResponse | null> }) {
  const session = day.data?.session ?? null;
  const orders = session ? tradeOrders(session, trade) : null;
  return <TradeDetail subject={{ kind: "trade", trade }} dayLabel="當日"
    session={session && orders ? { ...session, orders: orders.orders } : null} ordersNote={orders?.note ?? null}
    sessionNote={day.loading ? "讀取當日 Session…" : day.error ? "當日 Session 讀取失敗：停損與委託未知，不是沒有。" : null} />;
}

// Orders confirmed within a poll interval of the entry or the exit still belong to the trade.
function tradeOrders(session: TradingSessionView, trade: HistoricalTrade): { orders: SessionOrderView[]; note: string | null } {
  // A Portfolio round trip does not record its entry fill time; its Risk authorization
  // comes just before the entry order, so it opens the window instead.
  const entry = trade.entry_at ?? trade.entry_authorized_at;
  const from = entry ? Date.parse(entry) : Number.NaN;
  const to = trade.exit_at ? Date.parse(trade.exit_at) : Number.POSITIVE_INFINITY;
  // Without a known entry time the window is unknown, so every order of the day is listed.
  if (!Number.isFinite(from)) return { orders: session.orders, note: null };
  const orders = session.orders.filter(order => {
    const at = Date.parse(order.confirmed_at ?? order.submitted_at ?? "");
    return Number.isFinite(at) && at >= from - priceGapMilliseconds && at <= to + priceGapMilliseconds;
  });
  const parts = [
    ...(orders.length < session.orders.length ? ["只列出這筆交易進出場時間內的委託"] : []),
    // A multi-day trade entered on an earlier trading day: its entry order is in that day's record.
    ...(!orders.some(order => order.effect !== "exit") ? [`進場（${trade.entry_at ? formatTime(trade.entry_at) : trade.entry_trading_date ?? "—"}）的委託在較早交易日的紀錄裡`] : []),
  ];
  return { orders, note: parts.length ? parts.join("；") + "。" : null };
}
