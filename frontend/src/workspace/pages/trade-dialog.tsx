import { useEffect, useRef } from "react";
import { DetailList, StatusBadge } from "../../components";
import {
  formatMoney,
  formatNumber,
  formatTime,
  humanize,
  statusTone,
} from "../../format";
import type { HistoricalTrade } from "../../types";

export function TradeDialog({
  trade,
  onClose,
}: {
  trade: HistoricalTrade | null;
  onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (trade && !dialog.open) dialog.showModal();
    if (!trade && dialog.open) dialog.close();
  }, [trade]);
  return (
    <dialog
      ref={ref}
      className="trade-dialog"
      onCancel={onClose}
      onClose={onClose}
      aria-labelledby="trade-dialog-title"
    >
      <div className="dialog-heading">
        <div>
          <div className="eyebrow">Trade detail</div>
          <h2 id="trade-dialog-title">交易明細</h2>
        </div>
        <button
          className="icon-button"
          type="button"
          aria-label="關閉交易明細"
          onClick={onClose}
        >
          ×
        </button>
      </div>
      {trade && (
        <>
          <div className="dialog-status">
            <StatusBadge
              tone={trade.verified ? statusTone(trade.result) : "warning"}
            >
              {trade.verified ? humanize(trade.result) : "部分資料"}
            </StatusBadge>
            <span>
              {trade.trading_date} · {trade.cycle_id}
            </span>
          </div>
          <DetailList
            items={[
              [
                "策略",
                trade.strategy_id
                  ? `${trade.strategy_id}${trade.strategy_version ? ` · ${trade.strategy_version}` : ""}`
                  : "—",
              ],
              [
                "商品／合約",
                `${trade.product ?? "—"}${trade.contract ? ` · ${trade.contract}` : ""}`,
              ],
              ["方向", humanize(trade.direction ?? trade.side)],
              [
                "數量",
                trade.quantity === null
                  ? "—"
                  : `${formatNumber(trade.quantity)} 口`,
              ],
              [
                "進場",
                `${formatTime(trade.entry_at)} · ${formatNumber(trade.entry_price_twd)}`,
              ],
              [
                "出場",
                `${formatTime(trade.exit_at)} · ${formatNumber(trade.exit_price_twd)}`,
              ],
              ["已實現損益", formatMoney(trade.realized_pnl_twd)],
              ["費用", formatMoney(trade.fee_twd, false)],
              ["資料來源", humanize(trade.source)],
            ]}
          />
          <p className="dialog-note">
            {trade.verified
              ? "這筆交易由可驗證的 Runtime audit 組成。"
              : "這筆是觀察紀錄，缺少完整成交證據；不納入績效統計。"}
          </p>
        </>
      )}
    </dialog>
  );
}
