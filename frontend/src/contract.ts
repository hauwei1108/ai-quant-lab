import type {
  APIDataStatus,
  DayEvidence,
  HistoricalDayResponse,
  HistoricalOperationsResponse,
  HistoricalPerformanceResponse,
  HistoricalStrategiesResponse,
  HistoricalTradesResponse,
  TradeLifecycle,
} from "./types";

// The read-model contract version this build understands (internal/dashboard SchemaVersion).
export const DASHBOARD_SCHEMA_VERSION = 2;

export interface DashboardContractFixture {
  schema_version: number;
  historical_day: HistoricalDayResponse;
  historical_performance: HistoricalPerformanceResponse;
  historical_trades: HistoricalTradesResponse;
  historical_strategies: HistoricalStrategiesResponse;
  historical_operations: HistoricalOperationsResponse;
}

type JSONRecord = Record<string, unknown>;

const dataStatuses = new Set<APIDataStatus>([
  "complete",
  "partial",
  "unknown",
  "unavailable",
  "empty",
]);
const dayEvidence = new Set<DayEvidence>(["closed", "idle_flat", "proven_without_marker", "in_progress", "unknown", "pre_ledger", "future"]);
const lifecycles = new Set<TradeLifecycle>(["closed", "open", "observation"]);

function fail(location: string, expected: string): never {
  throw new Error(location + " must be " + expected);
}

function record(value: unknown, location: string): JSONRecord {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    fail(location, "an object");
  }
  return value as JSONRecord;
}

function required(value: JSONRecord, key: string, location: string): unknown {
  if (!(key in value)) fail(location + "." + key, "present");
  return value[key];
}

function stringValue(value: unknown, location: string): void {
  if (typeof value !== "string") fail(location, "a string");
}

function booleanValue(value: unknown, location: string): void {
  if (typeof value !== "boolean") fail(location, "a boolean");
}

function nullableNumber(value: unknown, location: string): void {
  if (value !== null && typeof value !== "number")
    fail(location, "a number or null");
}

function nullableString(value: unknown, location: string): void {
  if (value !== null && typeof value !== "string")
    fail(location, "a string or null");
}

function nullableBoolean(value: unknown, location: string): void {
  if (value !== null && typeof value !== "boolean")
    fail(location, "a boolean or null");
}

function stringArray(value: unknown, location: string): void {
  if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
    fail(location, "a string array");
  }
}

function oneOf(value: unknown, allowed: ReadonlySet<string>, location: string, nullable = false): void {
  if (nullable && value === null) return;
  if (typeof value !== "string" || !allowed.has(value)) fail(location, "one of " + [...allowed].join(", ") + (nullable ? " or null" : ""));
}

function dataStatus(value: unknown, location: string): void {
  oneOf(value, dataStatuses, location);
}

function integrity(value: unknown, location: string): void {
  const result = record(value, location);
  oneOf(required(result, "chain", location), new Set(["verified", "untrusted"]), location + ".chain");
  oneOf(required(result, "ledger", location), new Set(["verified", "untrusted", "unavailable"]), location + ".ledger");
  for (const key of ["evidence_tail_sequence", "untrusted_from_sequence"]) nullableNumber(required(result, key, location), location + "." + key);
  nullableString(required(result, "reason", location), location + ".reason");
}

function schemaVersion(value: JSONRecord, location: string): void {
  if (required(value, "schema_version", location) !== DASHBOARD_SCHEMA_VERSION)
    fail(location + ".schema_version", String(DASHBOARD_SCHEMA_VERSION));
}

function responseMeta(value: unknown, location: string): JSONRecord {
  const result = record(value, location);
  schemaVersion(result, location);
  const mode = required(result, "mode", location);
  if (mode !== "paper" && mode !== "live")
    fail(location + ".mode", "paper or live");
  stringValue(
    required(result, "trading_date", location),
    location + ".trading_date",
  );
  stringArray(
    required(result, "unknown_fields", location),
    location + ".unknown_fields",
  );
  nullableString(required(result, "evidence_as_of", location), location + ".evidence_as_of");
  integrity(required(result, "integrity", location), location + ".integrity");
  return result;
}

function historyMeta(value: unknown, location: string): JSONRecord {
  const result = record(value, location);
  schemaVersion(result, location);
  const mode = required(result, "mode", location);
  if (mode !== "paper" && mode !== "live")
    fail(location + ".mode", "paper or live");
  for (const key of [
    "range",
    "requested_from",
    "requested_to",
    "data_message",
  ]) {
    stringValue(required(result, key, location), location + "." + key);
  }
  nullableString(
    required(result, "available_from", location),
    location + ".available_from",
  );
  nullableString(
    required(result, "available_to", location),
    location + ".available_to",
  );
  dataStatus(required(result, "data_status", location), location + ".data_status");
  stringArray(
    required(result, "missing_dates", location),
    location + ".missing_dates",
  );
  stringArray(
    required(result, "unknown_fields", location),
    location + ".unknown_fields",
  );
  integrity(required(result, "integrity", location), location + ".integrity");
  return result;
}

function position(value: unknown, location: string): void {
  const result = record(value, location);
  for (const key of ["product", "contract", "direction", "as_of"]) {
    nullableString(required(result, key, location), location + "." + key);
  }
  for (const key of [
    "contracts",
    "entry_price_twd",
    "current_price_twd",
    "unrealized_pnl_twd",
    "stop_price_twd",
  ]) {
    nullableNumber(required(result, key, location), location + "." + key);
  }
  booleanValue(required(result, "verified", location), location + ".verified");
  stringValue(required(result, "source", location), location + ".source");
}

function historicalTrade(value: unknown, location: string): void {
  const result = record(value, location);
  for (const key of [
    "id",
    "trading_date",
    "cycle_id",
    "completeness",
    "source",
  ]) {
    stringValue(required(result, key, location), location + "." + key);
  }
  for (const key of [
    "strategy_id",
    "strategy_version",
    "product",
    "contract",
    "side",
    "direction",
    "entry_at",
    "exit_at",
    "result",
  ]) {
    nullableString(required(result, key, location), location + "." + key);
  }
  for (const key of [
    "quantity",
    "entry_price_twd",
    "exit_price_twd",
    "realized_pnl_twd",
    "fee_twd",
    "net_pnl_twd",
  ]) {
    nullableNumber(required(result, key, location), location + "." + key);
  }
  booleanValue(required(result, "verified", location), location + ".verified");
  stringArray(
    required(result, "unknown_fields", location),
    location + ".unknown_fields",
  );
  oneOf(required(result, "lifecycle", location), lifecycles, location + ".lifecycle");
  for (const key of ["lane", "position_id", "entry_trading_date", "exit_trading_date", "entry_recorded_at", "entry_authorized_at", "exit_reason"]) {
    nullableString(required(result, key, location), location + "." + key);
  }
  for (const key of ["stop_price_twd", "planned_loss_twd", "holding_trading_days"]) {
    nullableNumber(required(result, key, location), location + "." + key);
  }
  oneOf(required(result, "price_unit", location), new Set(["index_points"]), location + ".price_unit", true);
  oneOf(required(result, "fee_basis", location), new Set(["model_round_trip_cost", "recorded_fee"]), location + ".fee_basis", true);
}

function historicalTrades(value: unknown, location: string): void {
  const result = historyMeta(value, location);
  const trades = required(result, "trades", location);
  if (!Array.isArray(trades)) fail(location + ".trades", "an array");
  trades.forEach((trade, index) =>
    historicalTrade(trade, location + ".trades[" + index + "]"),
  );
  for (const key of ["total_records", "verified_trades", "partial_records", "undated_records"]) {
    nullableNumber(required(result, key, location), location + "." + key);
  }
}

function selectionSummary(value: unknown, location: string): void {
  if (value === null) return;
  const result = record(value, location);
  for (const key of [
    "source",
    "selector_sha256",
    "operational_release_id",
    "proposal_action",
    "rationale",
    "accepted_at",
  ]) {
    stringValue(required(result, key, location), location + "." + key);
  }
  for (const key of [
    "selector_version",
    "candidate_strategy_id",
    "candidate_strategy_version",
    "fallback_reason",
    "cash_only_reason",
  ]) {
    nullableString(required(result, key, location), location + "." + key);
  }
  const candidates = required(result, "candidates", location);
  if (!Array.isArray(candidates)) fail(location + ".candidates", "an array");
  candidates.forEach((candidate, index) => {
    const itemLocation = location + ".candidates[" + index + "]";
    const item = record(candidate, itemLocation);
    for (const key of ["strategy_id", "strategy_version", "stage"]) {
      stringValue(required(item, key, itemLocation), itemLocation + "." + key);
    }
    booleanValue(required(item, "eligible", itemLocation), itemLocation + ".eligible");
    nullableString(required(item, "reason", itemLocation), itemLocation + ".reason");
  });
  const regime = required(result, "regime", location);
  if (regime !== null) {
    const item = record(regime, location + ".regime");
    for (const key of ["id", "as_of", "direction", "volatility", "final_decider"]) {
      stringValue(required(item, key, location + ".regime"), location + ".regime." + key);
    }
    const confidence = required(item, "confidence", location + ".regime");
    if (typeof confidence !== "number") fail(location + ".regime.confidence", "a number");
  }
  const audit = required(result, "audit", location);
  if (audit !== null) {
    const item = record(audit, location + ".audit");
    stringValue(required(item, "status", location + ".audit"), location + ".audit.status");
    stringValue(required(item, "observed_at", location + ".audit"), location + ".audit.observed_at");
    for (const key of ["reason", "spec_version", "source_as_of", "direction", "volatility"]) {
      nullableString(required(item, key, location + ".audit"), location + ".audit." + key);
    }
    for (const key of ["direction_match", "volatility_match"]) {
      nullableBoolean(required(item, key, location + ".audit"), location + ".audit." + key);
    }
  }
}

function dailyResearchReview(value: unknown, location: string): void {
  if (value === null) return;
  const review = record(value, location);
  if (required(review, "daily_research_review_schema_version", location) !== 2) fail(location, "review schema 2");
  for (const key of ["review_id", "trading_date", "day_trading_date", "night_trading_date", "release_id", "program_sha256", "status", "source_fingerprint", "reviewed_at"]) {
    stringValue(required(review, key, location), location + "." + key);
  }
  if ("supersedes_review_id" in review) stringValue(review.supersedes_review_id, location + ".supersedes_review_id");
  if ("strategy_keys" in review) stringArray(review.strategy_keys, location + ".strategy_keys");
  if (typeof required(review, "revision", location) !== "number") fail(location + ".revision", "a number");
  booleanValue(required(review, "notification_due", location), location + ".notification_due");
  stringArray(required(review, "missing_evidence", location), location + ".missing_evidence");
  const subjects = required(review, "subjects", location);
  if (!Array.isArray(subjects) || subjects.length < 2) fail(location + ".subjects", "day and night subjects");
  subjects.forEach((item, index) => {
    const subject = record(item, `${location}.subjects[${index}]`);
    for (const key of ["kind", "session", "exchange_trading_date", "action", "result"]) stringValue(required(subject, key, location + ".subjects"), location + ".subjects." + key);
    for (const key of ["strategy_id", "strategy_version", "position_id"]) if (key in subject) stringValue(subject[key], location + ".subjects." + key);
    nullableNumber(required(subject, "realized_net_pnl_twd", location + ".subjects"), location + ".subjects.realized_net_pnl_twd");
    const checks = required(subject, "checks", location + ".subjects");
    if (!Array.isArray(checks)) fail(location + ".subjects.checks", "an array");
    checks.forEach((entry, checkIndex) => {
      const check = record(entry, `${location}.subjects[${index}].checks[${checkIndex}]`);
      for (const key of ["code", "question", "outcome", "observation"]) stringValue(required(check, key, location + ".subjects.checks"), location + ".subjects.checks." + key);
    });
  });
  const questions = required(review, "questions", location);
  if (!Array.isArray(questions)) fail(location + ".questions", "an array");
  questions.forEach((item, index) => {
    const question = record(item, `${location}.questions[${index}]`);
    for (const key of ["strategy_id", "strategy_version", "lane", "code", "question", "outcome"]) stringValue(required(question, key, location + ".questions"), location + ".questions." + key);
    if (typeof required(question, "occurrences", location + ".questions") !== "number") fail(location + ".questions.occurrences", "a number");
    booleanValue(required(question, "repeated", location + ".questions"), location + ".questions.repeated");
  });
}

function day(value: unknown): void {
  const result = responseMeta(value, "historical_day");
  dailyResearchReview(required(result, "review", "historical_day"), "historical_day.review");
  dailyResearchReview(required(result, "latest_review", "historical_day"), "historical_day.latest_review");
  dataStatus(required(result, "data_status", "historical_day"), "historical_day.data_status");
  stringValue(
    required(result, "data_message", "historical_day"),
    "historical_day.data_message",
  );
  const today = responseMeta(
    required(result, "today", "historical_day"),
    "historical_day.today",
  );
  const execution = record(required(today, "execution", "historical_day.today"), "execution");
  stringValue(required(execution, "message", "execution"), "execution.message");
  for (const key of ["failed_stage", "error_code", "as_of"]) nullableString(required(execution, key, "execution"), "execution." + key);
  const advice = required(today, "advice", "historical_day.today");
  if (advice !== null) {
    const value = record(advice, "advice");
    for (const key of ["status", "position_effect"]) stringValue(required(value, key, "advice"), "advice." + key);
    for (const key of ["action", "rationale", "at"]) nullableString(required(value, key, "advice"), "advice." + key);
  }
  nullableString(
    required(today, "status", "historical_day.today"),
    "historical_day.today.status",
  );
  selectionSummary(
    required(today, "selection", "historical_day.today"),
    "historical_day.today.selection",
  );
  position(
    required(today, "position", "historical_day.today"),
    "historical_day.today.position",
  );
  const positionResponse = responseMeta(
    required(result, "position", "historical_day"),
    "historical_day.position",
  );
  position(
    required(positionResponse, "position", "historical_day.position"),
    "historical_day.position.position",
  );
  const pnl = responseMeta(
    required(result, "pnl", "historical_day"),
    "historical_day.pnl",
  );
  for (const key of [
    "today_realized_pnl_twd",
    "cumulative_realized_pnl_twd",
    "today_fees_twd",
    "cumulative_fees_twd",
    "today_net_pnl_twd",
    "cumulative_pnl_twd",
    "current_unrealized_pnl_twd",
  ]) {
    nullableNumber(
      required(pnl, key, "historical_day.pnl"),
      "historical_day.pnl." + key,
    );
  }
  for (const key of ["evidence_status", "evidence_message", "source"]) {
    stringValue(
      required(pnl, key, "historical_day.pnl"),
      "historical_day.pnl." + key,
    );
  }
  historicalTrades(
    required(result, "trades", "historical_day"),
    "historical_day.trades",
  );
  const timeline = responseMeta(
    required(result, "timeline", "historical_day"),
    "historical_day.timeline",
  );
  stringArray(
    required(timeline, "expected_stages", "historical_day.timeline"),
    "historical_day.timeline.expected_stages",
  );
  stringArray(
    required(timeline, "missing_stages", "historical_day.timeline"),
    "historical_day.timeline.missing_stages",
  );
  const session = record(
    required(result, "session", "historical_day"),
    "historical_day.session",
  );
  nullableString(
    required(session, "state", "historical_day.session"),
    "historical_day.session.state",
  );
  position(
    required(session, "position", "historical_day.session"),
    "historical_day.session.position",
  );
  for (const key of [
    "today_realized_pnl_twd",
    "today_fees_twd",
    "distance_to_stop_points",
  ]) {
    nullableNumber(
      required(session, key, "historical_day.session"),
      "historical_day.session." + key,
    );
  }
  for (const key of ["holding_since", "eod_flat_at", "next_expected_action"]) {
    nullableString(
      required(session, key, "historical_day.session"),
      "historical_day.session." + key,
    );
  }
  const risk = record(
    required(session, "risk", "historical_day.session"),
    "historical_day.session.risk",
  );
  stringValue(
    required(risk, "status", "historical_day.session.risk"),
    "historical_day.session.risk.status",
  );
  for (const key of ["position_contracts", "maximum_contracts", "maximum_planned_loss_twd"]) {
    nullableNumber(
      required(risk, key, "historical_day.session.risk"),
      "historical_day.session.risk." + key,
    );
  }
  for (const key of ["stop_active", "daily_loss_within_limit", "eod_flat_armed", "broker_connected"]) {
    nullableBoolean(
      required(risk, key, "historical_day.session.risk"),
      "historical_day.session.risk." + key,
    );
  }
  for (const key of ["orders", "price_series", "timeline"]) {
    if (!Array.isArray(required(session, key, "historical_day.session")))
      fail("historical_day.session." + key, "an array");
  }
  stringArray(
    required(session, "unknown_fields", "historical_day.session"),
    "historical_day.session.unknown_fields",
  );
}

function performance(value: unknown): void {
  const result = historyMeta(value, "historical_performance");
  const observations = record(required(result, "observations", "historical_performance"), "observations");
  for (const key of ["observed_days", "completed_days", "failed_days", "cash_days", "known_pnl_days"]) {
    const count = required(observations, key, "observations");
    if (typeof count !== "number" || !Number.isInteger(count) || count < 0) fail("observations." + key, "a nonnegative count");
  }
  const metrics = record(
    required(result, "metrics", "historical_performance"),
    "historical_performance.metrics",
  );
  for (const key of [
    "realized_pnl_twd",
    "fees_twd",
    "net_realized_pnl_twd",
    "cumulative_realized_pnl_twd",
    "cumulative_fees_twd",
    "cumulative_net_realized_pnl_twd",
    "current_unrealized_pnl_twd",
    "win_rate",
    "profit_factor",
    "average_win_twd",
    "average_loss_twd",
    "realized_drawdown_twd",
    "max_realized_drawdown_twd",
    "total_trades",
    "verified_trades",
    "partial_records",
    "winning_trades",
    "losing_trades",
    "flat_trades",
    "non_portfolio_trades_excluded",
    "pre_ledger_trades_excluded",
  ]) {
    nullableNumber(
      required(metrics, key, "historical_performance.metrics"),
      "historical_performance.metrics." + key,
    );
  }
  for (const key of ["known_through_trading_date", "first_unknown_trading_date"]) {
    nullableString(required(metrics, key, "historical_performance.metrics"), "historical_performance.metrics." + key);
  }
  const daily = required(result, "daily", "historical_performance");
  if (!Array.isArray(daily)) fail("historical_performance.daily", "an array");
  daily.forEach((item, index) => {
    const location = "historical_performance.daily[" + index + "]";
    const point = record(item, location);
    stringValue(required(point, "trading_date", location), location + ".trading_date");
    dataStatus(required(point, "data_status", location), location + ".data_status");
    oneOf(required(point, "day_evidence", location), dayEvidence, location + ".day_evidence");
    nullableString(required(point, "unknown_reason", location), location + ".unknown_reason");
    for (const key of ["realized_pnl_twd", "fees_twd", "net_realized_pnl_twd", "cumulative_net_realized_pnl_twd", "verified_trades", "partial_records"]) {
      nullableNumber(required(point, key, location), location + "." + key);
    }
  });
}

function strategies(value: unknown): void {
  const result = historyMeta(value, "historical_strategies");
  const library = required(result, "library", "historical_strategies");
  if (!Array.isArray(library)) fail("library", "an array");
  library.forEach((value) => {
    const profile = record(value, "strategy profile");
    for (const key of ["id", "version", "stage", "hypothesis", "product", "session", "signal", "entry", "exit", "evidence_note"]) stringValue(required(profile, key, "profile"), "profile." + key);
    nullableNumber(required(profile, "round_trip_cost_points", "profile"), "profile.round_trip_cost_points");
  });
  const research = record(required(result, "research", "strategies"), "research");
  stringValue(required(research, "status", "research"), "research.status");
  nullableNumber(required(research, "total_records", "research"), "research.total_records");
  const trials = required(research, "trials", "research");
  if (!Array.isArray(trials)) fail("research.trials", "an array");
  trials.forEach((item) => {
    const trial = record(item, "trial");
    for (const key of ["run_id", "created_at", "strategy_id", "strategy_version", "authority_effect"]) stringValue(required(trial, key, "trial"), "trial." + key);
    if (trial.authority_effect !== "none") fail("trial.authority_effect", "none");
    for (const key of ["data_product", "integrity_failure"]) nullableString(required(trial, key, "trial"), "trial." + key);
    for (const key of ["cost_points_per_side", "round_trips", "net_pnl_points"]) nullableNumber(required(trial, key, "trial"), "trial." + key);
    const sample = record(required(trial, "sample", "trial"), "trial.sample");
    for (const key of ["start", "end"]) stringValue(required(sample, key, "sample"), "sample." + key);
  });
  if (!Array.isArray(required(result, "strategies", "historical_strategies")))
    fail("historical_strategies.strategies", "an array");
  nullableNumber(
    required(result, "unknown_strategy_records", "historical_strategies"),
    "historical_strategies.unknown_strategy_records",
  );
  nullableNumber(required(result, "undated_records", "historical_strategies"), "historical_strategies.undated_records");
}

function operations(value: unknown): void {
  const result = historyMeta(value, "historical_operations");
  const events = required(result, "events", "historical_operations");
  if (!Array.isArray(events)) fail("historical_operations.events", "an array");
  events.forEach((event, index) => {
    const item = record(event, "historical_operations.events[" + index + "]");
    for (const key of [
      "id",
      "trading_date",
      "cycle_id",
      "stage",
      "status",
      "human_status",
      "at",
      "source",
    ]) {
      stringValue(
        required(item, key, "historical_operations.events[" + index + "]"),
        "historical_operations.events[" + index + "]." + key,
      );
    }
  });
  nullableNumber(
    required(result, "total_records", "historical_operations"),
    "historical_operations.total_records",
  );
}

export function assertDashboardContractFixture(
  value: unknown,
): asserts value is DashboardContractFixture {
  const fixture = record(value, "fixture");
  schemaVersion(fixture, "fixture");
  day(required(fixture, "historical_day", "fixture"));
  performance(required(fixture, "historical_performance", "fixture"));
  historicalTrades(
    required(fixture, "historical_trades", "fixture"),
    "historical_trades",
  );
  strategies(required(fixture, "historical_strategies", "fixture"));
  operations(required(fixture, "historical_operations", "fixture"));
}

export function assertHistoricalDayResponse(
  value: unknown,
): asserts value is HistoricalDayResponse {
  day(value);
}

export function assertHistoricalPerformanceResponse(
  value: unknown,
): asserts value is HistoricalPerformanceResponse {
  performance(value);
}

export function assertHistoricalTradesResponse(
  value: unknown,
): asserts value is HistoricalTradesResponse {
  historicalTrades(value, "historical_trades");
}

export function assertHistoricalStrategiesResponse(
  value: unknown,
): asserts value is HistoricalStrategiesResponse {
  strategies(value);
}

export function assertHistoricalOperationsResponse(
  value: unknown,
): asserts value is HistoricalOperationsResponse {
  operations(value);
}

export function assertPaperSessionObservation(value: unknown): void {
  const row = record(value, "paper_session");
  for (const key of ["outcome", "schedule_state"]) stringValue(required(row, key, "paper_session"), key);
  for (const key of ["services_completed", "account_reconciled", "full_cycle_completed"]) {
    if (typeof required(row, key, "paper_session") !== "boolean") fail(key, "a boolean");
  }
  if (row.transaction_authority !== false || row.live_effect !== "none") fail("paper_session", "read-only evidence");
  if (!Array.isArray(row.unknowns) || row.unknowns.some(item => typeof item !== "string")) fail("unknowns", "a string array");
  const evidence = record(required(row, "evidence", "paper_session"), "evidence");
  for (const key of ["trading_date", "session", "observed_at", "open_at", "close_at", "selection_action", "cash_category", "decision_reason"]) stringValue(required(evidence, key, "evidence"), key);
  for (const key of ["entry_fill_count", "exit_fill_count"]) {
    const count = required(evidence, key, "evidence");
    if (typeof count !== "number" || !Number.isInteger(count) || count < 0) fail(key, "a nonnegative count");
  }
  if (typeof evidence.session_closed !== "boolean") fail("session_closed", "a boolean");
  if (evidence.risk !== undefined) {
    const risk = record(evidence.risk, "evidence.risk");
    if (risk.status !== "rejected" || risk.allowed !== false) fail("evidence.risk", "a recorded Risk refusal");
    for (const key of ["reason_code", "state", "observed_at"]) stringValue(required(risk, key, "evidence.risk"), key);
    if (!/^[a-z][a-z0-9_]{0,127}$/.test(String(risk.reason_code))) fail("risk.reason_code", "a bounded diagnostic code");
    if (!["normal", "warning", "new_risk_blocked", "forced_pause", "de_risk", "human_restart", "major_anomaly"].includes(String(risk.state))) fail("risk.state", "a known Risk state");
    if (row.full_cycle_completed === true) fail("evidence.risk", "no invented completed trade");
  }
}
