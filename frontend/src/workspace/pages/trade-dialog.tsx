import { useEffect, useRef } from "react";
import { Facts, PnlTag, TradeResult } from "../../components";
import {
  formatMoney,
  formatNumber,
  formatTime,
  humanize,
  pnlClass,
} from "../../format";
import type { HistoricalTrade } from "../../types";

const missingFieldLabels: Record<string, string> = {
  strategy_id: "策略身分", strategy_version: "策略版本", product: "商品", contract: "合約",
  entry_at: "進場時間", entry_price_twd: "進場成交價", exit_at: "出場時間", exit_price_twd: "出場成交價",
  realized_pnl_twd: "已實現損益", fee_twd: "交易費用", result: "交易結果", verified_execution_evidence: "可核對的完整成交資料",
};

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
      <div className="panel-bar dialog-bar">
        <div className="panel-title"><h2 id="trade-dialog-title">交易明細</h2></div>
        <div className="panel-action">
          <button className="nav-icon-button dialog-close" type="button" aria-label="關閉交易明細" onClick={onClose}>×</button>
        </div>
      </div>
      {trade && (
        <div className="dialog-body">
          <div className="dialog-status">
            <TradeResult trade={trade} />
            <span>{trade.trading_date} · {trade.cycle_id}</span>
          </div>
          <Facts
            rows={[
              { name: "策略", value: trade.strategy_id ? `${trade.strategy_id}${trade.strategy_version ? ` · ${trade.strategy_version}` : ""}` : "—" },
              { name: "商品／合約", value: `${trade.product ?? "—"}${trade.contract ? ` · ${trade.contract}` : ""}` },
              { name: "方向", value: humanize(trade.direction ?? trade.side) },
              { name: "數量", value: trade.quantity === null ? "—" : `${formatNumber(trade.quantity)} 口` },
              { name: "進場", value: `${formatTime(trade.entry_at)} · ${formatNumber(trade.entry_price_twd)}` },
              { name: "出場", value: `${formatTime(trade.exit_at)} · ${formatNumber(trade.exit_price_twd)}` },
              { name: "已實現損益", value: <span className={pnlClass(trade.realized_pnl_twd)}>{formatMoney(trade.realized_pnl_twd)}</span> },
              { name: "費用", value: formatMoney(trade.fee_twd, false) },
              { name: "扣費後淨損益", value: <PnlTag value={trade.net_pnl_twd} /> },
              { name: "資料來源", value: humanize(trade.source) },
            ]}
          />
          <p className="dialog-note">
            {trade.verified
              ? "這筆交易由可驗證的 Runtime audit 組成。"
              : "這筆是觀察紀錄，缺少完整成交證據；不納入績效統計。"}
          </p>
          {!trade.verified && <p className="dialog-note">尚缺：{[...new Set(trade.unknown_fields.map(field => missingFieldLabels[field]).filter(Boolean))].join("、") || "完整交易資料"}</p>}
        </div>
      )}
    </dialog>
  );
}
