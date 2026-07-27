---
decision_id: simulation-capital-model-20260724
created_at: 2026-07-24T17:07:50+08:00
owner: AI Hedge Fund Manager
status: approved_and_implemented
decision_type: simulation_risk_model
---

# 永豐模擬帳戶零保證金時的 Simulation 資金模型

## 待決策事項

永豐模擬環境接受 API 測試委託，但 margin 回傳權益與可用保證金均為 0。Risk Tool 因此拒絕任何非零開倉。是否建立獨立、明確標記 test-only 的 Simulation Capital Ledger？

## 建議

建立 Simulation Capital Ledger，但必須與 Broker Snapshot 並列，不得修改或偽造 Broker Snapshot。Risk Policy 應只在 `mode: simulation`、`test_only: true`、人類指定虛擬資金與嚴格一口限制時使用 Ledger；Paper、Live 與正式環境禁止使用。

## 證據

- 即時 Simulation Snapshot：權益 0、可用保證金 0、部位 0。
- Risk Decision：`risk-9264aeee93a3185d2154`，不可覆寫。
- Risk 檢查 21/22 通過，唯一失敗為 `max_margin_utilization`。
- 過去固定 API 簽署測試曾在模擬環境得到 Submitted，顯示券商模擬撮合與 margin 資料模型可能分離。

## 風險與替代方案

- 建立 Ledger：可測試完整 Agent Execution，但必須避免被誤用為真實資金。
- 不建立 Ledger：維持目前 Risk 規則，授權 Simulation 開倉將永遠被拒絕。
- 修改 Broker Snapshot 數字：禁止，會破壞稽核與真實性。
- 直接繞過 Risk：禁止。

## 批准後影響

只影響 test-only Simulation；正式 Kill Switch、正式帳務與 Live Risk Policy 不變。

## 人類決定

使用者已同意建立獨立 Simulation Capital Ledger。實作保持 test-only、simulation-only、不可覆寫 Broker Snapshot，並已透過永豐模擬環境完整驗證 submit、external status、cancel 與 external reconcile。

## 驗證結果

- Risk Decision：`risk-e375dc96687b42cc00d7`，23/23 通過。
- 一口 TXFR1 模擬委託：`Submitted / 00`。
- 撤單：`Cancelled / 00`，成交 0、取消 1。
- 外部對帳：六項一致。
- 正式環境未存取，正式 Kill Switch 維持啟用。
