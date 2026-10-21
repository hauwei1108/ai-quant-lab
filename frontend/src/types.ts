export type Nullable<T> = T | null;

export type TodayStatus = "cash" | "long" | "short" | "holding" | "completed" | "failed" | "incomplete" | "flat";
export type SystemState = "normal" | "warning";
export type HistoryRange =
  | "today"
  | "7d"
  | "1m"
  | "3m"
  | "ytd"
  | "all"
  | "custom";
// How complete a response, a day or a point is. unknown and unavailable are
// never shown as zero, flat or empty.
export type APIDataStatus = "complete" | "partial" | "unknown" | "unavailable" | "empty";
export type HistoryRecordCompleteness = "complete" | "partial";
// The exchange trading day's class in performance (Owner day rules).
export type DayEvidence = "closed" | "idle_flat" | "proven_without_marker" | "in_progress" | "unknown" | "pre_ledger" | "future";
export type TradeLifecycle = "closed" | "open" | "observation";

// The trust state behind a response: the Runtime hash chain and the Portfolio ledger replay.
// chain is "unavailable" only on /api/status when no verified generation could be read.
export interface IntegrityView {
  chain: "verified" | "untrusted" | "unavailable";
  ledger: "verified" | "untrusted" | "unavailable";
  evidence_tail_sequence: Nullable<number>;
  untrusted_from_sequence: Nullable<number>;
  reason: Nullable<string>;
}

export interface ResponseMeta {
  schema_version: number;
  mode: "paper" | "live";
  trading_date: string;
  unknown_fields: string[];
  evidence_as_of: Nullable<string>;
  integrity: IntegrityView;
}

export interface PositionView {
  product: Nullable<string>;
  contract: Nullable<string>;
  direction: Nullable<string>;
  contracts: Nullable<number>;
  entry_price_twd: Nullable<number>;
  current_price_twd: Nullable<number>;
  unrealized_pnl_twd: Nullable<number>;
  stop_price_twd: Nullable<number>;
  as_of: Nullable<string>;
  verified: boolean;
  source: string;
}

export interface DecisionSummary {
  action: string;
  side?: string;
  strategy_id?: string;
  strategy_version?: string;
  rationale?: string;
  at?: string;
  source: string;
}

export interface SelectionCandidate {
  strategy_id: string;
  strategy_version: string;
  stage: string;
  eligible: boolean;
  reason: Nullable<string>;
}

export interface RegimeSummary {
  id: string;
  as_of: string;
  direction: string;
  volatility: string;
  confidence: number;
  final_decider: string;
}

export interface RegimeAuditSummary {
  status: string;
  reason: Nullable<string>;
  spec_version: Nullable<string>;
  source_as_of: Nullable<string>;
  direction: Nullable<string>;
  volatility: Nullable<string>;
  direction_match: Nullable<boolean>;
  volatility_match: Nullable<boolean>;
  observed_at: string;
}

export interface SelectionSummary {
  source: string;
  selector_sha256: string;
  selector_version: Nullable<string>;
  operational_release_id: string;
  proposal_action: string;
  candidate_strategy_id: Nullable<string>;
  candidate_strategy_version: Nullable<string>;
  rationale: string;
  fallback_reason: Nullable<string>;
  cash_only_reason: Nullable<string>;
  candidates: SelectionCandidate[];
  regime: Nullable<RegimeSummary>;
  audit: Nullable<RegimeAuditSummary>;
  accepted_at: string;
}

export interface DailyResearchReview {
  daily_research_review_schema_version: 2;
  review_id: string;
  trading_date: string;
  day_trading_date: string;
  night_trading_date: string;
  release_id: string;
  program_sha256: string;
  strategy_keys?: string[];
  subjects: {
    kind: "day_choice" | "night_choice" | "multiday_position";
    session: "day" | "night" | "multiday";
    exchange_trading_date: string;
    strategy_id?: string;
    strategy_version?: string;
    position_id?: string;
    action: string;
    result: "cash" | "realized" | "not_observed" | "unknown";
    realized_net_pnl_twd: Nullable<number>;
    checks: { code: string; question: string; outcome: "supported" | "questioned" | "unknown" | "not_observed"; observation: string }[];
  }[];
  questions: { strategy_id: string; strategy_version: string; lane: string; code: string; question: string; outcome: "questioned" | "unknown"; occurrences: number; repeated: boolean }[];
  missing_evidence: string[];
  status: "complete" | "partial";
  notification_due: boolean;
  source_fingerprint: string;
  revision: number;
  supersedes_review_id?: string;
  reviewed_at: string;
}

export interface SystemStatusView {
  status: SystemState;
  reasons: string[];
}

export interface TodayResponse extends ResponseMeta {
  status: Nullable<TodayStatus>;
  status_source: string;
  cycle_id?: string;
  selection: Nullable<SelectionSummary>;
  decision?: DecisionSummary;
  position: PositionView;
  system_status: SystemStatusView;
  execution: { message: string; failed_stage: Nullable<string>; error_code: Nullable<string>; as_of: Nullable<string> };
  advice: Nullable<{ status: string; action: Nullable<string>; rationale: Nullable<string>; at: Nullable<string>; position_effect: string }>;
}

export interface PNLResponse extends ResponseMeta {
  today_realized_pnl_twd: Nullable<number>;
  cumulative_realized_pnl_twd: Nullable<number>;
  today_fees_twd: Nullable<number>;
  cumulative_fees_twd: Nullable<number>;
  today_net_pnl_twd: Nullable<number>;
  cumulative_pnl_twd: Nullable<number>;
  current_unrealized_pnl_twd: Nullable<number>;
  as_of: Nullable<string>;
  evidence_status: string;
  evidence_message: string;
  source: string;
}

export type TimelineStage =
  | "preparation"
  | "runtime"
  | "decision"
  | "gap_check"
  | "risk"
  | "order"
  | "fill"
  | "exit"
  | "eod"
  | "reconcile";

export interface TimelineEvent {
  id: string;
  stage: TimelineStage;
  source: string;
  original_stage?: string;
  cycle_id: string;
  status: string;
  error_code?: string;
  at: string;
}

export interface TimelineResponse extends ResponseMeta {
  expected_stages: TimelineStage[];
  missing_stages: TimelineStage[];
  events: TimelineEvent[];
}

export interface TradeView {
  id: string;
  product: Nullable<string>;
  contract: Nullable<string>;
  effect: string;
  side: Nullable<string>;
  direction: Nullable<string>;
  quantity: Nullable<number>;
  price_twd: Nullable<number>;
  realized_pnl_twd: Nullable<number>;
  fee_twd: Nullable<number>;
  status: string;
  at: string;
  cycle_id: string;
  source: string;
}

export interface TradesResponse extends ResponseMeta {
  trades: TradeView[];
  total_trades: number;
}

export interface HistoryMeta {
  schema_version: number;
  mode: "paper" | "live";
  range: HistoryRange;
  requested_from: string;
  requested_to: string;
  available_from: Nullable<string>;
  available_to: Nullable<string>;
  data_status: APIDataStatus;
  data_message: string;
  missing_dates: string[];
  unknown_fields: string[];
  integrity: IntegrityView;
}

export interface HistoricalTrade {
  id: string;
  trading_date: string;
  cycle_id: string;
  strategy_id: Nullable<string>;
  strategy_version: Nullable<string>;
  product: Nullable<string>;
  contract: Nullable<string>;
  side: Nullable<string>;
  direction: Nullable<string>;
  quantity: Nullable<number>;
  entry_at: Nullable<string>;
  entry_price_twd: Nullable<number>;
  exit_at: Nullable<string>;
  exit_price_twd: Nullable<number>;
  realized_pnl_twd: Nullable<number>;
  fee_twd: Nullable<number>;
  net_pnl_twd: Nullable<number>;
  result: Nullable<string>;
  completeness: HistoryRecordCompleteness;
  verified: boolean;
  source: string;
  unknown_fields: string[];
  // A Portfolio round trip carries its lot's fields; prices are index points (price_unit).
  lifecycle: TradeLifecycle;
  lane: Nullable<string>;
  position_id: Nullable<string>;
  entry_trading_date: Nullable<string>;
  exit_trading_date: Nullable<string>;
  entry_recorded_at: Nullable<string>;
  entry_authorized_at: Nullable<string>;
  exit_reason: Nullable<string>;
  stop_price_twd: Nullable<number>;
  planned_loss_twd: Nullable<number>;
  holding_trading_days: Nullable<number>;
  price_unit: Nullable<"index_points">;
  fee_basis: Nullable<"model_round_trip_cost" | "recorded_fee">;
}

export interface HistoricalTradesResponse extends HistoryMeta {
  trades: HistoricalTrade[];
  total_records: Nullable<number>;
  verified_trades: Nullable<number>;
  partial_records: Nullable<number>;
  undated_records: Nullable<number>;
}

export interface PerformanceMetrics {
  realized_pnl_twd: Nullable<number>;
  fees_twd: Nullable<number>;
  net_realized_pnl_twd: Nullable<number>;
  cumulative_realized_pnl_twd: Nullable<number>;
  cumulative_fees_twd: Nullable<number>;
  cumulative_net_realized_pnl_twd: Nullable<number>;
  current_unrealized_pnl_twd: Nullable<number>;
  total_trades: Nullable<number>;
  verified_trades: Nullable<number>;
  partial_records: Nullable<number>;
  winning_trades: Nullable<number>;
  losing_trades: Nullable<number>;
  flat_trades: Nullable<number>;
  win_rate: Nullable<number>;
  profit_factor: Nullable<number>;
  average_win_twd: Nullable<number>;
  average_loss_twd: Nullable<number>;
  realized_drawdown_twd: Nullable<number>;
  max_realized_drawdown_twd: Nullable<number>;
  known_through_trading_date: Nullable<string>;
  first_unknown_trading_date: Nullable<string>;
  non_portfolio_trades_excluded: Nullable<number>;
  pre_ledger_trades_excluded: Nullable<number>;
}

export interface PerformancePoint {
  trading_date: string;
  data_status: APIDataStatus;
  day_evidence: DayEvidence;
  unknown_reason: Nullable<string>;
  realized_pnl_twd: Nullable<number>;
  fees_twd: Nullable<number>;
  net_realized_pnl_twd: Nullable<number>;
  cumulative_net_realized_pnl_twd: Nullable<number>;
  verified_trades: Nullable<number>;
  partial_records: Nullable<number>;
}

export interface HistoricalPerformanceResponse extends HistoryMeta {
  metrics: PerformanceMetrics;
  daily: PerformancePoint[];
  observations: { observed_days: number; completed_days: number; failed_days: number; cash_days: number; known_pnl_days: number };
}

export interface StrategyPerformance {
  strategy_id: string;
  strategy_version: Nullable<string>;
  usage_count: Nullable<number>;
  verified_trades: Nullable<number>;
  partial_records: Nullable<number>;
  realized_pnl_twd: Nullable<number>;
  fees_twd: Nullable<number>;
  net_realized_pnl_twd: Nullable<number>;
  win_rate: Nullable<number>;
  profit_factor: Nullable<number>;
  max_realized_drawdown_twd: Nullable<number>;
  last_used_at: Nullable<string>;
  trend: StrategyPoint[];
}

export interface StrategyPoint {
  trading_date: string;
  realized_pnl_twd: Nullable<number>;
  verified_trades: Nullable<number>;
}

export interface HistoricalStrategiesResponse extends HistoryMeta {
  strategies: StrategyPerformance[];
  unknown_strategy_records: Nullable<number>;
  undated_records: Nullable<number>;
  library: StrategyProfile[];
  research: { status: string; total_records: Nullable<number>; trials: ResearchTrial[] };
}

export interface ResearchTrial {
  run_id: string; created_at: string; strategy_id: string; strategy_version: string;
  data_product: Nullable<string>; sample: { start: string; end: string };
  cost_points_per_side: Nullable<number>; round_trips: Nullable<number>;
  net_pnl_points: Nullable<number>; integrity_failure: Nullable<string>; authority_effect: string;
}

export interface StrategyProfile {
  id: string; version: string; stage: string; hypothesis: string;
  product: string; session: string; signal: string; entry: string; exit: string;
  round_trip_cost_points: Nullable<number>; evidence_note: string;
}

export interface HistoricalOperation {
  id: string;
  trading_date: string;
  cycle_id: string;
  stage: TimelineStage;
  original_stage?: string;
  status: string;
  human_status: string;
  error_code?: string;
  at: string;
  source: string;
}

export interface HistoricalOperationsResponse extends HistoryMeta {
  events: HistoricalOperation[];
  total_records: Nullable<number>;
}

export interface HistoricalDayResponse extends ResponseMeta {
  data_status: APIDataStatus;
  data_message: string;
  today: TodayResponse;
  position: { position: PositionView } & ResponseMeta;
  pnl: PNLResponse;
  trades: HistoricalTradesResponse;
  timeline: TimelineResponse;
  system_status: { status: SystemState; reasons: string[] } & ResponseMeta;
  session: TradingSessionView;
  review: Nullable<DailyResearchReview>;
  latest_review: Nullable<DailyResearchReview>;
}

export type TradingSessionState =
  | "waiting_for_entry"
  | "entry_submitted"
  | "filled"
  | "holding"
  | "stop_triggered"
  | "exit_submitted"
  | "flat"
  | "completed"
  | "failed_closed"
  | "no_active_position";

export interface SessionStrategyView {
  id: string;
  version: string;
  action: string;
  side?: string;
  reason?: string;
}

export interface SessionRiskView {
  status: string;
  position_contracts: Nullable<number>;
  maximum_contracts: Nullable<number>;
  maximum_planned_loss_twd: Nullable<number>;
  stop_active: Nullable<boolean>;
  daily_loss_within_limit: Nullable<boolean>;
  eod_flat_armed: Nullable<boolean>;
  broker_connected: Nullable<boolean>;
  as_of: Nullable<string>;
}

export interface SessionOrderView {
  client_order_id: string;
  effect: string;
  side: Nullable<string>;
  quantity: Nullable<number>;
  price_type: Nullable<string>;
  limit_price_twd: Nullable<number>;
  status: string;
  submitted_at: Nullable<string>;
  confirmed_at: Nullable<string>;
  fill_price_twd: Nullable<number>;
  exit_reason: Nullable<string>;
}

export interface SessionPricePoint {
  at: string;
  price_twd: number;
  unrealized_pnl_twd: Nullable<number>;
}

export interface TradingSessionView {
  state: Nullable<TradingSessionState>;
  strategy: Nullable<SessionStrategyView>;
  position: PositionView;
  today_realized_pnl_twd: Nullable<number>;
  today_fees_twd: Nullable<number>;
  holding_since: Nullable<string>;
  eod_flat_at: Nullable<string>;
  next_expected_action: Nullable<string>;
  distance_to_stop_points: Nullable<number>;
  risk: SessionRiskView;
  orders: SessionOrderView[];
  price_series: SessionPricePoint[];
  timeline: TimelineEvent[];
  unknown_fields: string[];
}

export interface PaperSessionObservation {
  evidence: {
    trading_date: string;
    session: string;
    observed_at: string;
    open_at: string;
    close_at: string;
    selection_action: string;
    cash_category: string;
    decision_reason: string;
    risk?: {
      status: "rejected";
      allowed: false;
      reason_code: string;
      state: string;
      observed_at: string;
    };
    entry_fill_count: number;
    exit_fill_count: number;
    session_closed: boolean;
  };
  outcome: string;
  schedule_state: string;
  services_completed: boolean;
  account_reconciled: boolean;
  full_cycle_completed: boolean;
  unknowns: string[];
  transaction_authority: false;
  live_effect: "none";
}

// Common metadata of /api/portfolio/*, /api/status and /api/logs.
export interface APIMeta {
  schema_version: number;
  mode: "paper" | "live";
  generated_at: string;
  evidence_as_of: Nullable<string>;
  data_status: APIDataStatus;
  unknown_fields: string[];
  integrity: IntegrityView;
}

// How far the model account's unrealized P&L can be trusted.
export type UnrealizedStatus = "known" | "zero_flat" | "stale" | "last_session_mark" | "unknown";

export interface PortfolioLot {
  lane: "day" | "multi_day";
  position_id: string;
  entry_order_id: string;
  strategy_id: Nullable<string>;
  strategy_version: Nullable<string>;
  product: "TMF";
  contract: Nullable<string>;
  side: "long" | "short";
  contracts: number;
  price_unit: "index_points";
  entry_price_twd: number;
  stop_price_twd: number;
  planned_loss_twd: number;
  model_round_trip_cost_twd: number;
  entry_cycle_id: string;
  entry_trading_date: Nullable<string>;
  entry_recorded_at: Nullable<string>;
  entry_authorized_at: Nullable<string>;
  holding_trading_days: number;
  maximum_holding_days: number;
  unrealized_pnl_twd: Nullable<number>;
  unrealized_status: UnrealizedStatus;
  unrealized_basis: Nullable<"single_lot_account_residual" | "shared_mark_solved">;
  unknown_fields: string[];
}

export interface PortfolioPositionsResponse extends APIMeta {
  status: "holding" | "flat" | "unknown" | "unavailable";
  status_reasons: string[];
  ledger: {
    revision: Nullable<number>;
    event_sequence: Nullable<number>;
    recorded_at: Nullable<string>;
    integrity: "verified" | "untrusted" | "unavailable";
    untrusted_from_sequence: Nullable<number>;
    untrusted_reason: Nullable<string>;
  };
  last_verified_state: Nullable<{ as_of_sequence: number; revision: number; recorded_at: string; lot_count: number; pending_order: boolean }>;
  pending_order: Nullable<{ client_order_id: string; position_effect: "Open" | "Close"; lane: "day" | "multi_day"; authorized_at: string; close_reason: Nullable<string> }>;
  account: {
    basis: "model_200k";
    model_capital_twd: number;
    verified_equity_twd: Nullable<number>;
    captured_at: Nullable<string>;
    snapshot_age_seconds: Nullable<number>;
    realized_pnl_twd: Nullable<number>;
    unrealized_pnl_twd: Nullable<number>;
    unrealized_status: UnrealizedStatus;
    gross_contracts: Nullable<number>;
  };
  // null when the book cannot be read; [] only when the trusted ledger proves it flat.
  positions: Nullable<PortfolioLot[]>;
}

export interface EquityPoint {
  at: string;
  trading_date: Nullable<string>;
  kind: "observation" | "gap";
  basis: Nullable<"verified_snapshot" | "flat_realized">;
  equity_twd: Nullable<number>;
  drawdown_twd: Nullable<number>;
  drawdown_pct: Nullable<number>;
}

export interface EquitySummary {
  start_equity_twd: Nullable<number>;
  start_at: Nullable<string>;
  end_equity_twd: Nullable<number>;
  end_at: Nullable<string>;
  end_status: "current" | "stale" | "last_session_mark" | "unknown";
  change_twd: Nullable<number>;
  return_pct: Nullable<number>;
  peak_equity_twd: Nullable<number>;
  peak_at: Nullable<string>;
  trough_equity_twd: Nullable<number>;
  trough_at: Nullable<string>;
  high_water_twd: Nullable<number>;
  drawdown_reference: "since_ledger_start";
  max_drawdown_twd: Nullable<number>;
  max_drawdown_pct: Nullable<number>;
  max_drawdown_at: Nullable<string>;
  window_max_drawdown_twd: Nullable<number>;
  window_max_drawdown_pct: Nullable<number>;
  max_drawdown_status: "observed_complete" | "lower_bound" | "unknown";
  sampling_interval_seconds: number;
  current_drawdown_twd: Nullable<number>;
  observation_count: number;
  missed_gap_count: number;
  scheduled_unobserved_seconds: Nullable<number>;
}

export interface PortfolioEquityResponse extends APIMeta {
  basis: "model_200k";
  model_capital_twd: number;
  window: { range: string; from: Nullable<string>; to: Nullable<string>; ledger_start_trading_date: Nullable<string>; date_basis: "cycle_trading_day" };
  summary: EquitySummary;
  points: EquityPoint[];
  downsampling: { method: "m4_with_drawdown" | "daily_m4"; status: "within_budget" | "budget_raised" | "daily_fallback"; source_points: number; returned_points: number; max_points: number; applied: boolean };
}

export interface StatusCommand {
  stage: string;
  cycle_id: Nullable<string>;
  trading_date: Nullable<string>;
  date_basis: "cycle" | "civil";
  last_process_result: Nullable<"exit_ok" | "exit_failed" | "started_without_terminal">;
  last_started_at: Nullable<string>;
  last_terminal_at: Nullable<string>;
  started_sequence: Nullable<number>;
  terminal_sequence: Nullable<number>;
  error_code: Nullable<string>;
  exit_code: Nullable<number>;
  last_outcome: Nullable<"closed" | "opened" | "order_intent_authorized" | "risk_rejected" | "no_action" | "unknown">;
}

export interface StatusAlert {
  alert_id: Nullable<string>;
  severity: Nullable<string>;
  code: Nullable<string>;
  created_at: Nullable<string>;
  occurred_at: Nullable<string>;
  release_id: Nullable<string>;
  schedule_id: Nullable<string>;
  delivery_status: "awaiting_authorization" | "pending" | "attempting" | "delivered" | "failed" | "unknown";
  delivery_at: Nullable<string>;
}

export interface StatusResponse extends APIMeta {
  clock: { current_trading_date: Nullable<string>; session: Nullable<"day" | "night" | "closed">; calendar: "available" | "unavailable" };
  identity: {
    paper_release: { release_id: Nullable<string>; source: "runtime_context"; status: "bound" | "unavailable"; reason: Nullable<string>; release_state: Nullable<string>; release_updated_at: Nullable<string>; corroborated: Nullable<boolean> };
    paper_image: { bound_digest: Nullable<string>; recorded_digest: Nullable<string>; recorded_at: Nullable<string>; recorded_source: Nullable<"decision_worker_receipt" | "control_wake"> };
  };
  ledger: { status: "verified" | "untrusted" | "unverified" | "unavailable"; revision: Nullable<number>; event_sequence: Nullable<number>; reason: Nullable<string>; cycle_trading_date: Nullable<string>; recorded_at: Nullable<string>; pending_order: Nullable<boolean>; integrity_reasons: string[] };
  commands: { source: "operation_log"; completeness: "unknown"; status: "available" | "unavailable" | "not_configured"; items: StatusCommand[] };
  alerts: { status: "available" | "unavailable"; recorded_total: Nullable<number>; resolution: "unknown"; latest: StatusAlert[] };
  cache: {
    state: "empty" | "building" | "warm" | "over_budget" | "blocked";
    runtime_tail_sequence: Nullable<number>;
    operation_log_tail_sequence: Nullable<number>;
    retained_bytes: number;
    budget_bytes: number;
    equity_bytes: number;
    equity_budget_bytes: number;
    retained_bytes_per_trading_day: Nullable<number>;
    revalidation_passes: number;
    last_revalidation_at: Nullable<string>;
  };
  data_sources: { runtime_db: "available" | "unavailable"; operation_log: "available" | "unavailable" | "not_configured"; missing_tables: string[] };
}

export interface LogRow {
  sequence: number;
  event_id: Nullable<string>;
  mode: Nullable<string>;
  trading_date: Nullable<string>;
  date_basis: "cycle" | "civil";
  cycle_id: Nullable<string>;
  component: Nullable<string>;
  stage: Nullable<string>;
  status: Nullable<string>;
  error_code: Nullable<string>;
  occurred_at: Nullable<string>;
  duration_ms: Nullable<number>;
  row_status: "valid" | "invalid";
  invalid_fields: string[];
  details: Nullable<Record<string, string | number | boolean>>;
  details_status: "allowlisted" | "none" | "omitted_size" | "invalid_json" | "not_object";
  details_bytes: number;
  details_dropped_keys: number;
  details_redacted: boolean;
}

export interface LogsResponse extends APIMeta {
  source: { status: "available" | "unavailable" | "not_configured"; tail_sequence: Nullable<number> };
  completeness: "unknown";
  rows: LogRow[];
  next_before_sequence: Nullable<number>;
  scan_truncated: boolean;
  mode_mismatch_rows: Nullable<number>;
}
