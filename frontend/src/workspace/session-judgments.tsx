import { CodeLabel, StatusBadge } from "../components";
import { formatShortDate, formatTime, sideName, strategyLabel } from "../format";
import type { PaperSessionObservation } from "../types";

// What each Paper session decided, night first when it is the one running: the
// strategy, enter or cash, and the reason. A night session belongs to the next
// trading date, so a Friday night is shown under Monday.

export type SessionPair = { day: PaperSessionObservation | null; night: PaperSessionObservation | null };

function verdict(evidence: PaperSessionObservation["evidence"]): { text: string; tone: "positive" | "warning" | "neutral" } {
  if (evidence.risk) return { text: "風控拒絕進場", tone: "warning" };
  if (evidence.selection_action === "enter") return { text: "進場" + (evidence.selection_side ? `（${sideName(evidence.selection_side)}）` : ""), tone: "positive" };
  if (evidence.selection_action === "cash") return { text: "空手", tone: "neutral" };
  return { text: "尚未判斷", tone: "warning" };
}

// The night strategy's checks in the order it applies them; a check after the
// one that decided is not shown, because it was not the reason.
function nightChecks(signal: NonNullable<PaperSessionObservation["evidence"]["night_signal"]>): string | null {
  if (signal.regime_applicable === undefined) return null;
  const regime = `市場狀態 ${signal.regime_direction ?? "未知"}${signal.regime_applicable ? "（適用）" : "（不適用）"}`;
  if (!signal.regime_applicable) return regime;
  if (signal.shock_triggered === undefined) return regime;
  return `${regime} · 價格衝擊${signal.shock_triggered ? "已觸發" : "未觸發"}`;
}

function SessionJudgment({ name, observed }: { name: "day" | "night"; observed: PaperSessionObservation | null }) {
  const title = name === "day" ? "日盤" : "夜盤";
  if (!observed) return <section className="daily-review-checks" aria-label={title + "判斷"}><strong>{title}</strong><p>讀取失敗，請重新整理。</p></section>;
  const evidence = observed.evidence;
  const result = verdict(evidence);
  const checks = evidence.night_signal ? nightChecks(evidence.night_signal) : null;
  const pending = evidence.selection_action === "not_observed";
  // The Dashboard never has a fresh Host snapshot; that is not why a decision is missing.
  const blockers = observed.unknowns.filter(code => code !== "fresh_host_snapshot");
  return (
    <section className="daily-review-checks" aria-label={title + "判斷"}>
      <div className="daily-review-head">
        <strong>{title} · 交易日 {formatShortDate(evidence.trading_date)}</strong>
        <StatusBadge tone={result.tone}>{result.text}</StatusBadge>
      </div>
      <p className="tab-note">{formatTime(evidence.open_at)} – {formatTime(evidence.close_at)}</p>
      <p>{evidence.strategy_id ? strategyLabel(evidence.strategy_id, evidence.strategy_version ?? null) : "策略：—"}</p>
      {!pending && <p>原因：<CodeLabel code={evidence.decision_reason} /></p>}
      {checks && <p className="tab-note">{checks}</p>}
      {pending && <p className="tab-note">{blockers.length ? <>還不能判讀：{blockers.map((code, index) => <span key={code}>{index > 0 && "、"}<CodeLabel code={code} /></span>)}</> : "還沒有這一盤的決策紀錄。"}</p>}
      {(evidence.entry_fill_count > 0 || evidence.exit_fill_count > 0) && <p className="tab-note">確認進場 {evidence.entry_fill_count} 筆 · 確認退出 {evidence.exit_fill_count} 筆</p>}
    </section>
  );
}

export function SessionJudgments({ sessions, current }: { sessions: SessionPair; current?: string | null }) {
  const order: ("day" | "night")[] = current === "night" ? ["night", "day"] : ["day", "night"];
  return <div className="daily-review-subjects">{order.map(key => <SessionJudgment key={key} name={key} observed={sessions[key]} />)}</div>;
}
