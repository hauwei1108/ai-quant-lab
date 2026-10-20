import { useEffect, useState } from "react";
import { ErrorBlock, LoadingBlock, Panel, Tabs } from "../../components";
import { formatEventTime, formatShortDate } from "../../format";
import { routeHash } from "../../router";
import { PageFrame, type PageStatusInput } from "../page-primitives";
import { useHomeData, type HomeData } from "../use-dashboard-data";
import { DaysTab, GeneralTab, ReviewTab, RiskTab, runTone, StatusBlock, TodayTab, type OverviewTab } from "./home-overview";
import { DetailDialog } from "./trade-detail";
import { defaultSubject, PositionPanel, PriceChartPanel, RecentTradesPanel, TradeDetail, TradeDetailPanel, type DetailSubject } from "./trading-details";

// Matches the phone breakpoint in styles.css: there the trade detail opens as a dialog.
const phoneQuery = "(max-width: 639.98px)";

// The navbar pill and tab title come from this page's own read: the position as
// last reconciled and the time of the newest event, not the time of the read.
function homeStatus(data: HomeData, date: string, today: string): PageStatusInput {
  const contracts = data.day.position.position.contracts;
  const label = contracts === null ? "部位 UNKNOWN" : contracts === 0 ? "空手" : "持倉中";
  return {
    tone: runTone(data),
    label: date === today ? label : formatShortDate(date) + " " + label,
    eventLabel: "事件截至",
    eventText: data.day.evidence_as_of ? formatEventTime(data.day.evidence_as_of) : null,
    ...(date === today ? { openCount: contracts === null ? null : Math.abs(contracts) } : {}),
  };
}

// FreqUI's trade page. Left 3 columns, 總覽 (full height, scrolling inside): the four
// status lines the 2026-08-28 decision puts first, then the tabs. Right 9 columns:
// price chart, open position, trade detail and recent trades. 6-column screens stack
// both columns at full width; phones are one column with natural heights.
// The overview stays mounted while another date loads, so the tab and the date
// picker keep their state and focus.
export function HomePage({ date, today, refreshNonce }: { date: string; today: string; refreshNonce: number }) {
  const state = useHomeData(date, refreshNonce);
  const data = state.data;
  const [tab, setTab] = useState<OverviewTab>("today");
  // The recorded-days list covers the whole Paper period, not one date, so the last
  // one read stays listed (and keeps its scroll) while another date loads.
  const [lastPerformance, setLastPerformance] = useState<HomeData["performance"] | undefined>(undefined);
  useEffect(() => { if (data) setLastPerformance(data.performance); }, [data]);
  const isToday = date === today;
  const prefix = isToday ? "今日" : "當日";
  return <PageFrame page="home" title="交易總覽" state={state} status={data ? homeStatus(data, date, today) : undefined}>
    <div className="grid home-grid">
      <Panel title={"總覽 · " + formatShortDate(date)} span={3} flush className="home-overview"
        action={!isToday && <a className="text-link" href={routeHash({ name: "home" })}>回到今天</a>}>
        {data ? <StatusBlock data={data} prefix={prefix} /> : <p className="status-block status-pending">{state.error ? "本次讀取失敗：執行、部位、損益與系統狀態未知" : "讀取中…"}</p>}
        <Tabs label="總覽" active={tab} onSelect={setTab} className="overview-tabs"
          items={[{ id: "today", label: prefix }, { id: "days", label: "交易日" }, { id: "risk", label: "風險" }, { id: "review", label: "覆盤" }, { id: "general", label: "一般" }]}>
          {tab === "days" ? <DaysTab date={date} today={today} performance={data ? data.performance : state.error ? null : lastPerformance} />
            : !data ? <p className="panel-pad tab-note">{state.error ? "沒有資料可顯示；請重新整理。" : "讀取中…"}</p>
            : tab === "today" ? <div className="panel-pad"><TodayTab data={data} /></div>
            : tab === "risk" ? <RiskTab data={data} />
            : tab === "review" ? <ReviewTab data={data} />
            : <GeneralTab data={data} />}
        </Tabs>
      </Panel>
      <div className="home-main span-9">
        {data ? <HomeMain key={date} data={data} isToday={isToday} prefix={prefix} />
          : state.error ? <ErrorBlock message={state.error} /> : <LoadingBlock />}
      </div>
    </div>
  </PageFrame>;
}

function HomeMain({ data, isToday, prefix }: { data: HomeData; isToday: boolean; prefix: string }) {
  const { day } = data;
  const trades = day.trades.trades;
  const session = day.session;
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  // A selection that a refresh no longer lists falls back to the default.
  const selected = trades.find((trade) => trade.id === selectedId);
  const subject: DetailSubject = selected ? { kind: "trade", trade: selected } : defaultSubject(trades, session);
  return <>
    <PriceChartPanel session={session} decision={day.today.decision} trades={trades} tradingDate={day.trading_date} isToday={isToday} />
    <PositionPanel session={session} onOpenDetail={() => setDialogOpen(true)} />
    <TradeDetailPanel subject={subject} session={session} dayLabel={prefix} />
    <RecentTradesPanel trades={trades} date={day.trading_date} dayLabel={prefix} failed={day.today.status === "failed"}
      selectedId={subject.kind === "trade" ? subject.trade.id : null}
      onSelect={(trade) => {
        setSelectedId(trade.id);
        if (window.matchMedia(phoneQuery).matches) setDialogOpen(true);
      }} />
    <DetailDialog open={dialogOpen} title="交易明細" onClose={() => setDialogOpen(false)}>
      <TradeDetail subject={subject} session={session} dayLabel={prefix} />
    </DetailDialog>
  </>;
}
