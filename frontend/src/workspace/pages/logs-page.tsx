import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { DataStatusNotice, EmptyBlock, ErrorBlock, LoadingBlock, Panel } from "../../components";
import { codeLabel, formatNumber, formatTime, humanize } from "../../format";
import type { HistoricalOperation, HistoryRange } from "../../types";
import { historyStatus, PageFrame, SelectRange } from "../page-primitives";
import { useLogsData } from "../use-dashboard-data";

type StatusFilter = "all" | "failed" | "skipped";
const filters: Array<[StatusFilter, string]> = [["all", "全部"], ["failed", "失敗"], ["skipped", "略過"]];
// The records carry only these four states (no warning level), hence "流程事件", not "日誌等級".
const statusWords: Record<string, string> = { started: "開始", succeeded: "成功", failed: "失敗", skipped: "略過" };

function statusWord(status: string): string {
  return statusWords[status.toLowerCase()] ?? "未知";
}

function message(event: HistoricalOperation): string {
  const stage = humanize(event.stage) + (event.original_stage ? `（${event.original_stage}）` : "");
  const error = event.error_code ? `：${codeLabel(event.error_code) ?? "未知代碼"} (${event.error_code})` : "";
  return `${stage} ${event.human_status || humanize(event.status)}${error}`;
}

// FreqUI's log viewer for the flow events in /history/operations (there is no raw log
// API before Phase 2a): one monospace line per event, oldest first and scrolled to the
// newest, with a grey time, the coloured state (failures orange, the rest grey) and
// "source - message". Reload and scroll-to-newest sit outside the frame on the right.
export function LogsPage({ refreshNonce, onRefresh }: { refreshNonce: number; onRefresh: () => void }) {
  const [range, setRange] = useState<HistoryRange>("all");
  const [filter, setFilter] = useState<StatusFilter>("all");
  const state = useLogsData(range, refreshNonce);
  const data = state.data;
  const lines = useMemo(() => (data ? [...data.events].reverse().filter(event => filter === "all" || event.status.toLowerCase() === filter) : []), [data, filter]);
  const box = useRef<HTMLDivElement>(null);
  // Follows the newest line while the viewer is at the bottom; a viewer reading older
  // lines keeps their place through the minute refresh.
  const atBottom = useRef(true);
  useLayoutEffect(() => {
    if (atBottom.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines]);
  const toNewest = () => {
    const element = box.current;
    if (!element) return;
    atBottom.current = true;
    // On phones the frame does not scroll by itself, so the page scrolls to the last line.
    if (element.scrollHeight > element.clientHeight) element.scrollTop = element.scrollHeight;
    else element.lastElementChild?.scrollIntoView({ block: "end" });
  };
  const total = data?.total_records ?? null;
  const filterName = filters.find(([value]) => value === filter)?.[1] ?? "";
  return (
    <PageFrame page="logs" title="執行日誌" state={state} status={historyStatus(data)}
      toolbar={<>
        <div className="filter-row">
          <label htmlFor="logs-range">期間<SelectRange id="logs-range" value={range} setValue={setRange} /></label>
          <div className="button-group" role="group" aria-label="狀態">
            {filters.map(([value, label]) => <button type="button" key={value} aria-pressed={filter === value} onClick={() => { atBottom.current = true; setFilter(value); }}>{label}</button>)}
          </div>
        </div>
        {data && <span className="toolbar-note" data-testid="logs-count">
          {filter === "all" ? `${total === null ? "—" : formatNumber(total)} 個事件` : `${filterName} ${lines.length} 個 · 共 ${total === null ? "—" : formatNumber(total)} 個事件`}
          {total !== null && total > data.events.length ? ` · 只列出最近 ${data.events.length} 個` : ""}
        </span>}
      </>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <ErrorBlock message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message={data.data_message} missingDates={data.missing_dates} />
          <div className="log-pane">
            <Panel title="流程事件" flush section="logs" className="log-panel"
              info="技術事件與錯誤代碼只在這裡展開；首頁只保留白話狀態。資料只有開始、成功、失敗、略過四種狀態，沒有警告等級。">
              {lines.length ? <div ref={box} className="log-lines" tabIndex={0} role="region" aria-label="流程事件內容"
                onScroll={(event) => { const element = event.currentTarget; atBottom.current = element.scrollTop + element.clientHeight >= element.scrollHeight - 4; }}>
                {lines.map(event => {
                  const failed = event.status.toLowerCase() === "failed";
                  return <div key={event.id + "-" + event.at} className={"log-line" + (failed ? " log-failed" : "")}>
                    <span className="log-time">{formatTime(event.at)}</span> <span className="log-status">{statusWord(event.status)}</span> <span className="log-source">{humanize(event.source)}</span> - <span className="log-message">{message(event)}</span>
                  </div>;
                })}
              </div> : <EmptyBlock message={filter === "all" ? "這段期間沒有流程事件" : `這段期間沒有${filterName}的流程事件`} />}
            </Panel>
            <div className="log-actions">
              <button type="button" className="button button-small" aria-label="重新讀取流程事件" title="重新讀取" onClick={onRefresh}>↻</button>
              <button type="button" className="button button-small" aria-label="捲到最新事件" title="捲到最新" onClick={toNewest}>⤓</button>
            </div>
          </div>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
