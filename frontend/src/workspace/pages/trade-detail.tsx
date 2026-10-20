import { useEffect, useId, useRef, type ReactNode } from "react";
import { Facts, PnlTag, TradeResult } from "../../components";
import { formatMoney, formatNumber, formatSignedNumber, formatTime, humanize, pnlClass } from "../../format";
import type { HistoricalTrade } from "../../types";

const missingFieldLabels: Record<string, string> = {
  strategy_id: "策略身分", strategy_version: "策略版本", product: "商品", contract: "合約", side: "買賣別", direction: "方向", quantity: "數量",
  entry_at: "進場時間", entry_price_twd: "進場成交價", exit_at: "出場時間", exit_price_twd: "出場成交價",
  realized_pnl_twd: "已實現損益", fee_twd: "交易費用", net_pnl_twd: "扣費後淨損益", result: "交易結果", verified_execution_evidence: "可核對的完整成交資料",
};

// The fields this trade's record does not have (always shown, "無" when complete); an
// unfamiliar field name is shown as-is rather than given a meaning.
export function MissingFields({ trade }: { trade: HistoricalTrade }) {
  const fields = [...new Set(trade.unknown_fields)];
  return (
    <p className="missing-fields" data-testid="missing-fields">
      <span className="missing-label">缺漏欄位：</span>
      {fields.length ? fields.map((field, index) => <span key={field}>{index > 0 && "、"}{missingFieldLabels[field] ?? <code className="technical-code">{field}</code>}</span>) : <strong>無</strong>}
    </p>
  );
}

// Gross index points (before fees) of a closed trade; unknown when a price or the direction is.
function grossPoints(trade: HistoricalTrade): number | null {
  const side = (trade.direction ?? trade.side ?? "").toLowerCase();
  const sign = side === "long" || side === "buy" ? 1 : side === "short" || side === "sell" ? -1 : 0;
  if (!sign || trade.entry_price_twd === null || trade.exit_price_twd === null) return null;
  return (trade.exit_price_twd - trade.entry_price_twd) * sign;
}

// A fill as "time · price"; a fill with neither is one —.
const fill = (at: string | null, price: number | null) => (at === null && price === null ? "—" : `${formatTime(at)} · ${formatNumber(price)}`);

// The "一般" part of a closed trade: TWD is net of fees, points are gross, so the two
// are separate rows rather than one number in two units.
export function TradeFacts({ trade }: { trade: HistoricalTrade }) {
  const points = grossPoints(trade);
  return (
    <>
      <div className="detail-status">
        <TradeResult trade={trade} />
        <span>{trade.trading_date} · {trade.cycle_id}</span>
      </div>
      <Facts
        className="detail-facts"
        rows={[
          { name: "策略", value: trade.strategy_id ? `${trade.strategy_id}${trade.strategy_version ? ` · ${trade.strategy_version}` : ""}` : "—" },
          { name: "商品／合約", value: `${trade.product ?? "—"}${trade.contract ? ` · ${trade.contract}` : ""}` },
          { name: "方向", value: humanize(trade.direction ?? trade.side) },
          { name: "數量", value: trade.quantity === null ? "—" : `${formatNumber(trade.quantity)} 口` },
          { name: "進場", value: fill(trade.entry_at, trade.entry_price_twd) },
          { name: "出場", value: fill(trade.exit_at, trade.exit_price_twd) },
          { name: "點數（扣費前）", value: <span className={pnlClass(points)}>{points === null ? "—" : formatSignedNumber(points) + " 點"}</span> },
          { name: "已實現損益", value: <span className={pnlClass(trade.realized_pnl_twd)}>{formatMoney(trade.realized_pnl_twd)}</span> },
          { name: "費用", value: formatMoney(trade.fee_twd, false) },
          { name: "扣費後淨損益", value: <PnlTag value={trade.net_pnl_twd} /> },
          { name: "資料來源", value: humanize(trade.source) },
        ]}
      />
      <p className="detail-note">
        {trade.verified
          ? "這筆交易由可驗證的 Runtime audit 組成。"
          : "這筆是觀察紀錄，缺少完整成交證據；不納入績效統計。"}
      </p>
    </>
  );
}

// A modal detail (the trade table's drill-down; on phones, the home page's trade
// detail). Escape, the close button and the backdrop's cancel all close it.
export function DetailDialog({ open, title, onClose, children }: {
  open: boolean;
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);
  return (
    <dialog ref={ref} className="detail-dialog" onCancel={onClose} onClose={onClose} aria-labelledby={titleId}>
      <div className="panel-bar dialog-bar">
        <div className="panel-title"><h2 id={titleId}>{title}</h2></div>
        <div className="panel-action">
          <button className="nav-icon-button dialog-close" type="button" aria-label={"關閉" + title} onClick={onClose}>×</button>
        </div>
      </div>
      {open && <div className="dialog-body">{children}</div>}
    </dialog>
  );
}
