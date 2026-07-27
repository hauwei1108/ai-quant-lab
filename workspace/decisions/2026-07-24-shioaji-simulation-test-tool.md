---
decision_id: shioaji-simulation-only-test-tool-2026-07-24
task_id: shioaji-futures-simulation-api-test-2026-07-24
decided_at: 2026-07-24T15:25:00+08:00
status: implemented
owner: AI Hedge Fund Manager
---

# 決策

批准 Broker Tool 增加用途受限的永豐期貨模擬測試能力，不開放通用或正式環境交易命令。

## 安全邊界

- 只接受 `mode: simulation`。
- SDK 硬性使用 `simulation=True`。
- 只允許 TXFR1、一口、參考價限價、ROD、Auto。
- 非 dry-run 必須明確確認 simulation。
- `client_order_id` 必須唯一；本地稽核避免重送。
- 正式環境維持唯讀，`buy/sell/cancel` 仍不存在。

## 驗證結果

平台 56 項測試通過，外部模擬委託結果為 `Submitted / 00`，正式環境未存取。
