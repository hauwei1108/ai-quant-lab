// Synthetic /api/portfolio/positions, /api/portfolio/equity, /api/status and /api/logs
// for the preview, built from the preview world's own day records and performance, in
// the shapes internal/dashboard serves (portfolio_positions.go, portfolio_equity.go,
// status.go, logs.go). No account, database or network reader.
import type {
  APIMeta, EquityPoint, HistoricalDayResponse, HistoricalOperationsResponse, HistoricalPerformanceResponse, HistoricalTrade, LogRow, LogsResponse,
  PortfolioEquityResponse, PortfolioLot, PortfolioPositionsResponse, StatusCommand, StatusResponse,
} from "../src/types";
import { DASHBOARD_SCHEMA_VERSION } from "../src/contract";
import { at, iso } from "./market";

const modelCapital = 200_000;
const previewDigest = "sha256:" + "5e".repeat(32);

function meta(now: string, data_status: APIMeta["data_status"], evidence_as_of: string | null, unknown_fields: string[]): APIMeta {
  return { schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper", generated_at: now, evidence_as_of, data_status, unknown_fields,
    integrity: { chain: "verified", ledger: "verified", evidence_tail_sequence: 4120, untrusted_from_sequence: null, reason: null } };
}

// The open Portfolio lots of a day, as the book now. The account's realized P&L is the
// trusted ledger's lifetime net realized (portfolio_positions.go): every closed Portfolio
// round trip of the world, never a fallback 0.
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

// One flat_realized point at each known day's close, from the performance's cumulative net.
export function previewEquity(performance: HistoricalPerformanceResponse, now: string, maxPoints: number, ledgerStart: string): PortfolioEquityResponse {
  const points: EquityPoint[] = [];
  let highWater = 0, maxDrawdown = 0, maxDrawdownAt: string | null = null, peak = -Infinity, trough = Infinity, peakAt: string | null = null, troughAt: string | null = null;
  for (const point of performance.daily) {
    if (point.cumulative_net_realized_pnl_twd === null) continue;
    const equity = Math.floor(modelCapital + point.cumulative_net_realized_pnl_twd);
    const stamp = iso(at(point.trading_date, "13:46:00"));
    highWater = Math.max(highWater, equity);
    const drawdown = highWater - equity;
    if (drawdown > maxDrawdown) { maxDrawdown = drawdown; maxDrawdownAt = stamp; }
    if (equity > peak) { peak = equity; peakAt = stamp; }
    if (equity < trough) { trough = equity; troughAt = stamp; }
    points.push({ at: stamp, trading_date: point.trading_date, kind: "observation", basis: "flat_realized", equity_twd: equity, drawdown_twd: drawdown, drawdown_pct: drawdown / highWater * 100 });
  }
  const first = points[0], last = points[points.length - 1];
  const returned = points.slice(-maxPoints);
  // portfolio_equity.go: observed days before the ledger start are left out, and said so.
  const preLedger = performance.daily.some(point => point.day_evidence === "pre_ledger" && point.data_status !== "empty") ? ["equity.pre_ledger_days_excluded"] : [];
  return {
    ...meta(now, points.length ? (performance.data_status === "complete" && !preLedger.length ? "complete" : "partial") : "unknown", last?.at ?? null, preLedger),
    basis: "model_200k", model_capital_twd: modelCapital,
    window: { range: performance.range, from: performance.requested_from || null, to: performance.requested_to || null, ledger_start_trading_date: ledgerStart, date_basis: "cycle_trading_day" },
    summary: {
      start_equity_twd: first?.equity_twd ?? null, start_at: first?.at ?? null, end_equity_twd: last?.equity_twd ?? null, end_at: last?.at ?? null, end_status: last ? "current" : "unknown",
      change_twd: first && last ? last.equity_twd! - first.equity_twd! : null, return_pct: first && last ? (last.equity_twd! - first.equity_twd!) / first.equity_twd! * 100 : null,
      peak_equity_twd: points.length ? peak : null, peak_at: peakAt, trough_equity_twd: points.length ? trough : null, trough_at: troughAt, high_water_twd: points.length ? highWater : null,
      drawdown_reference: "since_ledger_start", max_drawdown_twd: points.length ? maxDrawdown : null, max_drawdown_pct: points.length ? maxDrawdown / highWater * 100 : null, max_drawdown_at: maxDrawdownAt,
      window_max_drawdown_twd: points.length ? maxDrawdown : null, window_max_drawdown_pct: points.length ? maxDrawdown / highWater * 100 : null,
      max_drawdown_status: points.length ? "observed_complete" : "unknown", sampling_interval_seconds: 60, current_drawdown_twd: last ? highWater - last.equity_twd! : null,
      observation_count: points.length, missed_gap_count: 0, scheduled_unobserved_seconds: 0,
    },
    points: returned,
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

// The Operation Log rows, newest first, as allowlisted rows.
// Like internal/dashboard/logs.go: the writer may drop rows, so a read page is always
// partial with logs.completeness unknown, also without rows.
export function previewLogs(operations: HistoricalOperationsResponse, now: string, limit: number, before?: number, tradingDate?: string): LogsResponse {
  const all: LogRow[] = operations.events.map((event, index) => ({
    sequence: operations.events.length - index, event_id: "preview-op-" + (operations.events.length - index), mode: "paper", trading_date: event.trading_date,
    date_basis: event.cycle_id === "agent-paper-" + event.trading_date.replaceAll("-", "") ? "cycle" : "civil", cycle_id: event.cycle_id, component: "runtime",
    stage: event.original_stage ?? event.stage, status: event.status, error_code: event.error_code ?? null, occurred_at: event.at, duration_ms: 0,
    row_status: "valid", invalid_fields: [], details: null, details_status: "none", details_bytes: 2, details_dropped_keys: 0, details_redacted: false,
  }));
  const rows = all.filter(row => (before === undefined || row.sequence < before) && (tradingDate === undefined || row.trading_date === tradingDate)).slice(0, limit);
  return {
    ...meta(now, "partial", rows[0]?.occurred_at ?? null, ["logs.completeness"]),
    source: { status: "available", tail_sequence: all[0]?.sequence ?? null }, completeness: "unknown", rows,
    next_before_sequence: rows.length === limit ? rows[rows.length - 1].sequence : null, scan_truncated: false, mode_mismatch_rows: 0,
  };
}
