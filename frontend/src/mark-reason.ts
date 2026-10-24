import { formatTime } from "./format";

// Why the server withholds a position's unrealized P&L (PositionView.mark_reason,
// the positions account's unrealized_reason) and what the mark that prices a held
// book is (mark_basis): the Portfolio account snapshot or a non-Portfolio
// position's own observation (internal/dashboard mark_status.go).
export type MarkReason = "pending_order" | "no_snapshot" | "snapshot_after_now" | "snapshot_stale" | "session_close_not_covered" | "calendar_unavailable";
export type MarkBasis = "account_snapshot" | "observation";

const basisWord = (basis: MarkBasis | null) => (basis === "account_snapshot" ? "帳戶快照" : basis === "observation" ? "觀測" : "紀錄");
const capturedText = (capturedAt: string | null) => (capturedAt ? formatTime(capturedAt) : "時間未知");

/**
 * The reason line of a withheld value; null when nothing is withheld. A pending order or a missing mark names no time.
 * A position's no_snapshot has no basis (mark_basis is null without a mark time), so it names neither kind of evidence.
 */
export function markReasonText(reason: MarkReason | null, capturedAt: string | null, basis: MarkBasis | null): string | null {
  const mark = () => basisWord(basis) + " " + capturedText(capturedAt);
  switch (reason) {
    case null:
      return null;
    case "pending_order":
      return "有未完成委託，部位可能正在變動";
    case "no_snapshot":
      return basis === "account_snapshot" ? "部位變動後尚無帳戶快照" : basis === "observation" ? "沒有可用的部位觀測時間" : "沒有可用的帳戶快照或部位觀測";
    case "snapshot_after_now":
      return mark() + " 晚於目前時間，不能當成目前損益";
    case "snapshot_stale":
      return mark() + " 已過期，不是目前損益";
    case "session_close_not_covered":
      return mark() + " 未涵蓋該時段收盤";
    case "calendar_unavailable":
      return "交易日曆無法判斷時段";
  }
}

/** The time note of a known value: "帳戶快照 …" or "觀測 …"; null without a mark (a flat book's 0 is proven by the ledger). */
export function markTimeNote(capturedAt: string | null, basis: MarkBasis | null): string | null {
  if (capturedAt === null || basis === null) return null;
  return basisWord(basis) + " " + capturedText(capturedAt);
}
