---
decision_id: broker-orders-reconcile-kill-switch-20260724
created_at: 2026-07-24T16:03:57+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: broker_safety_control
---

# 完成正式委託唯讀查詢、對帳與 Kill Switch 安全閉環

## 待決策事項

在正式交易命令仍關閉的前提下，是否接受 `broker orders`、`broker reconcile` 與只能啟用的本地 `broker kill-switch` 作為下一層 Broker 安全能力。

## 建議

接受本階段結果，並維持 Kill Switch 啟用。正式 `buy`、`sell`、`cancel` 不予開放。

## 證據

- Broker CLI 離線測試 23/23，全平台測試 65/65。
- 正式環境 `broker orders`：委託 0、活動委託 0、成交數量 0。
- 正式環境 Reconciliation：5/5 檢查一致。
- 權益 0、可用保證金 0、總口數 0、部位筆數 0。
- Reconciliation Artifact：
  `workspace/broker/reconciliations/2026-07-24T1602-production-read-only.json`
- Kill Switch Artifact：
  `workspace/broker/kill-switch.json`
- Kill Switch 最終狀態：`active: true`、`persisted: true`。
- 全程未送出、修改或取消委託，未啟用 CA。

## 風險與替代方案

- `list_trades()` 只代表 SDK 目前可見的委託／成交狀態；完整歷史交易仍需獨立資料來源。
- 權益與可用保證金均為 0，現階段不具備非零期貨開倉條件。
- `broker cancel` 尚未實作，Execution Agent 的必要能力仍不完整。
- Kill Switch 沒有停用命令；若未來要開放實盤，必須另行建立人類批准、Risk Decision 綁定、冪等委託、取消與復原程序。

## 批准後影響

- Agent 可在 `production_read_only` Context 下查詢正式委託並執行不可覆寫對帳。
- 正式交易仍維持關閉。
- 任何未來交易命令都必須先檢查 Kill Switch。

## 人類決定

使用者指示「繼續」，同意依建議完成本階段。Kill Switch 維持啟用，未批准實盤。
