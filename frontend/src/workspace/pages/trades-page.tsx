import { useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, HistoricalTradeTable, LoadingBlock, Pager, Panel, usePage } from "../../components";
import { formatNumber, formatShortDate } from "../../format";
import type { HistoricalDayResponse, HistoricalTrade, HistoryRange, SessionOrderView, TradingSessionView } from "../../types";
import { historyStatus, PageFrame, phoneQuery, SelectRange } from "../page-primitives";
import type { AsyncState } from "../types";
import { useTradeDayData, useTradesData } from "../use-dashboard-data";
import { DetailDialog } from "./trade-detail";
import { TradeDetail } from "./trading-details";

const tradesPerPage = 20;

// FreqUI's trade list. Left 8 columns: the closed trades, 20 a page, scrolling inside
// the frame. Right 4 columns: the selected trade's detail (一般｜停損｜委託 [n]) with
// the fields its record is missing. The newest trade is selected first.
export function TradesPage({ refreshNonce }: { refreshNonce: number }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [strategy, setStrategy] = useState("");
  const [applied, setApplied] = useState<{ range: HistoryRange; strategy: string }>({ range: "all", strategy: "" });
  const state = useTradesData(applied.range, applied.strategy, refreshNonce);
  const data = state.data;
  const trades = data?.trades ?? [];
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  // A selection that the current list no longer has falls back to the newest trade.
  const selected = trades.find(trade => trade.id === selectedId) ?? trades[0] ?? null;
  const day = useTradeDayData(selected?.trading_date ?? null, refreshNonce);
  const [page, setPage] = usePage(trades.length, tradesPerPage, applied.range + "|" + applied.strategy);
  const capped = data && data.total_records !== null && data.total_records > trades.length;
  return (
    <PageFrame page="trades" title="交易紀錄" state={state} status={historyStatus(data)}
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
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <Panel title="已平倉交易" span={8} flush section="closed-trades" className="page-fill"
            info="完整交易與部分觀察分開標示；點一列查看明細。部分紀錄缺少完整成交證據，不納入績效統計。">
            <div className="table-scroll">
              <HistoricalTradeTable trades={trades.slice(page * tradesPerPage, (page + 1) * tradesPerPage)} selectedId={selected?.id ?? null}
                onSelect={(trade) => {
                  setSelectedId(trade.id);
                  if (window.matchMedia(phoneQuery).matches) setDialogOpen(true);
                }} />
            </div>
            {trades.length > 0 && <div className="table-footer">
              {capped && <span className="table-footnote-text">只列出最近 {trades.length} 筆，共 {formatNumber(data.total_records)} 筆</span>}
              <Pager label="已平倉交易分頁" page={page} pageSize={tradesPerPage} total={trades.length} onPage={setPage} />
            </div>}
          </Panel>
          <Panel title={selected ? "交易明細 · " + formatShortDate(selected.trading_date) : "交易明細"} span={4} flush section="trade-detail" className="page-fill trade-detail-side desktop-only">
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

// The stop and the orders live in the trading day's session, not in the trade record,
// so they come from that day's read. Of the day's orders, the ones inside this trade's
// entry-to-exit window are listed (another trade the same day has its own).
function SelectedTrade({ trade, day }: { trade: HistoricalTrade; day: AsyncState<HistoricalDayResponse | null> }) {
  const session = day.data?.session ?? null;
  return <TradeDetail subject={{ kind: "trade", trade }} dayLabel="當日"
    session={session ? { ...session, orders: ordersOf(session, trade) } : null}
    sessionNote={day.loading ? "讀取當日 Session…" : day.error ? "當日 Session 讀取失敗：停損與委託未知，不是沒有。" : null} />;
}

const slack = 2 * 60_000;
function ordersOf(session: TradingSessionView, trade: HistoricalTrade): SessionOrderView[] {
  const from = trade.entry_at ? Date.parse(trade.entry_at) : Number.NaN;
  const to = trade.exit_at ? Date.parse(trade.exit_at) : Number.POSITIVE_INFINITY;
  // Without a known entry time the window is unknown, so every order of the day is listed.
  if (!Number.isFinite(from)) return session.orders;
  return session.orders.filter(order => {
    const at = Date.parse(order.confirmed_at ?? order.submitted_at ?? "");
    return Number.isFinite(at) && at >= from - slack && at <= to + slack;
  });
}
