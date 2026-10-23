import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { DataStatusNotice, EmptyBlock, LoadingBlock, Panel } from "../../components";
import { codeLabel, formatDuration, formatNumber, formatTime } from "../../format";
import { navigate } from "../../router";
import type { LogRow, LogsResponse } from "../../types";
import { apiStatus, PageFrame, PageReadError } from "../page-primitives";
import { logPageRows, useLogsFeed } from "../use-dashboard-data";

type StatusFilter = "all" | "failed" | "skipped" | "invalid";
const filters: Array<[StatusFilter, string]> = [["all", "全部"], ["failed", "失敗"], ["skipped", "略過"], ["invalid", "欄位無效"]];
// The Operation Log has only these four states (no warning level).
const statusWords: Record<string, string> = { started: "開始", succeeded: "成功", failed: "失敗", skipped: "略過" };

function statusWord(status: string | null): string {
  return (status ? statusWords[status.toLowerCase()] : undefined) ?? "未知";
}

function shown(row: LogRow, filter: StatusFilter): boolean {
  if (filter === "all") return true;
  if (filter === "invalid") return row.row_status === "invalid";
  return row.status?.toLowerCase() === filter;
}

// The raw stage and error code (this page is the technical drill-down), then the duration.
function message(row: LogRow): string {
  const error = row.error_code ? `：${codeLabel(row.error_code) ?? "未知代碼"} (${row.error_code})` : "";
  return `${row.stage ?? "—"}${error} · ${formatDuration(row.duration_ms)}`;
}

// What the server says about a row's details besides the allowlisted pairs.
function detailNotes(row: LogRow): string[] {
  return [
    ...(row.details_status === "omitted_size" ? ["細節超過 16 KiB，未顯示"] : []),
    ...(row.details_status === "invalid_json" ? ["細節不是有效 JSON"] : []),
    ...(row.details_status === "not_object" ? ["細節不是物件"] : []),
    ...(row.details_dropped_keys > 0 ? [`另有 ${formatNumber(row.details_dropped_keys)} 個欄位不在允許清單`] : []),
    ...(row.details_redacted ? ["含已遮蔽的值"] : []),
  ];
}

function LogDetails({ row }: { row: LogRow }) {
  if (!row.details && row.details_status === "none") return null;
  const pairs = Object.entries(row.details ?? {});
  const notes = detailNotes(row);
  return <details className="log-details"><summary>細節</summary>
    {pairs.map(([key, value]) => <div key={key} className="log-detail">{key} = {String(value)}</div>)}
    {notes.map(note => <div key={note} className="log-detail-note">{note}</div>)}
    {!pairs.length && !notes.length && <div className="log-detail-note">沒有可顯示的欄位</div>}
  </details>;
}

// Each page's window holds its own replay count and the windows overlap, so with more
// than one page reporting some the hidden total is only known to be at least the largest.
function hiddenReplayRows(pages: LogsResponse[]): string | null {
  const counts = pages.map(page => page.mode_mismatch_rows ?? 0).filter(count => count > 0);
  if (!counts.length) return null;
  return `已隱藏${counts.length > 1 ? "至少 " : " "}${formatNumber(Math.max(...counts))} 列非 Paper（replay）紀錄`;
}

// FreqUI's log viewer over the raw Operation Log rows of /api/logs: one monospace line
// per row, oldest first and scrolled to the newest, with a grey time, the coloured state
// (failures orange, rows with an invalid field amber) and "component - stage". 載入更早
// adds the 200 rows before the oldest loaded one; the minute tick re-reads the newest
// page. Reload and scroll-to-newest sit outside the frame on the right. The frame ends
// at the bottom of the window (on phones it is a fixed-height frame too), so the lines
// scroll inside it and the page itself does not grow.
export function LogsPage({ date, refreshNonce, onRefresh }: { date?: string; refreshNonce: number; onRefresh: () => void }) {
  const tradingDate = date ?? "";
  const [filter, setFilter] = useState<StatusFilter>("all");
  const feed = useLogsFeed(tradingDate, refreshNonce);
  const state = feed.newest;
  const data = state.data;
  const lines = useMemo(() => feed.rows.filter(row => shown(row, filter)), [feed.rows, filter]);
  const box = useRef<HTMLDivElement>(null);
  // Follows the newest line while the viewer is at the bottom; a viewer reading older
  // lines keeps their place through the minute refresh.
  const atBottom = useRef(true);
  useLayoutEffect(() => {
    if (atBottom.current && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [lines]);
  const toNewest = () => {
    atBottom.current = true;
    if (box.current) box.current.scrollTop = box.current.scrollHeight;
  };
  const filterName = filter === "all" ? "" : filters.find(([value]) => value === filter)?.[1] ?? "";
  const setDate = (value: string) => {
    atBottom.current = true;
    navigate(value ? { name: "logs", date: value } : { name: "logs" }, { replace: true });
  };
  const end = feed.olderBefore === null;
  const hidden = hiddenReplayRows(feed.pages);
  return (
    <PageFrame page="logs" title="執行日誌" state={state} status={apiStatus(data)} fill
      toolbar={<>
        <div className="filter-row">
          <label htmlFor="logs-date">交易日<input id="logs-date" type="date" value={tradingDate} onChange={(event) => setDate(event.target.value)} /></label>
          <button type="button" className="button button-small" disabled={!tradingDate} onClick={() => setDate("")}>清除</button>
          <div className="button-group" role="group" aria-label="狀態">
            {filters.map(([value, label]) => <button type="button" key={value} aria-pressed={filter === value} onClick={() => { atBottom.current = true; setFilter(value); }}>{label}</button>)}
          </div>
        </div>
        {data && <span className="toolbar-note" data-testid="logs-count">
          已載入 {formatNumber(feed.rows.length)} 列{filter === "all" ? "" : ` · 篩選 ${formatNumber(lines.length)} 列`}
          {feed.reset ? " · 有大量新紀錄，已重新從最新開始" : ""}
        </span>}
      </>}>
      {state.loading && !data ? <LoadingBlock /> : state.error ? <PageReadError message={state.error} /> : data ? (
        <div className="grid">
          <DataStatusNotice status={data.data_status} message="寫入端在佇列滿時會丟棄紀錄，日誌可能不完整" />
          <div className="log-pane">
            <Panel title="執行日誌" flush section="logs" className="log-panel"
              info="Operation Log 的原始列，只顯示允許清單內的細節欄位。欄位不合格時顯示「—」與「欄位無效」，不猜測。">
              {data.source.status !== "available" ? <p className="panel-line"><strong>{data.source.status === "not_configured" ? "沒有設定日誌來源" : "日誌來源無法讀取"}</strong></p> : <>
                {feed.pages.some(page => page.scan_truncated) && <p className="log-banner">掃描達上限：可能還有更早的紀錄，請按「載入更早」</p>}
                {hidden && <p className="log-banner">{hidden}</p>}
                <p className="log-older">
                  {end ? "已到最早紀錄" : <button type="button" className="text-link" disabled={feed.olderLoading} onClick={feed.loadOlder}>{feed.olderLoading ? "讀取更早紀錄…" : `載入更早 ${logPageRows} 列 ↑`}</button>}
                  {feed.olderError && <span className="text-bad"> 較早紀錄讀取失敗：更早的日誌未知，不是沒有</span>}
                </p>
                {lines.length ? <div ref={box} className="log-lines" tabIndex={0} role="region" aria-label="執行日誌內容"
                  onScroll={(event) => { const element = event.currentTarget; atBottom.current = element.scrollTop + element.clientHeight >= element.scrollHeight - 4; }}>
                  {lines.map(row => {
                    const failed = row.status?.toLowerCase() === "failed";
                    const invalid = row.row_status === "invalid";
                    return <div key={row.sequence} className={"log-line" + (failed ? " log-failed" : "") + (invalid ? " log-invalid" : "")}>
                      <span className="log-time">{row.occurred_at ? formatTime(row.occurred_at) : "時間無效"}</span> <span className="log-status">{statusWord(row.status)}</span> <span className="log-source">{row.component ?? "—"}</span> - <span className="log-message">{message(row)}</span>
                      {invalid && <span className="log-invalid-note"> 欄位無效：{row.invalid_fields.join("、")}</span>}
                      <LogDetails row={row} />
                    </div>;
                  })}
                </div> : <p className="panel-line log-empty">已載入的 {formatNumber(feed.rows.length)} 列中沒有{filterName}紀錄；{end ? "已到最早紀錄" : "按「載入更早」查看更多"}</p>}
              </>}
            </Panel>
            <div className="log-actions">
              <button type="button" className="button button-small" aria-label="重新讀取執行日誌" title="重新讀取" onClick={onRefresh}>↻</button>
              <button type="button" className="button button-small" aria-label="捲到最新紀錄" title="捲到最新" onClick={toNewest}>⤓</button>
            </div>
          </div>
        </div>
      ) : <EmptyBlock />}
    </PageFrame>
  );
}
