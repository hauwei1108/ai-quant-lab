// Synthetic /api/portfolio/positions, /api/portfolio/equity, /api/status and /api/logs
// for the preview, built from the preview world's own day records, ledger rows and
// performance, in the shapes internal/dashboard serves (portfolio_positions.go, portfolio_equity.go,
// status.go, logs.go). No account, database or network reader.
import type {
  APIMeta, EquityPoint, HistoricalDayResponse, HistoricalPerformanceResponse, HistoricalTrade, LogRow, LogsResponse,
  PortfolioEquityResponse, PortfolioLot, PortfolioPositionsResponse, StatusCommand, StatusResponse, TimelineEvent,
} from "../src/types";
import { DASHBOARD_SCHEMA_VERSION } from "../src/contract";
import { addDays, at, calendarDates, isTradingDate, iso, sessionWindow } from "./market";

const modelCapital = 200_000;
const previewDigest = "sha256:" + "5e".repeat(32);

function meta(now: string, data_status: APIMeta["data_status"], evidence_as_of: string | null, unknown_fields: string[]): APIMeta {
  return { schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper", generated_at: now, evidence_as_of, data_status, unknown_fields,
    integrity: { chain: "verified", ledger: "verified", evidence_tail_sequence: 4120, untrusted_from_sequence: null, reason: null } };
}

// The open Portfolio lots of a day, as the book now. The account's realized P&L is the
// trusted ledger's lifetime net realized (portfolio_positions.go): every closed Portfolio
// round trip of the world, never a fallback 0, so its verified equity is the end of the
// ledger's equity series (previewLedgerSeries).
export function previewPositions(day: HistoricalDayResponse | undefined, rows: HistoricalTrade[], now: string): PortfolioPositionsResponse {
  const open = (day?.trades.trades ?? []).filter(row => row.source === "portfolio_ledger" && row.lifecycle === "open");
  const unrealized = day?.pnl.current_unrealized_pnl_twd ?? null;
  const lots: PortfolioLot[] = open.map((row: HistoricalTrade) => ({
    lane: row.lane === "multi_day" ? "multi_day" : "day", position_id: row.position_id ?? row.id, entry_order_id: row.id, strategy_id: row.strategy_id,
    strategy_version: row.strategy_version, product: "TMF", contract: row.contract, side: row.direction === "short" ? "short" : "long", contracts: row.quantity ?? 1,
    price_unit: "index_points", entry_price_twd: row.entry_price_twd ?? 0, stop_price_twd: row.stop_price_twd ?? 0, planned_loss_twd: row.planned_loss_twd ?? 0,
    model_round_trip_cost_twd: 160, entry_cycle_id: row.cycle_id, entry_trading_date: row.entry_trading_date, entry_recorded_at: row.entry_recorded_at,
    entry_authorized_at: row.entry_authorized_at, holding_trading_days: row.holding_trading_days ?? 0, maximum_holding_days: row.lane === "multi_day" ? 5 : 1,
    unrealized_pnl_twd: open.length === 1 ? unrealized : null, unrealized_status: unrealized === null ? "unknown" : "known",
    unrealized_basis: open.length === 1 && unrealized !== null ? "single_lot_account_residual" : null,
    unknown_fields: ["entry_at", ...(open.length === 1 && unrealized !== null ? [] : ["unrealized_pnl_twd"])],
  }));
  const realized = rows.filter(row => row.source === "portfolio_ledger" && row.lifecycle === "closed" && row.net_pnl_twd !== null).reduce((sum, row) => sum + row.net_pnl_twd!, 0);
  // A held book without a mark has no account snapshot to price it (no_snapshot).
  const known = lots.length === 0 || unrealized !== null;
  const unrealizedNow = lots.length ? unrealized : 0;
  return {
    ...meta(now, known ? "complete" : "partial", day?.evidence_as_of ?? null, known ? [] : ["account.verified_equity_twd", "account.unrealized_pnl_twd"]),
    status: lots.length ? "holding" : "flat", status_reasons: [],
    ledger: { revision: 412, event_sequence: 4118, recorded_at: day?.evidence_as_of ?? now, integrity: "verified", untrusted_from_sequence: null, untrusted_reason: null },
    last_verified_state: null, pending_order: null,
    account: { basis: "model_200k", model_capital_twd: modelCapital, verified_equity_twd: unrealizedNow === null ? null : Math.floor(modelCapital + realized + unrealizedNow),
      captured_at: known ? day?.evidence_as_of ?? now : null, snapshot_age_seconds: known ? 30 : null, realized_pnl_twd: realized, unrealized_pnl_twd: unrealizedNow,
      unrealized_status: lots.length ? (known ? "known" : "unknown") : "zero_flat", unrealized_reason: known ? null : "no_snapshot",
      gross_contracts: lots.reduce((sum, lot) => sum + lot.contracts, 0) },
    positions: lots,
  };
}

// One point of the model ledger's equity series (equity_series.go): the account a ledger
// row recorded (verified_snapshot) or its flat value (flat_realized), and whether the
// book stayed exposed after it.
export interface LedgerPoint { at: number; tradingDate: string; equity: number; basis: "verified_snapshot" | "flat_realized"; exposed: boolean }

// The world's ledger rows as the series records them, whatever the day classes: the
// ledger's first row (the model capital, at its first cycle's night open), each Portfolio
// open (the book's value so far) and close (its new realized net, flat_realized once no
// lot is left), each closed day's completed_trading_date row (flat_realized while no lot
// is held), and the account snapshot that prices an open book (book.account, as
// /api/portfolio/positions reads it). As in the series, a run of unexposed points of one
// value keeps only its first and last. The risk polls are not drawn: a held stretch
// between two rows counts as observed.
export function previewLedgerSeries(rows: HistoricalTrade[], ledgerStart: string, closedDays: string[], book: PortfolioPositionsResponse, today: string): LedgerPoint[] {
  type Change = { at: number; date: string; id: string | null; net: number | null };
  const changes: Change[] = closedDays.filter(date => date >= ledgerStart).map(date => ({ at: at(date, "13:46:00"), date, id: null, net: null }));
  for (const row of rows) {
    if (row.source !== "portfolio_ledger") continue;
    if (row.entry_recorded_at) changes.push({ at: Date.parse(row.entry_recorded_at), date: row.entry_trading_date ?? row.trading_date, id: row.id, net: null });
    if (row.lifecycle === "closed" && row.net_pnl_twd !== null && row.exit_at) changes.push({ at: Date.parse(row.exit_at), date: row.exit_trading_date ?? row.trading_date, id: row.id, net: row.net_pnl_twd });
  }
  // A close sorts before an open at the same instant.
  const opens = (change: Change) => (change.id !== null && change.net === null ? 1 : 0);
  changes.sort((left, right) => left.at - right.at || opens(left) - opens(right));
  const points: LedgerPoint[] = [{ at: sessionWindow(ledgerStart, "night").open, tradingDate: ledgerStart, equity: modelCapital, basis: "flat_realized", exposed: false }];
  const open = new Set<string>();
  let realized = 0;
  for (const change of changes) {
    if (change.id === null && open.size) continue;
    if (change.id !== null && change.net === null) open.add(change.id);
    if (change.net !== null) { open.delete(change.id!); realized += change.net; }
    points.push({ at: change.at, tradingDate: change.date, equity: Math.floor(modelCapital + realized), basis: open.size ? "verified_snapshot" : "flat_realized", exposed: open.size > 0 });
  }
  const { verified_equity_twd: equity, captured_at: captured } = book.account;
  if ((book.positions ?? []).length && equity !== null && captured) points.push({ at: Date.parse(captured), tradingDate: today, equity, basis: "verified_snapshot", exposed: true });
  points.sort((left, right) => left.at - right.at);
  const flatRun = (point: LedgerPoint | undefined, equity: number) => !!point && !point.exposed && point.equity === equity;
  return points.filter((point, index) => !(flatRun(point, point.equity) && flatRun(points[index - 1], point.equity) && flatRun(points[index + 1], point.equity)));
}

const minute = 60_000;
// Three risk polls (mark_status.go markFreshness).
const pollGap = 3 * minute;
const percentOf = (part: number, whole: number) => (whole > 0 ? part / whole * 100 : null);

// How much of (from, to) lies in the inner poll windows: the day session from its open +5
// minutes to its close -5, the night session from its open +3 to its close -13.
function innerPollOverlap(from: number, to: number): number {
  const overlap = (start: number, end: number) => Math.max(0, Math.min(end, to) - Math.max(start, from));
  let total = 0;
  for (const date of calendarDates(iso(from).slice(0, 10), addDays(iso(to).slice(0, 10), 7)).filter(isTradingDate)) {
    const day = sessionWindow(date, "day"), night = sessionWindow(date, "night");
    total += overlap(day.open + 5 * minute, day.close - 5 * minute) + overlap(night.open + 3 * minute, night.close - 13 * minute);
  }
  return total;
}

// The window's equity line from the ledger series, as portfolio_equity.go walks it: "all"
// runs from the ledger start, a window's points are those of its cycles (the night open
// before its first trading day to 15:00 of its last), the high water runs since the
// ledger start, and an exposed book after the last point is a trailing gap up to the
// earlier of now and the last day session close (stale when it overlaps the inner poll
// windows by more than three polls, last_session_mark otherwise).
export function previewEquity(series: LedgerPoint[], performance: HistoricalPerformanceResponse, now: string, maxPoints: number, ledgerStart: string): PortfolioEquityResponse {
  const from = performance.range === "all" ? ledgerStart : performance.requested_from;
  const to = performance.requested_to;
  const days = from && to && from <= to ? calendarDates(from, to).filter(isTradingDate) : [];
  const first = days[0], last = days[days.length - 1];
  const start = first ? sessionWindow(first, "night").open : 0, end = last ? at(last, "15:00:00") : 0;
  const inWindow = days.length ? series.filter(point => point.at >= start && point.at < end) : [];
  let highWater: number | null = null;
  for (const point of series) if (point.at < start && (highWater === null || point.equity > highWater)) highWater = point.equity;
  const points: EquityPoint[] = [];
  let maxDrawdown = 0, maxDrawdownHigh = 0, maxDrawdownAt: string | null = null, windowHigh = 0, windowMaxDrawdown = 0, windowMaxDrawdownHigh = 0;
  let peak: EquityPoint | null = null, trough: EquityPoint | null = null;
  for (const [index, point] of inWindow.entries()) {
    if (highWater === null || point.equity > highWater) highWater = point.equity;
    if (index === 0 || point.equity > windowHigh) windowHigh = point.equity;
    const drawdown = highWater - point.equity;
    const output: EquityPoint = { at: iso(point.at), trading_date: point.tradingDate, kind: "observation", basis: point.basis, equity_twd: point.equity, drawdown_twd: drawdown, drawdown_pct: percentOf(drawdown, highWater) };
    if (index === 0 || drawdown > maxDrawdown) { maxDrawdown = drawdown; maxDrawdownHigh = highWater; maxDrawdownAt = output.at; }
    if (windowHigh - point.equity > windowMaxDrawdown) { windowMaxDrawdown = windowHigh - point.equity; windowMaxDrawdownHigh = windowHigh; }
    if (!peak || point.equity > peak.equity_twd!) peak = output;
    if (!trough || point.equity < trough.equity_twd!) trough = output;
    points.push(output);
  }
  const head = inWindow[0], tail = inWindow[inWindow.length - 1];
  let endStatus: PortfolioEquityResponse["summary"]["end_status"] = tail ? "current" : "unknown";
  let missed = 0, scheduled = 0;
  const until = last ? Math.min(sessionWindow(last, "day").close, Date.parse(now)) : 0;
  if (tail?.exposed && until - tail.at > pollGap) {
    const overlap = innerPollOverlap(tail.at, until);
    const stale = overlap > pollGap;
    endStatus = stale ? "stale" : "last_session_mark";
    scheduled = until - tail.at - (stale ? overlap : 0);
    if (stale) {
      points.push({ at: iso(tail.at + pollGap), trading_date: tail.tradingDate, kind: "gap", basis: null, equity_twd: null, drawdown_twd: null, drawdown_pct: null });
      missed++;
    }
  }
  const returned = points.slice(-maxPoints);
  // portfolio_equity.go: observed days before the ledger start are left out, and said so.
  const preLedger = performance.daily.some(point => point.day_evidence === "pre_ledger" && point.data_status !== "empty" && !!from && point.trading_date >= from) ? ["equity.pre_ledger_days_excluded"] : [];
  const summary: PortfolioEquityResponse["summary"] = {
    start_equity_twd: head?.equity ?? null, start_at: head ? iso(head.at) : null, end_equity_twd: tail?.equity ?? null, end_at: tail ? iso(tail.at) : null, end_status: endStatus,
    change_twd: head && tail ? tail.equity - head.equity : null, return_pct: head && tail ? percentOf(tail.equity - head.equity, head.equity) : null,
    peak_equity_twd: peak?.equity_twd ?? null, peak_at: peak?.at ?? null, trough_equity_twd: trough?.equity_twd ?? null, trough_at: trough?.at ?? null, high_water_twd: tail ? highWater : null,
    drawdown_reference: "since_ledger_start", max_drawdown_twd: tail ? maxDrawdown : null, max_drawdown_pct: tail ? percentOf(maxDrawdown, maxDrawdownHigh) : null, max_drawdown_at: maxDrawdownAt,
    window_max_drawdown_twd: tail ? windowMaxDrawdown : null, window_max_drawdown_pct: tail ? percentOf(windowMaxDrawdown, windowMaxDrawdownHigh) : null,
    max_drawdown_status: !tail ? "unknown" : missed ? "lower_bound" : "observed_complete", sampling_interval_seconds: 60,
    current_drawdown_twd: endStatus === "current" ? highWater! - tail!.equity : null,
    observation_count: inWindow.length, missed_gap_count: missed, scheduled_unobserved_seconds: tail ? Math.floor(scheduled / 1000) : null,
  };
  const unknown = [...preLedger, ...(missed ? ["equity.missed_observation_gap"] : []), ...(summary.end_equity_twd === null ? ["equity.end_equity_twd"] : []),
    ...(summary.current_drawdown_twd === null ? ["equity.current_drawdown_twd"] : []), ...(summary.scheduled_unobserved_seconds === null ? ["equity.scheduled_unobserved_seconds"] : [])];
  const recorded = series.filter(point => point.at <= Date.parse(now)).pop();
  return {
    ...meta(now, !tail ? "unknown" : missed || preLedger.length ? "partial" : "complete", recorded ? iso(recorded.at) : null, [...new Set(unknown)].sort()),
    basis: "model_200k", model_capital_twd: modelCapital,
    window: { range: performance.range, from: days.length ? from : null, to: days.length ? to : null, ledger_start_trading_date: ledgerStart, date_basis: "cycle_trading_day" },
    summary, points: returned,
    downsampling: { method: "m4_with_drawdown", status: "within_budget", source_points: points.length, returned_points: returned.length, max_points: maxPoints, applied: returned.length < points.length },
  };
}

// A command's latest run under today's Portfolio cycle: started a second before its end.
export function previewCommand(today: string, stage: string, terminal: string, result: "exit_ok" | "exit_failed", outcome: NonNullable<StatusCommand["last_outcome"]>, sequence: number): StatusCommand {
  const failed = result === "exit_failed";
  return { stage, cycle_id: "agent-paper-" + today.replaceAll("-", ""), trading_date: today, date_basis: "cycle", last_process_result: result,
    last_started_at: iso(Date.parse(terminal) - 1000), last_terminal_at: terminal, started_sequence: sequence, terminal_sequence: sequence + 1,
    error_code: failed ? "action_failed" : null, exit_code: failed ? 1 : 0, last_outcome: outcome };
}

// The day's Portfolio commands as the scenario clock has reached them (the stages the
// quant-cloud-runtime CLI logs for the Host's day work): the 08:47 open from the daily
// selection, the last risk poll (13:42 once the session closed) and the 13:45 session close.
function previewCommands(today: string, now: string, opened: boolean): StatusCommand[] {
  const closed = Date.parse(now) >= at(today, "13:45:00");
  const poll = closed ? iso(at(today, "13:42:00")) : iso(Date.parse(now) - 30_000);
  return [
    previewCommand(today, "paper-portfolio.open-daily", iso(at(today, "08:47:00")), "exit_ok", opened ? "opened" : "no_action", 9001),
    previewCommand(today, "paper-portfolio.poll-risk", poll, "exit_ok", "no_action", 9040),
    ...(closed ? [previewCommand(today, "paper-portfolio.close-session", iso(at(today, "13:45:00")), "exit_ok", "no_action", 9046)] : []),
  ];
}

// The Dashboard status: the preview clock's trading day and a warm cache. opened: a
// Portfolio lot was entered today.
export function previewStatus(today: string, now: string, opened: boolean): StatusResponse {
  return {
    ...meta(now, "complete", now, ["status.host_state", "status.running_paper_image", "status.dashboard_image", "alerts.resolution"]),
    clock: { current_trading_date: today, session: "day", calendar: "available" },
    identity: {
      paper_release: { release_id: "tmf-portfolio-paper-preview", source: "runtime_context", status: "bound", reason: null, release_state: "canary", release_updated_at: iso(at(today, "08:00:00")), corroborated: true },
      paper_image: { bound_digest: previewDigest, recorded_digest: previewDigest, recorded_at: iso(at(today, "08:20:00")), recorded_source: "decision_worker_receipt" },
    },
    ledger: { status: "verified", revision: 412, event_sequence: 4118, reason: null, cycle_trading_date: today, recorded_at: now, pending_order: false, integrity_reasons: [] },
    commands: { source: "operation_log", completeness: "unknown", status: "available", items: previewCommands(today, now, opened) },
    alerts: { status: "available", recorded_total: 0, resolution: "unknown", latest: [] },
    cache: { state: "warm", runtime_tail_sequence: 4120, operation_log_tail_sequence: 9050, retained_bytes: 12_400_000, budget_bytes: 50_331_648, equity_bytes: 410_000,
      equity_budget_bytes: 8_388_608, retained_bytes_per_trading_day: 300_000, revalidation_passes: 3, last_revalidation_at: now },
    data_sources: { runtime_db: "available", operation_log: "available", missing_tables: [] },
  };
}

// The Operation Log rows, newest first, as allowlisted rows built from the world's dated
// timeline items (given newest first).
// Like internal/dashboard/logs.go: the writer may drop rows, so a read page is always
// partial with logs.completeness unknown, also without rows.
export function previewLogs(events: Array<TimelineEvent & { trading_date: string }>, now: string, limit: number, before?: number, tradingDate?: string): LogsResponse {
  const all: LogRow[] = events.map((event, index) => ({
    sequence: events.length - index, event_id: "preview-op-" + (events.length - index), mode: "paper", trading_date: event.trading_date,
    date_basis: event.cycle_id === "agent-paper-" + event.trading_date.replaceAll("-", "") ? "cycle" : "civil", cycle_id: event.cycle_id, component: "runtime",
    stage: event.original_stage || event.stage, status: event.status, error_code: event.error_code || null, occurred_at: event.at, duration_ms: 0,
    row_status: "valid", invalid_fields: [], details: null, details_status: "none", details_bytes: 2, details_dropped_keys: 0, details_redacted: false,
  }));
  const rows = all.filter(row => (before === undefined || row.sequence < before) && (tradingDate === undefined || row.trading_date === tradingDate)).slice(0, limit);
  return {
    ...meta(now, "partial", rows[0]?.occurred_at ?? null, ["logs.completeness"]),
    source: { status: "available", tail_sequence: all[0]?.sequence ?? null }, completeness: "unknown", rows,
    next_before_sequence: rows.length === limit ? rows[rows.length - 1].sequence : null, scan_truncated: false, mode_mismatch_rows: 0,
  };
}
