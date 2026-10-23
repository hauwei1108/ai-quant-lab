// The attribute lets Node (the pure tests import the scenarios) load the JSON as Vite does.
import fixture from "../contract/dashboard-read-model-v2.json" with { type: "json" };
import type { DailyResearchReview, HistoricalDayResponse, HistoricalTrade, TimelineEvent } from "../src/types";
import { buildHistory, heldPosition, laneEvents, library, marksOn, ordersOn, selectionFor, sessionEvidence, strategies, tradeRow, trials, type Held, type History, type Outcome } from "./history";
import { degradedPortfolio, stoppedStatus, unknownDay } from "./degraded";
import { at, holdingMarks, iso, previewToday } from "./market";
import { createWorld, expectedStages, type DayRecord, type World, type WorldOptions } from "./world";

export const scenarios = ["incomplete", "cash", "completed", "loss", "holding", "error", "unknown-day", "degraded", "stopped", "stopped-cache"] as const;
export type Scenario = typeof scenarios[number];
// The stopped service: every data route answers 503 dashboard_unavailable; /api/status answers.
export const stoppedScenarios: ReadonlySet<Scenario> = new Set(["stopped", "stopped-cache"]);

// Every scenario shares seven weeks of history; the scenario decides the preview date itself
// and the preview clock (the incomplete one still at the 09:04 check, the closed ones after 14:00).
const clocks: Record<Scenario, string> = { incomplete: "09:04:00", error: "09:04:00", holding: "12:36:01", cash: "14:00:00", completed: "14:00:00", loss: "14:00:00",
  "unknown-day": "14:00:00", degraded: "10:30:00", stopped: "14:00:00", "stopped-cache": "14:00:00" };
// The preview date each scenario starts from (the error one reads like the incomplete one).
type Today = "incomplete" | "cash" | "completed" | "loss" | "holding";
const todays: Record<Scenario, Today> = { incomplete: "incomplete", error: "incomplete", cash: "cash", completed: "completed", loss: "loss", holding: "holding",
  "unknown-day": "completed", degraded: "holding", stopped: "completed", "stopped-cache": "completed" };
const worlds = new Map<Scenario, World>();

export function scenarioWorld(scenario: Scenario): World {
  let world = worlds.get(scenario);
  if (!world) {
    const now = iso(at(previewToday, clocks[scenario]));
    const kind = todays[scenario];
    const history = buildHistory(kind === "holding", now);
    const today = kind === "holding" ? holdingToday(history, now) : fixtureToday(kind, history, now);
    today.day.latest_review = today.day.review ?? history.latestReview;
    const options: Partial<WorldOptions> = scenario === "unknown-day" ? unknownDay(history)
      : scenario === "degraded" ? { portfolio: degradedPortfolio }
      : scenario === "stopped" ? { portfolio: { status: stoppedStatus(null) } }
      : scenario === "stopped-cache" ? { portfolio: { status: stoppedStatus(scenarioWorld("holding").status().commands.items) } }
      : {};
    world = createWorld([...history.records, today], { today: previewToday, now, latestReview: history.latestReview, library, trials, ...options });
    worlds.set(scenario, world);
  }
  return world;
}

const nightCash: Outcome = { kind: "cash", insufficient: true };
const sorted = (events: TimelineEvent[]) => [...events].sort((left, right) => Date.parse(left.at) - Date.parse(right.at));
const missingStages = (events: TimelineEvent[]) => expectedStages.filter(stage => !events.some(event => event.stage === stage));

function nightEvidence(now: string) {
  return sessionEvidence(previewToday, "night", now, { selection_action: "cash", cash_category: "data_insufficient_cash", decision_reason: "reference_warmup_cash", entry_fill_count: 0, exit_fill_count: 0 });
}

// The preview date's day from the contract fixture, reduced to its decision so far; each
// scenario then sets its trades, P&L and timeline.
function fixtureDay(): HistoricalDayResponse {
  const day = structuredClone(fixture.historical_day) as HistoricalDayResponse;
  day.today.cycle_id = "fixture-cycle";
  day.unknown_fields = [];
  day.pnl.unknown_fields = ["pnl.today_realized_pnl_twd"];
  day.timeline.events = day.timeline.events.filter(event => event.id === "decision-1");
  day.session.timeline = structuredClone(day.timeline.events);
  day.trades.trades = [];
  return day;
}

// The day lane's lot entered at 08:47, still open: a Portfolio open lot.
function openLot(): HistoricalTrade {
  const entry = { at: at(previewToday, "08:47:01"), price: 45000 };
  return tradeRow({ cycle: "fixture-cycle", lane: "day", side: 1, entry, exit: null, exitReason: null, stop: 44608, reconciled: true, marks: [] }, previewToday);
}

// The preview date from the contract fixture: incomplete keeps its unknown P&L; cash,
// completed and loss close the day.
function fixtureToday(scenario: Exclude<Today, "holding">, history: History, now: string): DayRecord {
  const day = fixtureDay();
  const cycles = [{ id: "fixture-cycle", strategy_id: strategies.day.id, strategy_version: strategies.day.version, at: "2026-08-26T09:00:00+08:00" }];
  if (scenario === "incomplete") {
    day.today.status = "incomplete";
    day.today.execution.message = "合成情境：交易尚未完成，損益仍未知";
    day.trades.trades = [openLot()];
    return { day, evidence: "in_progress", completed: false, failed: false, cash: false, cycles, sessions: { night: nightEvidence(now),
      day: sessionEvidence(previewToday, "day", now, { selection_action: "enter", cash_category: "not_cash", decision_reason: "accepted_enter", entry_fill_count: 1, exit_fill_count: 0 }) } };
  }
  const cash = scenario === "cash";
  const loss = scenario === "loss";
  const gross = cash ? 0 : loss ? -1500 : 2400;
  const fees = cash ? 0 : 80;
  const net = gross - fees;
  const held: Held | null = cash ? null : (() => {
    const entry = { at: at(previewToday, "08:47:01"), price: 45000 };
    const exit = { at: at(previewToday, "13:43:01"), price: 45000 + gross / 10 };
    return { cycle: "fixture-cycle", lane: "day", side: 1, entry, exit, exitReason: "eod_flat", stop: 44608, reconciled: true,
      marks: holdingMarks("fixture-cycle", [[entry.at, entry.price], [exit.at, exit.price]], 1, 44608) };
  })();
  const reviewChecks = cash
    ? [{ code: "cash_no_fill", question: "選擇 cash 後，當日是否確實沒有成交？", outcome: "supported" as const, observation: "Portfolio ledger 已核對零成交" }]
    : [{ code: "net_pnl_nonnegative", question: "精確部位成本後結果是否非負？", outcome: "supported" as const, observation: "確認平倉與成本已核對" }];
  const review: DailyResearchReview = {
    daily_research_review_schema_version: 2, review_id: "daily-review-fixture", trading_date: day.trading_date,
    day_trading_date: "2026-08-26", night_trading_date: day.trading_date,
    release_id: "fixture-release", program_sha256: "a".repeat(64),
    subjects: [
      { kind: "day_choice", session: "day", exchange_trading_date: "2026-08-26", ...(cash ? {} : { strategy_id: strategies.day.id, strategy_version: strategies.day.version, position_id: "fixture-day-lot" }), action: cash ? "cash" : "enter", result: cash ? "cash" : "realized", realized_net_pnl_twd: cash ? null : net, checks: reviewChecks },
      { kind: "night_choice", session: "night", exchange_trading_date: day.trading_date, strategy_id: strategies.night.id, strategy_version: strategies.night.version, action: "flat", result: "cash", realized_net_pnl_twd: null, checks: [{ code: "night_signal_respected", question: "夜盤訊號與實際成交是否一致？", outcome: "supported", observation: "夜盤空手且無成交" }] },
    ],
    questions: [], missing_evidence: [],
    status: "complete", notification_due: false, source_fingerprint: "a".repeat(64), revision: 1,
    reviewed_at: "2026-08-27T07:45:00+08:00",
  };
  day.review = review;
  const flat = { ...day.position.position, contract: "TMF202609", contracts: 0, direction: null, entry_price_twd: null, unrealized_pnl_twd: 0, stop_price_twd: null,
    mark_reason: null, mark_captured_at: null, mark_basis: null, verified: true };
  day.unknown_fields = [];
  day.today.status = cash ? "cash" : "completed";
  day.today.execution.message = cash ? "合成情境：策略空手，日盤流程已完成" : loss ? "合成情境：交易以虧損平倉，對帳已完成" : "合成情境：交易、平倉與對帳已完成";
  if (day.today.selection && cash) Object.assign(day.today.selection, { proposal_action: "cash", candidate_strategy_id: null, candidate_strategy_version: null,
    regime: null, rationale: "合成情境：目前市場狀態沒有符合硬條件的策略。" });
  if (day.today.decision) Object.assign(day.today.decision, cash ? { action: "cash", side: "" } : { action: "enter", side: "Buy", at: iso(held!.entry.at - 2 * 60_000) });
  day.today.position = flat;
  day.position.position = flat;
  day.today.system_status = { status: "normal", reasons: [] };
  Object.assign(day.system_status, { status: "normal", reasons: [] });
  Object.assign(day.pnl, { today_realized_pnl_twd: gross, today_fees_twd: fees, today_net_pnl_twd: net,
    cumulative_realized_pnl_twd: history.totals.realized + gross, cumulative_fees_twd: history.totals.fees + fees,
    cumulative_pnl_twd: history.totals.realized + gross - history.totals.fees - fees, current_unrealized_pnl_twd: 0,
    evidence_status: "observed", evidence_message: cash ? "券商模擬帳本已確認本日沒有成交，已實現損益為 NT$0" : "已由券商模擬成交與費稅報告核對本日損益",
    source: "broker_profit_loss_report", unknown_fields: [] });
  const events = sorted([...laneEvents(previewToday, "night", nightCash, null),
    ...laneEvents(previewToday, "day", held ? { kind: "trade", side: 1, points: gross / 10, stopped: false, reconciled: true } : { kind: "cash", insufficient: false }, held, "fixture-cycle")]);
  Object.assign(day.timeline, { events, missing_stages: missingStages(events) });
  Object.assign(day.session, { state: "completed", position: flat, today_realized_pnl_twd: gross, today_fees_twd: fees,
    next_expected_action: "session_complete", holding_since: held ? iso(held.entry.at) : null, distance_to_stop_points: null,
    orders: held ? ordersOn(held, previewToday) : [], price_series: held ? marksOn(held, previewToday) : [], timeline: events, unknown_fields: [] });
  Object.assign(day.session.risk, { position_contracts: 0, stop_active: false, as_of: now });
  const trades = held ? [{ ...tradeRow(held, previewToday), realized_pnl_twd: gross, fee_twd: fees, net_pnl_twd: net, result: loss ? "loss" : "win" }] : [];
  day.trades.trades = trades;
  return { day, evidence: "closed", completed: true, failed: false, cash, cycles: held ? cycles : [], sessions: { night: nightEvidence(now),
    day: sessionEvidence(previewToday, "day", now, cash
      ? { selection_action: "cash", cash_category: "normal_cash", decision_reason: "selector_cash", entry_fill_count: 0, exit_fill_count: 0 }
      : { selection_action: "enter", cash_category: "not_cash", decision_reason: "accepted_enter", entry_fill_count: 1, exit_fill_count: 1 }) } };
}

// The multi-day long from 2026-08-21 is still open: last night's session and this morning's
// 60-second marks, a trailing stop, no entry order today, and today's P&L not yet reported.
function holdingToday(history: History, now: string): DayRecord {
  const day = fixtureDay();
  const swing = history.swing;
  const position = heldPosition(swing, previewToday, swing.marks[swing.marks.length - 1]);
  const unrealized = position.unrealized_pnl_twd ?? 0;
  const events = sorted([...laneEvents(previewToday, "night", nightCash, null), ...laneEvents(previewToday, "day", { kind: "cash", insufficient: false }, null)])
    .filter(event => Date.parse(event.at) <= Date.parse(now));
  const decision = { action: "hold", side: "Buy", strategy_id: strategies.swing.id, strategy_version: strategies.swing.version,
    rationale: "合成情境：持有條件仍成立，維持多日部位。", at: iso(at(previewToday, "08:46:00")), source: "runtime_evidence" };
  const pnlUnknown = ["pnl.today_realized_pnl_twd", "pnl.today_fees_twd"];
  const sessionUnknown = ["session.today_realized_pnl_twd", "session.today_fees_twd", "session.eod_flat_at"];
  Object.assign(day, { unknown_fields: [...pnlUnknown, ...sessionUnknown], evidence_as_of: now, review: null });
  Object.assign(day.today, { status: "holding", evidence_as_of: now, selection: selectionFor(previewToday, { kind: "cash", insufficient: false }), decision, position,
    execution: { message: "合成情境：多日持倉中，等待停損或持有規則的出場條件", failed_stage: null, error_code: null, as_of: now }, unknown_fields: [] });
  Object.assign(day.position, { position, evidence_as_of: now, unknown_fields: [] });
  Object.assign(day.pnl, { unknown_fields: pnlUnknown, today_realized_pnl_twd: null, today_fees_twd: null, today_net_pnl_twd: null,
    cumulative_realized_pnl_twd: history.totals.realized, cumulative_fees_twd: history.totals.fees,
    cumulative_pnl_twd: history.totals.realized - history.totals.fees + unrealized, current_unrealized_pnl_twd: unrealized, as_of: now, evidence_as_of: now });
  day.trades.trades = [];
  Object.assign(day.timeline, { events, missing_stages: missingStages(events), evidence_as_of: now });
  Object.assign(day.system_status, { evidence_as_of: now });
  day.session = {
    state: "holding", strategy: { id: decision.strategy_id, version: decision.strategy_version, action: decision.action, side: decision.side, reason: decision.rationale },
    position, today_realized_pnl_twd: null, today_fees_twd: null, holding_since: null, eod_flat_at: null, next_expected_action: null,
    distance_to_stop_points: Math.abs((position.current_price_twd ?? 0) - (position.stop_price_twd ?? 0)),
    risk: { status: "unknown", position_contracts: 1, maximum_contracts: 1, maximum_planned_loss_twd: 4000, stop_active: true, daily_loss_within_limit: true,
      eod_flat_armed: null, broker_connected: true, as_of: now },
    orders: [], price_series: marksOn(swing, previewToday), timeline: events, unknown_fields: sessionUnknown,
  };
  return { day, evidence: "in_progress", completed: false, failed: false, cash: false, cycles: [], sessions: { night: nightEvidence(now),
    day: sessionEvidence(previewToday, "day", now, { selection_action: "cash", cash_category: "normal_cash", decision_reason: "selector_cash", entry_fill_count: 0, exit_fill_count: 0 }) } };
}
