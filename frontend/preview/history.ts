// Seven weeks of synthetic Paper history before the preview date, built per exchange trading
// date the way the Go reader would project it. Synthetic only: no account, database or network.
import type {
  DailyResearchReview, DecisionSummary, HistoricalDayResponse, HistoricalTrade, PositionView, ResearchTrial, SelectionSummary,
  SessionOrderView, SessionPricePoint, StrategyProfile, TimelineEvent, TimelineStage, TodayStatus, TradingSessionState,
} from "../src/types";
import { at, between, calendarDates, firstPaperDate, frontContract, holdingMarks, isTradingDate, iso, previewToday, previousTradingDate, random, sessionWindow, tradingDateAt, type Mark, type Session } from "./market";
import { DASHBOARD_SCHEMA_VERSION } from "../src/contract";
import { expectedStages, previewIntegrity, type DayRecord, type SessionEvidence } from "./world";

const minute = 60_000;
const pointValue = 10; // TWD per TMF point
const stopPoints = 392; // frozen protective stop: 3,920 TWD plus fees stays inside the 4,000 TWD planned loss
const sideFee = (price: number) => 31 + Math.round(price * pointValue * 0.00002); // commission + futures transaction tax

export const strategies = {
  day: { id: "fixture-strategy", version: "1.0.0" },
  night: { id: "fixture-strategy-night", version: "1.0.0" },
  swing: { id: "fixture-strategy-swing", version: "1.0.0" },
} as const;
type Lane = keyof typeof strategies;

// Day lane | night lane for every trading date before the preview date.
//   "-" cash (no strategy met its conditions)   "~" cash because reference data was insufficient
//   "L+186" long closed +186 points (day: flattened before the close; night: signal exit)
//   "S-398!" short stopped out   "L?+74" fills seen, but fees/P&L never reconciled (partial evidence)
//   "R" Risk refused the accepted entry   "X" the run failed before a decision   "U" cash without P&L evidence
const plan: Record<string, [day: string, night: string]> = {
  "2026-07-06": ["~", "~"], "2026-07-07": ["L+186", "-"], "2026-07-08": ["S-398!", "-"], "2026-07-09": ["-", "L+212"],
  "2026-07-13": ["L+264", "-"], "2026-07-14": ["L?+74", "-"], "2026-07-15": ["-", "S+148"], "2026-07-16": ["S-121", "-"], "2026-07-17": ["L+93", "-"],
  "2026-07-20": ["-", "~"], "2026-07-21": ["L+305", "-"], "2026-07-22": ["L-174", "L-88"], "2026-07-23": ["X", "-"], "2026-07-24": ["S+156", "-"],
  "2026-07-27": ["-", "S+131"], "2026-07-28": ["L+227", "-"], "2026-07-29": ["-", "-"], "2026-07-30": ["S-398!", "-"], "2026-07-31": ["L+168", "-"],
  "2026-08-03": ["-", "-"], "2026-08-04": ["L+119", "L+243"], "2026-08-05": ["L-67", "-"], "2026-08-06": ["U", "-"], "2026-08-07": ["S+142", "-"],
  "2026-08-10": ["L+218", "-"], "2026-08-11": ["-", "S-96"], "2026-08-12": ["L+104", "-"], "2026-08-13": ["R", "L-398!"], "2026-08-14": ["L+251", "-"],
  "2026-08-17": ["-", "-"], "2026-08-18": ["S+117", "-"], "2026-08-19": ["-", "-"], "2026-08-20": ["L-143", "S+176"], "2026-08-21": ["-", "-"],
  "2026-08-24": ["-", "-"], "2026-08-25": ["-", "-"],
};
// The multi-day lane holds one long from Friday 2026-08-21 over the weekend. It closes on
// 2026-08-25 13:15 for +412 points, except in the holding scenario, where it is still open.
const swingEntry: Mark = { at: at("2026-08-21", "10:05:01"), price: 44868 };
const swingStops: Record<string, number> = { "2026-08-21": 44476, "2026-08-24": 44700, "2026-08-25": 44868, "2026-08-26": 44868 };
// Missed broker polls: a reconnect on Friday night and a short outage on the preview date.
const pollGaps: Array<[number, number]> = [[at("2026-08-21", "23:10:00"), at("2026-08-21", "23:24:00")], [at("2026-08-26", "09:31:00"), at("2026-08-26", "09:37:00")]];
// The broker reported a mark without unrealized P&L for a few polls.
const unreportedPnl: [number, number] = [at("2026-08-26", "10:12:00"), at("2026-08-26", "10:15:00")];

export type Outcome =
  | { kind: "cash"; insufficient: boolean }
  | { kind: "trade"; side: 1 | -1; points: number; stopped: boolean; reconciled: boolean }
  | { kind: "refused" } | { kind: "failed" } | { kind: "unreconciled" };

function parse(code: string): Outcome {
  if (code === "-" || code === "~") return { kind: "cash", insufficient: code === "~" };
  if (code === "R") return { kind: "refused" };
  if (code === "X") return { kind: "failed" };
  if (code === "U") return { kind: "unreconciled" };
  const match = /^([LS])(\?)?([+-]\d+)(!)?$/.exec(code);
  if (!match) throw new Error("unknown preview lane code " + code);
  return { kind: "trade", side: match[1] === "L" ? 1 : -1, points: Number(match[3]), stopped: !!match[4], reconciled: !match[2] };
}

export interface Held {
  cycle: string; lane: Lane; side: 1 | -1; entry: Mark; exit: Mark | null;
  exitReason: string | null; stop: number; marks: Mark[]; reconciled: boolean;
}

const tradingDays = calendarDates(firstPaperDate, previewToday).filter(isTradingDate);
const priceLevel = (date: string) => { const index = tradingDays.indexOf(date); return 44250 + index * 18 + Math.round(160 * Math.sin(index / 2.7)); };
const sideName = (side: 1 | -1) => (side === 1 ? "Buy" : "Sell");

function laneTrade(date: string, lane: "day" | "night", outcome: Extract<Outcome, { kind: "trade" }>): Held {
  const next = random(`${date}:${lane}`);
  const window = sessionWindow(date, lane);
  const entryAt = lane === "day" ? at(date, "08:46:01") + between(next, 0, 38) * minute : window.open + between(next, 5, 300) * minute + 1000;
  const entryPrice = priceLevel(date) + between(next, -60, 60);
  const planned = outcome.stopped ? between(next, 70, 220) : lane === "day" ? Math.floor((at(date, "13:40:00") - entryAt) / minute) : between(next, 120, 560);
  const exitAt = entryAt + Math.min(planned, Math.floor((window.close - 6 * minute - entryAt) / minute)) * minute;
  const exitPrice = entryPrice + outcome.side * outcome.points;
  const stop = entryPrice - outcome.side * stopPoints;
  const cycle = `fixture-cycle-${date}-${lane}`;
  return { cycle, lane, side: outcome.side, entry: { at: entryAt, price: entryPrice }, exit: { at: exitAt, price: exitPrice },
    exitReason: outcome.stopped ? "protective_stop" : lane === "day" ? "eod_flat" : "signal_exit", stop, reconciled: outcome.reconciled,
    marks: holdingMarks(cycle, [[entryAt, entryPrice], [exitAt, exitPrice]], outcome.side, stop) };
}

function swingPosition(open: boolean, now: number): Held {
  const anchors: Array<[number, number]> = [[swingEntry.at, swingEntry.price], [at("2026-08-21", "13:45:00"), 44931], [at("2026-08-22", "05:00:00"), 44896],
    [at("2026-08-24", "13:45:00"), 45105], [at("2026-08-25", "05:00:00"), 45162]];
  if (open) anchors.push([at("2026-08-25", "13:45:00"), 45188], [at("2026-08-26", "05:00:00"), 45142], [now, 45236]);
  else anchors.push([at("2026-08-25", "13:15:01"), 45280]);
  const marks = holdingMarks("fixture-cycle-2026-08-21-swing", anchors, 1, swingStops["2026-08-21"], pollGaps);
  const exit = open ? null : { at: anchors[anchors.length - 1][0], price: anchors[anchors.length - 1][1] };
  return { cycle: "fixture-cycle-2026-08-21-swing", lane: "swing", side: 1, entry: swingEntry, exit, exitReason: open ? null : "strategy_exit",
    stop: swingStops["2026-08-21"], marks, reconciled: true };
}
const swingStop = (date: string) => swingStops[date] ?? swingStops["2026-08-21"];

const realizedOf = (held: Held) => (held.exit ? held.side * (held.exit.price - held.entry.price) * pointValue : null);
const feesOf = (held: Held) => (held.exit ? sideFee(held.entry.price) + sideFee(held.exit.price) : null);
const onDate = (instant: number, date: string) => tradingDateAt(instant) === date;

const noTrip = { lane: null, position_id: null, entry_trading_date: null, exit_trading_date: null, entry_recorded_at: null, entry_authorized_at: null, exit_reason: null,
  stop_price_twd: null, planned_loss_twd: null, holding_trading_days: null, price_unit: null, fee_basis: null } as const;
const laneOf = (lane: Lane) => (lane === "swing" ? "multi_day" : "day");

// The trading date a lot was entered on: its cycle's day, the night session's next trading date.
const entryDay = (held: Held) => tradingDateAt(held.entry.at) ?? held.cycle.slice("fixture-cycle-".length, "fixture-cycle-".length + 10);

export function tradeRow(held: Held, date: string): HistoricalTrade {
  const strategy = strategies[held.lane];
  const base = { trading_date: date, cycle_id: held.cycle, strategy_id: strategy.id, strategy_version: strategy.version, product: "TMF", side: sideName(held.side),
    direction: held.side === 1 ? "long" : "short", quantity: 1, entry_price_twd: held.entry.price };
  if (!held.reconciled) {
    // An Agent observation outside the 200k model ledger: fills seen, but no verified execution evidence or fee report.
    return { ...base, ...noTrip, id: held.cycle + ":agent", contract: frontContract(date), entry_at: iso(held.entry.at), exit_at: held.exit ? iso(held.exit.at) : null, exit_price_twd: held.exit?.price ?? null,
      realized_pnl_twd: null, fee_twd: null, net_pnl_twd: null, result: null, completeness: "partial", verified: false, source: "observation", lifecycle: "observation",
      unknown_fields: ["fee_twd", "realized_pnl_twd", "result", "verified_execution_evidence"] };
  }
  const realized = realizedOf(held);
  const fees = feesOf(held);
  const net = realized === null || fees === null ? null : realized - fees;
  // A Portfolio round trip (round_trips.go): the lot's own fields from the ledger; the entry
  // fill time is not persisted (entry_recorded_at is the confirmation row's time). A closed
  // trip is dated by its exit, an open lot by its entry.
  const trip = { lane: laneOf(held.lane), position_id: held.cycle + "-lot", entry_trading_date: entryDay(held), exit_trading_date: held.exit ? date : null,
    entry_recorded_at: iso(held.entry.at), entry_authorized_at: iso(held.entry.at - 30_000), exit_reason: held.exitReason, stop_price_twd: held.stop, planned_loss_twd: 4000,
    holding_trading_days: held.lane === "swing" ? 2 : 0, price_unit: "index_points" as const, fee_basis: held.exit ? "model_round_trip_cost" as const : null };
  return { ...base, ...trip, id: "portfolio:" + held.cycle, contract: frontContract(entryDay(held)), entry_at: null, exit_at: held.exit ? iso(held.exit.at) : null, exit_price_twd: held.exit?.price ?? null,
    realized_pnl_twd: realized, fee_twd: fees, net_pnl_twd: net, result: net === null ? null : net > 0 ? "win" : net < 0 ? "loss" : "flat",
    completeness: held.exit ? "complete" : "partial", verified: !!held.exit, source: "portfolio_ledger", lifecycle: held.exit ? "closed" : "open",
    trading_date: held.exit ? date : entryDay(held),
    unknown_fields: held.exit ? ["entry_at"] : ["entry_at", "exit_at", "exit_price_twd", "exit_reason", "exit_trading_date", "fee_twd", "net_pnl_twd", "realized_pnl_twd", "result"] };
}

export function ordersOn(held: Held, date: string): SessionOrderView[] {
  const orders: SessionOrderView[] = [];
  if (onDate(held.entry.at, date)) orders.push({ client_order_id: held.cycle + "-entry", effect: "entry", side: sideName(held.side), quantity: 1, price_type: "LMT",
    limit_price_twd: held.entry.price, status: "filled", submitted_at: iso(held.entry.at - 1000), confirmed_at: iso(held.entry.at), fill_price_twd: held.entry.price, exit_reason: null });
  if (held.exit && onDate(held.exit.at, date)) orders.push({ client_order_id: held.cycle + "-exit", effect: "exit", side: sideName(held.side === 1 ? -1 : 1), quantity: 1,
    price_type: "MKT", limit_price_twd: null, status: "filled", submitted_at: iso(held.exit.at - 1000), confirmed_at: iso(held.exit.at), fill_price_twd: held.exit.price, exit_reason: held.exitReason });
  return orders;
}

export function marksOn(held: Held, date: string): SessionPricePoint[] {
  return held.marks.filter(mark => onDate(mark.at, date)).map(mark => ({ at: iso(mark.at), price_twd: mark.price,
    unrealized_pnl_twd: mark.at >= unreportedPnl[0] && mark.at < unreportedPnl[1] ? null : held.side * (mark.price - held.entry.price) * pointValue }));
}

function event(cycle: string, stage: TimelineStage, instant: number, status = "succeeded", extra: Partial<TimelineEvent> = {}): TimelineEvent {
  return { id: `${cycle}:${stage}`, stage, source: "runtime_evidence", cycle_id: cycle, status, at: iso(instant), ...extra };
}

export function laneEvents(date: string, lane: "day" | "night", outcome: Outcome, held: Held | null, cycle = `fixture-cycle-${date}-${lane}`): TimelineEvent[] {
  const window = sessionWindow(date, lane);
  if (outcome.kind === "failed") return [
    event(cycle, "preparation", window.open - 25 * minute, "failed", { original_stage: "input.capture.market_evidence", error_code: "market_evidence_stale" }),
    event(cycle, "reconcile", window.close + 5 * minute)];
  const decided = held ? held.entry.at - 2 * minute : window.open + minute;
  const events = [event(cycle, "preparation", window.open - 25 * minute), event(cycle, "decision", decided)];
  if (outcome.kind === "refused") events.push(event(cycle, "gap_check", decided + 30_000), event(cycle, "risk", decided + 60_000, "failed", { error_code: "daily_new_risk_blocked" }));
  if (held?.exit) events.push(event(cycle, "gap_check", held.entry.at - 90_000), event(cycle, "risk", held.entry.at - 60_000), event(cycle, "order", held.entry.at - 1000),
    event(cycle, "fill", held.entry.at), event(cycle, "exit", held.exit.at));
  if (lane === "day") events.push(event(cycle, "eod", window.close));
  if (outcome.kind === "unreconciled") return events;
  events.push(held && !held.reconciled ? event(cycle, "reconcile", window.close + 5 * minute, "failed", { error_code: "fee_report_missing" }) : event(cycle, "reconcile", window.close + 5 * minute));
  return events;
}

function swingEvents(held: Held, date: string): TimelineEvent[] {
  const events: TimelineEvent[] = [];
  if (onDate(held.entry.at, date)) events.push(event(held.cycle, "decision", held.entry.at - 2 * minute), event(held.cycle, "risk", held.entry.at - 60_000),
    event(held.cycle, "order", held.entry.at - 1000), event(held.cycle, "fill", held.entry.at));
  if (held.exit && onDate(held.exit.at, date)) events.push(event(held.cycle, "exit", held.exit.at), event(held.cycle, "reconcile", at(date, "13:52:00")));
  return events;
}

export function sessionEvidence(date: string, session: Session, now: string, choice: Pick<SessionEvidence, "selection_action" | "cash_category" | "decision_reason" | "entry_fill_count" | "exit_fill_count" | "risk">): SessionEvidence {
  const window = sessionWindow(date, session);
  return { trading_date: date, session, observed_at: now, open_at: iso(window.open), close_at: iso(window.close), ...choice, session_closed: window.close <= Date.parse(now) };
}

function laneEvidence(date: string, session: "day" | "night", outcome: Outcome, held: Held | null, now: string): SessionEvidence {
  if (outcome.kind === "failed") return sessionEvidence(date, session, now, { selection_action: "not_observed", cash_category: "unknown", decision_reason: "not_observed", entry_fill_count: 0, exit_fill_count: 0 });
  if (outcome.kind === "trade") return sessionEvidence(date, session, now, { selection_action: "enter", cash_category: "not_cash", decision_reason: "accepted_enter", entry_fill_count: 1, exit_fill_count: held?.exit ? 1 : 0 });
  if (outcome.kind === "refused") return sessionEvidence(date, session, now, { selection_action: "enter", cash_category: "not_cash", decision_reason: "accepted_enter", entry_fill_count: 0, exit_fill_count: 0,
    risk: { status: "rejected", allowed: false, reason_code: "daily_new_risk_blocked", state: "new_risk_blocked", observed_at: iso(sessionWindow(date, session).open + 2 * minute) } });
  const insufficient = outcome.kind === "cash" && outcome.insufficient;
  return sessionEvidence(date, session, now, { selection_action: "cash", cash_category: insufficient ? "data_insufficient_cash" : "normal_cash",
    decision_reason: insufficient ? "reference_warmup_cash" : "selector_cash", entry_fill_count: 0, exit_fill_count: 0 });
}

const directions = ["Bull", "Sideway", "Bear"] as const;

export function selectionFor(date: string, outcome: Outcome): SelectionSummary | null {
  if (outcome.kind === "failed") return null;
  const next = random(date + ":regime");
  const enter = outcome.kind === "trade" || outcome.kind === "refused";
  const insufficient = outcome.kind === "cash" && outcome.insufficient;
  const direction = outcome.kind === "trade" ? (outcome.side === 1 ? "Bull" : "Bear") : directions[between(next, 0, 2)];
  const volatility = (["Low", "Normal", "High"] as const)[between(next, 0, 2)];
  return {
    source: insufficient ? "fallback" : "ai", selector_sha256: "a".repeat(64), selector_version: "2.0.0", operational_release_id: "fixture-release",
    proposal_action: enter ? "select" : "cash", candidate_strategy_id: enter ? strategies.day.id : null, candidate_strategy_version: enter ? strategies.day.version : null,
    rationale: enter ? `合成情境：${direction} 與 ${volatility} 符合凍結候選的硬條件。` : insufficient ? "合成情境：參考資料暖機不足，依規則空手。" : "合成情境：目前市場狀態沒有符合硬條件的策略。",
    fallback_reason: insufficient ? "reference_warmup" : null, cash_only_reason: insufficient ? "reference_data_insufficient" : null,
    candidates: [
      { strategy_id: strategies.day.id, strategy_version: strategies.day.version, stage: "experimental_paper", eligible: enter, reason: enter ? null : "regime_not_applicable" },
      { strategy_id: "fixture-alternative", strategy_version: "0.1.0", stage: "provisional_paper", eligible: false, reason: "regime_not_applicable" },
    ],
    regime: insufficient ? null : { id: "tmf-daily-tx-source-two-dimensional", as_of: previousTradingDate(date), direction, volatility, confidence: 0.6 + between(next, 0, 25) / 100, final_decider: "Market Agent" },
    audit: insufficient ? null : { status: "observed", reason: null, spec_version: "2.1.0", source_as_of: previousTradingDate(date), direction, volatility, direction_match: true, volatility_match: true, observed_at: iso(at(date, "08:21:00")) },
    accepted_at: iso(at(date, "08:20:00")),
  };
}

type Subject = DailyResearchReview["subjects"][number];
type Check = Subject["checks"][number];

function subjectFor(kind: Subject["kind"], session: Subject["session"], date: string, outcome: Outcome | null, held: Held | null): Subject {
  const net = held?.exit && held.reconciled ? (realizedOf(held) ?? 0) - (feesOf(held) ?? 0) : null;
  const strategy = held ? strategies[held.lane] : outcome?.kind === "refused" ? strategies.day : null;
  const identity = strategy ? { strategy_id: strategy.id, strategy_version: strategy.version, ...(held ? { position_id: held.cycle + "-lot" } : {}) } : {};
  const check = (code: string, question: string, outcome: Check["outcome"], observation: string): Check[] => [{ code, question, outcome, observation }];
  const result = (action: string, result: Subject["result"], checks: Check[]): Subject =>
    ({ kind, session, exchange_trading_date: date, ...identity, action, result, realized_net_pnl_twd: result === "realized" ? net : null, checks });
  if (held && !held.exit) return result("hold", "not_observed", check("exit_rule_respected", "持倉是否仍符合凍結的持有規則？", "not_observed", "部位仍在持有中，退出尚未觀察"));
  if (held && !held.reconciled) return result("enter", "unknown", check("fee_report_reconciled", "成交費用與券商損益報告是否已核對？", "unknown", "券商費稅報告尚未取得，損益暫不計入"));
  if (held) return result(held.lane === "swing" ? "exit" : "enter", "realized", check("net_pnl_nonnegative", "精確部位成本後結果是否非負？", (net ?? 0) >= 0 ? "supported" : "questioned",
    held.exitReason === "protective_stop" ? "停損依凍結條件觸發，成本已核對" : (net ?? 0) >= 0 ? "確認平倉與成本已核對" : "扣費後虧損，平倉與成本已核對"));
  if (outcome?.kind === "refused") return result("enter", "cash", check("risk_refusal_respected", "Risk 拒絕後是否確實沒有送出委託？", "supported", "已核對沒有委託與成交"));
  if (outcome?.kind === "failed") return result("not_observed", "unknown", check("run_failed_closed", "流程失敗後是否確認沒有部位？", "supported", "已確認空手；當日沒有有效決策"));
  if (outcome?.kind === "unreconciled") return result("cash", "unknown", check("cash_no_fill", "選擇 cash 後，當日是否確實沒有成交？", "unknown", "尚未取得券商損益報告"));
  return result("cash", "cash", check("cash_no_fill", "選擇 cash 後，當日是否確實沒有成交？", "supported",
    outcome?.kind === "cash" && outcome.insufficient ? "參考資料暖機不足，依規則空手且零成交" : "Portfolio ledger 已核對零成交"));
}

function reviewFor(date: string, subjects: Subject[], earlier: DailyResearchReview[]): DailyResearchReview {
  const reviewedOn = calendarDates(date, "2026-12-31").slice(1).find(isTradingDate) ?? date;
  const recent = earlier.slice(-4);
  const questions = subjects.flatMap(subject => subject.checks.filter(check => check.outcome === "questioned").map(check => {
    const occurrences = 1 + recent.filter(review => review.subjects.some(other => other.strategy_id === subject.strategy_id && other.checks.some(item => item.code === check.code && item.outcome === "questioned"))).length;
    return { strategy_id: subject.strategy_id ?? "", strategy_version: subject.strategy_version ?? "", lane: subject.session, code: check.code, question: check.question,
      outcome: "questioned" as const, occurrences, repeated: occurrences >= 2 };
  }));
  const missing = subjects.some(subject => subject.checks.some(check => check.code === "fee_report_reconciled" || (check.code === "cash_no_fill" && check.outcome === "unknown"))) ? ["broker_profit_loss_report"] : [];
  return {
    daily_research_review_schema_version: 2, review_id: "daily-review-fixture-" + date, trading_date: date, day_trading_date: date, night_trading_date: date,
    release_id: "fixture-release", program_sha256: "a".repeat(64), subjects, questions, missing_evidence: missing,
    status: missing.length || subjects.some(subject => subject.result === "unknown") ? "partial" : "complete", notification_due: questions.some(question => question.repeated),
    source_fingerprint: "b".repeat(64), revision: 1, reviewed_at: iso(at(reviewedOn, "07:45:00")),
  };
}

// A flat book's 0 is proven by the ledger, so it names no mark; a held book is priced
// by the account snapshot captured at its latest mark.
const flatPosition = (date: string, price: number | null, asOf: number): PositionView => ({ product: "TMF", contract: frontContract(date), direction: null, contracts: 0,
  entry_price_twd: null, current_price_twd: price, unrealized_pnl_twd: 0, stop_price_twd: null, as_of: iso(asOf), mark_reason: null, mark_captured_at: null, mark_basis: null,
  verified: true, source: "runtime_evidence" });

export function heldPosition(held: Held, date: string, mark: Mark): PositionView {
  return { product: "TMF", contract: frontContract(date), direction: held.side === 1 ? "long" : "short", contracts: 1, entry_price_twd: held.entry.price,
    current_price_twd: mark.price, unrealized_pnl_twd: held.side * (mark.price - held.entry.price) * pointValue, stop_price_twd: held.lane === "swing" ? swingStop(date) : held.stop,
    as_of: iso(mark.at), mark_reason: null, mark_captured_at: iso(mark.at), mark_basis: "account_snapshot", verified: true, source: "runtime_evidence" };
}

export interface History {
  records: DayRecord[];
  swing: Held;
  latestReview: DailyResearchReview;
  // Known realized P&L and fees through the last history date (the preview date adds to it).
  totals: { realized: number; fees: number };
}

// `open` keeps the multi-day position open past the last history date (the holding scenario).
export function buildHistory(open: boolean, now: string): History {
  const swing = swingPosition(open, Date.parse(now));
  const records: DayRecord[] = [];
  const reviews: DailyResearchReview[] = [];
  const totals = { realized: 0, fees: 0 };
  const dates = tradingDays.filter(date => date < previewToday);
  for (const date of dates) {
    if (!plan[date]) throw new Error("preview history has no plan for " + date);
    const [dayOutcome, nightOutcome] = plan[date].map(parse);
    const dayHeld = dayOutcome.kind === "trade" ? laneTrade(date, "day", dayOutcome) : null;
    const nightHeld = nightOutcome.kind === "trade" ? laneTrade(date, "night", nightOutcome) : null;
    const swingActive = swing.entry.at <= sessionWindow(date, "day").close && (!swing.exit || swing.exit.at >= sessionWindow(date, "night").open);
    const swingHeld = swingActive ? swing : null;
    const held = [nightHeld, dayHeld, swingHeld].filter((item): item is Held => item !== null);
    const closed = held.filter(item => item.exit && onDate(item.exit.at, date));
    const swingOpen = !!swingHeld && !(swingHeld.exit && onDate(swingHeld.exit.at, date));

    const rows = [...(nightHeld ? [tradeRow(nightHeld, date)] : []), ...(dayHeld ? [tradeRow(dayHeld, date)] : []),
      ...(swingHeld?.exit && onDate(swingHeld.exit.at, date) ? [tradeRow(swingHeld, date)] : []),
      ...(swingHeld && !swingHeld.exit && onDate(swingHeld.entry.at, date) ? [tradeRow(swingHeld, date)] : [])];
    const orders = held.flatMap(item => ordersOn(item, date)).sort((left, right) => Date.parse(left.submitted_at ?? "") - Date.parse(right.submitted_at ?? ""));
    const series = held.flatMap(item => marksOn(item, date)).sort((left, right) => Date.parse(left.at) - Date.parse(right.at));
    const events = [...laneEvents(date, "night", nightOutcome, nightHeld), ...laneEvents(date, "day", dayOutcome, dayHeld), ...(swingHeld ? swingEvents(swingHeld, date) : [])]
      .sort((left, right) => Date.parse(left.at) - Date.parse(right.at));
    const lastEvent = Date.parse(events[events.length - 1].at);
    const lastMark = swingOpen ? swing.marks.filter(mark => onDate(mark.at, date)).pop() ?? null : null;
    const asOf = Math.max(lastEvent, lastMark?.at ?? 0);

    // P&L: reconciled closes, an unreconciled fill hides the whole day, missing evidence stays null.
    const unmatched = held.some(item => !item.reconciled);
    const unreported = dayOutcome.kind === "unreconciled";
    const realized = unmatched || unreported ? null : closed.reduce((sum, item) => sum + (realizedOf(item) ?? 0), 0);
    const fees = unmatched || unreported ? null : closed.reduce((sum, item) => sum + (feesOf(item) ?? 0), 0);
    if (realized !== null && fees !== null) { totals.realized += realized; totals.fees += fees; }
    const position = swingOpen && lastMark ? heldPosition(swing, date, lastMark) : flatPosition(date, series.length ? series[series.length - 1].price_twd : null, asOf);
    const unrealized = position.unrealized_pnl_twd;
    const cumulativeKnown = !unmatched;
    const filled = orders.length > 0;
    const pnlEvidence = unmatched ? { evidence_status: "partial", evidence_message: "已取得成交損益，但費用或成交配對尚未完整", source: "broker_profit_loss_report" }
      : unreported ? { evidence_status: "unavailable", evidence_message: "尚未取得可核對的損益 Evidence", source: "unknown" }
      : { evidence_status: "observed", evidence_message: filled ? "已由券商模擬成交與費稅報告核對本日損益" : "券商模擬帳本已確認本日沒有成交，已實現損益為 NT$0", source: "broker_profit_loss_report" };

    const status: TodayStatus = dayOutcome.kind === "failed" ? "failed" : swingOpen ? "holding" : unmatched ? "flat"
      : dayOutcome.kind === "unreconciled" || dayOutcome.kind === "refused" ? "cash" : "completed";
    const lossLimitHit = nightHeld?.exitReason === "protective_stop" && dayOutcome.kind === "refused";
    const decision = decisionFor(date, dayOutcome, dayHeld, swingHeld);
    const meta = { schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper" as const, trading_date: date, evidence_as_of: iso(asOf), integrity: previewIntegrity };
    const systemReasons = dayOutcome.kind === "failed" ? ["runtime_failed_closed"] : unmatched || unreported ? ["pnl_observation_unavailable"] : [];
    const system = { status: systemReasons.length ? "warning" as const : "normal" as const, reasons: systemReasons };
    const pnlNull = (value: number | null, key: string) => (value === null ? [key] : []);
    const pnlUnknown = [...pnlNull(realized, "pnl.today_realized_pnl_twd"), ...pnlNull(fees, "pnl.today_fees_twd")];
    const eodAt = swingOpen || dayOutcome.kind === "failed" ? null : iso(sessionWindow(date, "day").close);
    const state: TradingSessionState = status === "failed" ? "failed_closed" : lossLimitHit ? "stop_triggered" : status === "holding" ? "holding"
      : status === "flat" ? "flat" : status === "cash" ? "no_active_position" : "completed";
    const riskBroker = dayOutcome.kind !== "failed";
    const sessionUnknown = [...(eodAt ? [] : ["session.eod_flat_at"]), ...(series.length ? [] : ["session.price_series"]), ...(decision?.strategy_id ? [] : ["session.strategy"])];
    const subjects = [subjectFor("day_choice", "day", date, dayOutcome, dayHeld), subjectFor("night_choice", "night", date, nightOutcome, nightHeld),
      ...(swingHeld ? [subjectFor("multiday_position", "multiday", date, null, swingOpen ? { ...swingHeld, exit: null } : swingHeld)] : [])];
    const review = reviewFor(date, subjects, reviews);
    reviews.push(review);

    const day: HistoricalDayResponse = {
      ...meta, unknown_fields: [...pnlUnknown, ...sessionUnknown], data_status: "complete", data_message: "", review, latest_review: null,
      today: { ...meta, unknown_fields: [], status, status_source: "runtime_evidence", cycle_id: `fixture-cycle-${date}-day`, selection: selectionFor(date, dayOutcome),
        ...(decision ? { decision } : {}), position, system_status: system,
        execution: executionFor(status, asOf), advice: dayHeld ? { status: "recorded", action: "hold", rationale: "合成情境：價格仍在計畫區間內，建議依固定規則續抱。",
          at: iso(dayHeld.entry.at + 30 * minute), position_effect: "none" } : null },
      position: { ...meta, unknown_fields: [], position },
      pnl: { ...meta, unknown_fields: pnlUnknown, today_realized_pnl_twd: realized, today_fees_twd: fees,
        today_net_pnl_twd: realized === null || fees === null || unrealized === null ? null : realized - fees + unrealized,
        cumulative_realized_pnl_twd: cumulativeKnown ? totals.realized : null, cumulative_fees_twd: cumulativeKnown ? totals.fees : null,
        cumulative_pnl_twd: cumulativeKnown && unrealized !== null ? totals.realized - totals.fees + unrealized : null, current_unrealized_pnl_twd: unrealized,
        as_of: iso(asOf), ...pnlEvidence },
      trades: { schema_version: DASHBOARD_SCHEMA_VERSION, mode: "paper", range: "custom", requested_from: date, requested_to: date, available_from: null, available_to: null, data_status: "complete",
        data_message: "", missing_dates: [], unknown_fields: [], integrity: previewIntegrity, trades: rows, total_records: rows.length, verified_trades: null, partial_records: null, undated_records: null },
      timeline: { ...meta, unknown_fields: [], expected_stages: [...expectedStages], missing_stages: expectedStages.filter(stage => !events.some(item => item.stage === stage)), events },
      system_status: { ...meta, unknown_fields: [], ...system },
      session: {
        state, strategy: decision?.strategy_id ? { id: decision.strategy_id, version: decision.strategy_version ?? "", action: decision.action, ...(decision.side ? { side: decision.side } : {}), reason: decision.rationale } : null,
        position, today_realized_pnl_twd: realized, today_fees_twd: fees,
        holding_since: orders.find(order => order.effect === "entry")?.confirmed_at ?? null, eod_flat_at: eodAt,
        next_expected_action: nextAction(state, eodAt), distance_to_stop_points: position.current_price_twd !== null && position.stop_price_twd !== null ? Math.abs(position.current_price_twd - position.stop_price_twd) : null,
        risk: { status: lossLimitHit ? "warning" : eodAt && riskBroker ? "normal" : "unknown", position_contracts: position.contracts, maximum_contracts: 1, maximum_planned_loss_twd: 4000,
          stop_active: swingOpen ? true : null, daily_loss_within_limit: !lossLimitHit, eod_flat_armed: eodAt ? true : null, broker_connected: riskBroker ? true : null, as_of: iso(asOf) },
        orders, price_series: series, timeline: events, unknown_fields: sessionUnknown,
      },
    };
    // The 200k model ledger's view of the day: a run that failed before its decision left no
    // ledger row and a flat book (idle_flat); a day whose P&L report never arrived has
    // ledger rows proving it flat but no end-of-day marker (proven_without_marker).
    const evidence = dayOutcome.kind === "failed" ? "idle_flat" as const : dayOutcome.kind === "unreconciled" ? "proven_without_marker" as const : "closed" as const;
    records.push({
      day, evidence, completed: status === "completed", failed: status === "failed", cash: status === "completed" && !filled,
      cycles: [...held.filter(item => onDate(item.entry.at, date)).map(item => ({ id: item.cycle, strategy_id: strategies[item.lane].id, strategy_version: strategies[item.lane].version, at: iso(item.entry.at) })),
        ...(dayOutcome.kind === "refused" ? [{ id: `fixture-cycle-${date}-day`, strategy_id: strategies.day.id, strategy_version: strategies.day.version, at: iso(sessionWindow(date, "day").open + minute) }] : [])],
      sessions: { day: laneEvidence(date, "day", dayOutcome, dayHeld, now), night: laneEvidence(date, "night", nightOutcome, nightHeld, now) },
    });
  }
  const latestReview = reviews[reviews.length - 1];
  for (const record of records) record.day.latest_review = latestReview;
  return { records, swing, latestReview, totals };
}

function decisionFor(date: string, outcome: Outcome, dayHeld: Held | null, swing: Held | null): DecisionSummary | undefined {
  const source = "runtime_evidence";
  if (swing && outcome.kind === "cash") {
    const entering = onDate(swing.entry.at, date);
    const exiting = !!swing.exit && onDate(swing.exit.at, date);
    return { action: entering ? "enter" : exiting ? "flatten" : "hold", side: "Buy", strategy_id: strategies.swing.id, strategy_version: strategies.swing.version, source,
      rationale: entering ? "合成情境：多日趨勢條件成立，跨日持有一口多單。" : exiting ? "合成情境：多日持有的出場條件成立。" : "合成情境：持有條件仍成立，維持多日部位。",
      at: iso(entering ? swing.entry.at - 2 * minute : exiting ? swing.exit!.at - minute : at(date, "08:46:00")) };
  }
  if (outcome.kind === "failed") return undefined;
  if (dayHeld) return { action: "enter", side: sideName(dayHeld.side), strategy_id: strategies.day.id, strategy_version: strategies.day.version, source,
    rationale: "合成情境：開盤缺口檢查通過，依固定規則進場一口。", at: iso(dayHeld.entry.at - 2 * minute) };
  return { action: "cash", source, at: iso(at(date, "08:46:00")),
    rationale: outcome.kind === "refused" ? "合成情境：Risk 拒絕新增風險，維持空手。" : "合成情境：Selector 選擇空手，固定規則不進場。" };
}

function executionFor(status: TodayStatus, asOf: number): HistoricalDayResponse["today"]["execution"] {
  if (status === "failed") return { message: "市場資料準備失敗，未能繼續決策", failed_stage: "input.capture.market_evidence", error_code: "market_evidence_stale", as_of: iso(asOf) };
  const messages: Partial<Record<TodayStatus, string>> = { completed: "已保存完整日盤結果與安全收尾紀錄", holding: "目前有持倉，交易週期尚未完成",
    cash: "策略決定空手，等待當日收尾", flat: "已確認沒有持倉，但尚無完整的當日執行結果" };
  return { message: messages[status] ?? "尚無完整執行結果", failed_stage: null, error_code: null, as_of: iso(asOf) };
}

function nextAction(state: TradingSessionState, eodAt: string | null): string | null {
  const next: Record<TradingSessionState, string | null> = { holding: eodAt ? "stop_or_eod_flat" : null, filled: eodAt ? "stop_or_eod_flat" : null,
    waiting_for_entry: "await_entry_checks", entry_submitted: "await_order_confirmation", stop_triggered: "await_flat_reconciliation", exit_submitted: "await_flat_reconciliation",
    flat: "await_eod_reconciliation", completed: "session_complete", failed_closed: "risk_reduction_only", no_active_position: "await_next_scheduled_check" };
  return next[state];
}

// The strategy library and research summaries of the deployed (synthetic) Paper program.
export const library: StrategyProfile[] = [
  { id: strategies.day.id, version: strategies.day.version, stage: "experimental_paper", product: "TMF", session: "day",
    hypothesis: "合成情境：前一交易日的市場狀態與開盤缺口，能否預測當日日盤方向。", signal: "TX 日線兩維市場狀態加開盤缺口", entry: "開盤缺口檢查通過後依固定規則進場，最多一口。",
    exit: "觸及凍結停損，或在日盤收盤前平倉。", round_trip_cost_points: 4, evidence_note: "合成資料，只供版面預覽。" },
  { id: strategies.night.id, version: strategies.night.version, stage: "experimental_paper", product: "TMF", session: "night",
    hypothesis: "合成情境：日盤收盤後的動能能否延續到夜盤。", signal: "日盤最後一小時動能", entry: "夜盤開盤後動能確認才進場，最多一口。",
    exit: "訊號反轉或觸及凍結停損；夜盤收盤前一定平倉。", round_trip_cost_points: 4, evidence_note: "合成資料，只供版面預覽。" },
  { id: strategies.swing.id, version: strategies.swing.version, stage: "provisional_paper", product: "TMF", session: "multiday",
    hypothesis: "合成情境：多日趨勢延續時，跨日持有是否優於當日平倉。", signal: "TX 日線趨勢與波動狀態", entry: "趨勢條件成立的日盤進場一口，可跨週末。",
    exit: "出場條件成立、觸及移動停損，或持有滿 20 個交易日。", round_trip_cost_points: 4, evidence_note: "合成資料；週末跳空風險已列入壓力測試假設。" },
];

export const trials: ResearchTrial[] = [
  { run_id: "fixture-research-2026-06-30-day", created_at: "2026-06-30T18:20:00+08:00", strategy_id: strategies.day.id, strategy_version: strategies.day.version,
    data_product: "TX 1 分 K（合成）", sample: { start: "2023-01-03", end: "2026-05-29" }, cost_points_per_side: 2, round_trips: 512, net_pnl_points: 1840, integrity_failure: null, authority_effect: "none" },
  { run_id: "fixture-research-2026-07-02-night", created_at: "2026-07-02T21:05:00+08:00", strategy_id: strategies.night.id, strategy_version: strategies.night.version,
    data_product: "TX 1 分 K（合成）", sample: { start: "2023-01-03", end: "2026-05-29" }, cost_points_per_side: 2, round_trips: 388, net_pnl_points: 920, integrity_failure: null, authority_effect: "none" },
  { run_id: "fixture-research-2026-08-03-swing", created_at: "2026-08-03T20:40:00+08:00", strategy_id: strategies.swing.id, strategy_version: strategies.swing.version,
    data_product: "TX 日線（合成）", sample: { start: "2021-01-04", end: "2026-06-30" }, cost_points_per_side: 2, round_trips: 64, net_pnl_points: 1310, integrity_failure: null, authority_effect: "none" },
  { run_id: "fixture-research-2026-08-12-alternative", created_at: "2026-08-12T19:15:00+08:00", strategy_id: "fixture-alternative", strategy_version: "0.1.0",
    data_product: "TX 1 分 K（合成）", sample: { start: "2024-01-02", end: "2026-06-30" }, cost_points_per_side: 2, round_trips: 140, net_pnl_points: null, integrity_failure: "sample_hash_mismatch", authority_effect: "none" },
];
