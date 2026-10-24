// The preview scenarios of missing or degraded evidence: an unknown trading day in the
// history, degraded Phase 2a responses during a pending close, and the stopped service
// (internal/dashboard lazy_reader.go), in the shapes the Go server answers them.
import type { EquityPoint, LogsResponse, PortfolioEquityResponse, PortfolioPositionsResponse, StatusCommand, StatusResponse } from "../src/types";
import type { History } from "./history";
import { at, iso, previewToday } from "./market";
import { previewCommand } from "./portfolio";
import type { DayRecord, WorldOptions } from "./world";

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
// The last risk poll that recorded an account snapshot before the polls stopped.
const lastSnapshotBy = at(previewToday, "09:28:30");

// degraded: holding the multi-day long with a Close authorized at 10:29:28 and not yet
// confirmed, no account snapshot since 09:28 and a missed night after the open, a failed
// open this morning, alerts, and an Operation Log page with every kind of row the server
// can return. As on the server, every route withholds the mark the pending order makes
// unknown: today's /history/day position, its session and P&L, and the positions route.
export function degraded(today: DayRecord): Pick<WorldOptions, "portfolio"> {
  const day = today.day;
  const held = day.position.position;
  const snapshot = [...day.session.price_series].reverse().find(point => Date.parse(point.at) <= lastSnapshotBy && point.unrealized_pnl_twd !== null)!;
  const capturedAt = snapshot.at;
  // reader.go withPortfolioMark and pnl(): the value is unknown, the position is not
  // verified and the reason and the snapshot it names are kept.
  const position = { ...held, current_price_twd: snapshot.price_twd, unrealized_pnl_twd: null, as_of: capturedAt,
    mark_reason: "pending_order" as const, mark_captured_at: capturedAt, mark_basis: "account_snapshot" as const, verified: false };
  day.today.position = position;
  day.position.position = position;
  day.position.unknown_fields = unique([...day.position.unknown_fields, "position.unrealized_mark", "position.unrealized_pnl_twd"]);
  day.session.position = position;
  day.session.distance_to_stop_points = position.stop_price_twd === null ? null : Math.abs(snapshot.price_twd - position.stop_price_twd);
  const pnlUnknown = ["pnl.current_unrealized_pnl_twd", "pnl.cumulative_pnl_twd", "pnl.pending_order"];
  Object.assign(day.pnl, { current_unrealized_pnl_twd: null, cumulative_pnl_twd: null, unknown_fields: unique([...day.pnl.unknown_fields, ...pnlUnknown]),
    evidence_message: "有未完成的平倉委託，部位的未實現損益無法確認" });
  day.unknown_fields = unique([...day.unknown_fields, ...pnlUnknown, "position.unrealized_mark", "position.unrealized_pnl_twd"]);

  return { portfolio: {
    // portfolio_positions.go: a pending order withholds the mark and the book is unknown;
    // the account still names the snapshot it would price the book with.
    positions: (response: PortfolioPositionsResponse) => ({
      ...response, data_status: "partial", status: "unknown", status_reasons: ["pending_order"],
      unknown_fields: unique([...response.unknown_fields.filter(field => field !== "account.verified_equity_twd"), "account.unrealized_pnl_twd"]),
      pending_order: { client_order_id: "agent-paper-20260826-multi_day-exit-01", position_effect: "Close", lane: "multi_day", authorized_at: pendingAt, close_reason: "strategy_exit" },
      account: { ...response.account, verified_equity_twd: Math.floor(response.account.model_capital_twd + response.account.realized_pnl_twd! + snapshot.unrealized_pnl_twd!),
        captured_at: capturedAt, snapshot_age_seconds: Math.floor((Date.parse(response.generated_at) - Date.parse(capturedAt)) / 1000),
        unrealized_pnl_twd: null, unrealized_status: "unknown", unrealized_reason: "pending_order" },
      positions: (response.positions ?? []).map(lot => ({ ...lot, unrealized_pnl_twd: null, unrealized_status: "unknown", unrealized_basis: null,
        unknown_fields: unique([...lot.unknown_fields, "unrealized_pnl_twd"]) })),
    }),

    // portfolio_equity.go: the series ends at the 09:28 snapshot, so the end is stale with
    // its trailing gap; the polls of the night after the open were missed too, one gap
    // in the stretch between the open and that snapshot.
    equity: (response: PortfolioEquityResponse) => {
      const night = Date.parse("2026-08-21T23:10:00+08:00");
      const index = response.points.findIndex((point, i) => point.kind === "observation" && Date.parse(point.at) < night
        && response.points[i + 1]?.kind === "observation" && Date.parse(response.points[i + 1].at) > night);
      if (index < 0) return response;
      const previous = response.points[index];
      const gap: EquityPoint = { at: iso(Date.parse(previous.at) + 3 * 60_000), trading_date: previous.trading_date, kind: "gap", basis: null, equity_twd: null, drawdown_twd: null, drawdown_pct: null };
      const points = [...response.points.slice(0, index + 1), gap, ...response.points.slice(index + 1)];
      return {
        ...response, data_status: "partial", unknown_fields: unique([...response.unknown_fields, "equity.missed_observation_gap"]),
        summary: { ...response.summary, missed_gap_count: response.summary.missed_gap_count + 1, max_drawdown_status: "lower_bound" },
        points, downsampling: { ...response.downsampling, source_points: response.downsampling.source_points + 1, returned_points: points.length },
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
  } };
}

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
