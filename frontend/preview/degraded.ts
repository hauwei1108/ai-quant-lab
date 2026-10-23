// The preview scenarios of missing or degraded evidence: an unknown trading day in the
// history, degraded Phase 2a responses during a pending close, and the stopped service
// (internal/dashboard lazy_reader.go), in the shapes the Go server answers them.
import type { EquityPoint, LogsResponse, PortfolioEquityResponse, PortfolioPositionsResponse, StatusCommand, StatusResponse } from "../src/types";
import type { History } from "./history";
import { at, iso, previewToday } from "./market";
import { previewCommand } from "./portfolio";
import type { PortfolioOverrides, WorldOptions } from "./world";

const unique = (values: string[]) => [...new Set(values)].sort();

// unknown-day: the ledger starts on 2026-07-08, so 07-06 and 07-07 are pre_ledger days
// with evidence; 2026-08-12 never closed (day_not_closed), so the cascade starts there;
// 2026-08-25 kept no 60-second marks, as on every Portfolio day.
export function unknownDay(history: History): Pick<WorldOptions, "ledgerStart"> {
  for (const record of history.records) {
    const date = record.day.trading_date;
    if (date === "2026-08-12") {
      record.evidence = "unknown";
      record.unknownReason = "day_not_closed";
    }
    if (date === "2026-08-25") {
      record.day.session.price_series = [];
      record.day.session.unknown_fields = unique([...record.day.session.unknown_fields, "session.price_series"]);
      record.day.unknown_fields = unique([...record.day.unknown_fields, "session.price_series"]);
    }
  }
  return { ledgerStart: "2026-07-08" };
}

const pendingAt = iso(at(previewToday, "10:29:28"));

// degraded: holding the multi-day long with a Close authorized at 10:29:28 and not yet
// confirmed, two missed polls in the equity, a failed open this morning, alerts, and an
// Operation Log page with every kind of row the server can return.
export const degradedPortfolio: PortfolioOverrides = {
  // portfolio_positions.go: a pending order withholds the mark, the book is unknown.
  positions: (response: PortfolioPositionsResponse) => ({
    ...response, data_status: "partial", status: "unknown", status_reasons: ["pending_order"],
    unknown_fields: unique([...response.unknown_fields, "account.unrealized_pnl_twd"]),
    pending_order: { client_order_id: "agent-paper-20260826-multi_day-exit-01", position_effect: "Close", lane: "multi_day", authorized_at: pendingAt, close_reason: "strategy_exit" },
    account: { ...response.account, unrealized_pnl_twd: null, unrealized_status: "unknown", unrealized_reason: "pending_order" },
    positions: (response.positions ?? []).map(lot => ({ ...lot, unrealized_pnl_twd: null, unrealized_status: "unknown", unrealized_basis: null,
      unknown_fields: unique([...lot.unknown_fields, "unrealized_pnl_twd"]) })),
  }),

  // portfolio_equity.go: a missed poll is a gap point; one at the end makes the end stale.
  equity: (response: PortfolioEquityResponse) => {
    if (!response.points.length) return response;
    const gap = (instant: string, tradingDate: string): EquityPoint => ({ at: instant, trading_date: tradingDate, kind: "gap", basis: null, equity_twd: null, drawdown_twd: null, drawdown_pct: null });
    const inWindow = (date: string) => (!response.window.from || date >= response.window.from) && (!response.window.to || date <= response.window.to);
    const middle = gap("2026-08-21T23:10:00+08:00", "2026-08-24");
    const end = gap("2026-08-26T09:31:00+08:00", previewToday);
    const gaps = [middle, end].filter(point => inWindow(point.trading_date!));
    if (!gaps.length) return response;
    const points = [...response.points, ...gaps].sort((left, right) => Date.parse(left.at) - Date.parse(right.at));
    const stale = gaps.includes(end);
    return {
      ...response, data_status: "partial",
      unknown_fields: unique([...response.unknown_fields, "equity.missed_observation_gap", ...(stale ? ["equity.current_drawdown_twd"] : [])]),
      summary: { ...response.summary, missed_gap_count: gaps.length, max_drawdown_status: "lower_bound",
        ...(stale ? { end_status: "stale" as const, current_drawdown_twd: null } : {}) },
      points,
      downsampling: { ...response.downsampling, source_points: response.downsampling.source_points + gaps.length, returned_points: points.length },
    };
  },

  status: (response: StatusResponse) => ({
    ...response,
    ledger: { ...response.ledger, pending_order: true },
    commands: { ...response.commands, items: [
      previewCommand(previewToday, "paper-portfolio.open-daily", iso(at(previewToday, "08:47:00")), "exit_failed", "unknown", 9001),
      previewCommand(previewToday, "paper-portfolio.poll-risk", iso(at(previewToday, "10:29:30")), "exit_ok", "order_intent_authorized", 9070),
    ] },
    alerts: { status: "available", recorded_total: 2, resolution: "unknown", latest: [
      { alert_id: "preview-alert-0002", severity: "warning", code: "paper_poll_failed", created_at: iso(at(previewToday, "10:12:05")), occurred_at: iso(at(previewToday, "10:12:00")),
        release_id: "tmf-portfolio-paper-preview", schedule_id: null, delivery_status: "delivered", delivery_at: iso(at(previewToday, "10:12:20")) },
      { alert_id: "preview-alert-0001", severity: "critical", code: "paper_failed", created_at: iso(at(previewToday, "08:47:05")), occurred_at: iso(at(previewToday, "08:47:01")),
        release_id: "tmf-portfolio-paper-preview", schedule_id: null, delivery_status: "failed", delivery_at: iso(at(previewToday, "08:47:35")) },
    ] },
  }),

  // logs.go: the newest page hit the scan limit and holds an invalid row, allowlisted,
  // oversized and unparseable details, a timed row and hidden replay rows.
  logs: (response: LogsResponse, _limit: number, before?: number) => {
    if (before !== undefined) return response;
    const rows = response.rows.map((row, index) => {
      if (index === 0) return { ...row, duration_ms: 1250, details: { exit_code: 1 }, details_status: "allowlisted" as const, details_bytes: 15 };
      if (index === 1) return { ...row, event_id: null, row_status: "invalid" as const, invalid_fields: ["event_id"] };
      if (index === 2) return { ...row, details: null, details_status: "omitted_size" as const, details_bytes: 20_480 };
      if (index === 3) return { ...row, details: null, details_status: "invalid_json" as const, details_bytes: 9 };
      return row;
    });
    return { ...response, rows, scan_truncated: true, mode_mismatch_rows: 3 };
  },
};

// stopped: the store cannot be opened, so LazyReader.Status answers from the clock, the
// Runtime context and what the shared cache still holds (here nothing). stopped-cache:
// the cache still holds the Operation Log generation (commands from the last read, stale).
export function stoppedStatus(cachedCommands: StatusCommand[] | null): (response: StatusResponse) => StatusResponse {
  return (response) => {
    const cached = cachedCommands !== null;
    return {
      ...response, data_status: "partial", evidence_as_of: null,
      integrity: { chain: "unavailable", ledger: "unavailable", evidence_tail_sequence: null, untrusted_from_sequence: null, reason: null },
      unknown_fields: unique(["status.host_state", "status.running_paper_image", "status.dashboard_image", "status.missing_tables", "identity.paper_release.release_state",
        "identity.paper_release.corroborated", "identity.paper_image.recorded_digest", "ledger.unavailable", cached ? "commands.evidence_stale" : "commands.unavailable", "alerts", "alerts.resolution"]),
      identity: {
        paper_release: { ...response.identity.paper_release, release_state: null, release_updated_at: null, corroborated: null },
        paper_image: { bound_digest: response.identity.paper_image.bound_digest, recorded_digest: null, recorded_at: null, recorded_source: null },
      },
      ledger: { status: "unavailable", revision: null, event_sequence: null, reason: "runtime_db_unavailable", cycle_trading_date: null, recorded_at: null, pending_order: null, integrity_reasons: [] },
      commands: { source: "operation_log", completeness: "unknown", status: cached ? "available" : "unavailable", items: cachedCommands ?? [] },
      alerts: { status: "unavailable", recorded_total: null, resolution: "unknown", latest: [] },
      cache: cached
        ? { ...response.cache, state: "warm", runtime_tail_sequence: null, equity_bytes: 0, retained_bytes: 2_100_000, retained_bytes_per_trading_day: null }
        : { state: "empty", runtime_tail_sequence: null, operation_log_tail_sequence: null, retained_bytes: 0, budget_bytes: response.cache.budget_bytes, equity_bytes: 0,
          equity_budget_bytes: response.cache.equity_budget_bytes, retained_bytes_per_trading_day: null, revalidation_passes: 0, last_revalidation_at: null },
      data_sources: { runtime_db: "unavailable", operation_log: cached ? "available" : "unavailable", missing_tables: [] },
    };
  };
}
