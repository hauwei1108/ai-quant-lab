---
decision_id: tmf-prior-day-carry-intraday-protocol-2026-07-25
created_at: 2026-07-25T08:39:00+08:00
owner: Validation Agent
status: recorded
decision_type: prospective_protocol_freeze
---

# TMF 前一日 Carry 日內策略前瞻協議

## 決定

凍結 `tmf-prior-day-carry-intraday 0.1.0` 的參數、Regime、成本、Runtime與評估門檻。2026-07-24以前結果只作探索；從2026-07-25開始累積至少252個新完整交易日及20筆往返。

## 理由

歷史探索顯示日內Carry可能保留方向優勢，且日盤收盤後部位固定為零，可直接處理既有隔夜跳空缺口。然而同一批歷史資料已被使用，不能再宣稱為獨立OOS或正式驗證。

## 權限

本決定不批准Validation、Paper、Risk Proposal、Broker Execution或Live。所有自動升級均禁止。

