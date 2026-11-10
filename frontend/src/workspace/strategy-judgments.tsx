import { CodeLabel, StatusBadge } from "../components";
import { formatTime, humanize, laneLabel, strategyLabel } from "../format";
import type { StrategyJudgmentView } from "../types";

// What every roster strategy decided on the day (A1 of the 2026-11-09 plan): the
// 08:15 premarket rows name each candidate's signal and whether the Selector took
// it; the entry rows name what each work did at 08:47 or 09:01. A premarket row
// never claims an entry, so "進場" appears only on an entry row whose order was
// submitted or filled. No rows is the absence of a record, not a cash day.

function signalText(signal: string | undefined): string {
  if (!signal) return "—";
  return signal === "long" ? "做多" : signal === "short" ? "做空" : signal === "flat" ? "無訊號" : humanize(signal);
}

function outcome(row: StrategyJudgmentView): { text: string; tone: "positive" | "warning" | "neutral" } {
  if (row.entered) return { text: "進場", tone: "positive" };
  if (row.source === "fallback" || row.reason === "reason_unrecorded" || row.reason === "entry_terminal_unknown" || row.reason === "entry_result_invalid") return { text: "未判斷", tone: "warning" };
  if (row.reason.startsWith("portfolio_") || row.reason.startsWith("risk_")) return { text: "風控拒絕", tone: "warning" };
  if (row.phase === "premarket") return { text: row.reason === "decision_leg" ? "選入" : "空手", tone: "neutral" };
  return { text: "空手", tone: "neutral" };
}

export function StrategyJudgments({ judgments }: { judgments: StrategyJudgmentView[] }) {
  if (judgments.length === 0) return <p className="tab-note">這一天沒有各策略判斷紀錄。2026-11-10 之前的交易日沒有這項紀錄；之後缺列代表那一刻程式沒有留下判斷。</p>;
  return (
    <div className="table-scroll">
      <table className="data-table judgment-table" aria-label="各策略判斷">
        <thead><tr><th>策略</th><th>階段</th><th>訊號</th><th>結果</th><th>原因</th><th>時間</th></tr></thead>
        <tbody>
          {judgments.map((row, index) => {
            const result = outcome(row);
            const effective = row.effective_signal && row.effective_signal !== row.raw_signal ? ` → ${signalText(row.effective_signal)}` : "";
            return <tr key={`${row.strategy_id}:${row.phase}:${row.at}:${index}`}>
              <td data-label="策略">{strategyLabel(row.strategy_id, row.strategy_version)}<span className="tab-note"> · {laneLabel(row.lane)}</span></td>
              <td data-label="階段"><CodeLabel code={row.phase} /></td>
              <td data-label="訊號">{signalText(row.raw_signal)}{effective}</td>
              <td data-label="結果"><StatusBadge tone={result.tone}>{result.text}</StatusBadge></td>
              <td data-label="原因"><CodeLabel code={row.reason} />{row.fallback_reason && <span className="tab-note">（<CodeLabel code={row.fallback_reason} />）</span>}</td>
              <td data-label="時間">{formatTime(row.at)}</td>
            </tr>;
          })}
        </tbody>
      </table>
    </div>
  );
}
