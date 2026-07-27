---
gap_id: authorized-simulation-lifecycle-20260724
task_id: authorized-simulation-lifecycle-preflight-2026-07-24
created_at: 2026-07-24T16:17:16+08:00
status: resolved
severity: blocking
owner: Platform Agent
---

# 授權 Simulation 生命週期缺少即時帳務與外部對帳能力

## 阻斷的 Workflow

`Risk → Execution Authorization → Simulation Submit → External Status → Cancel → External Reconcile`

## 已確認能力

- `broker simulation-capabilities` 成功。
- Run ID：`68d0ec88a43f49829482f4271fa7e091`
- Shioaji：1.2.8
- Simulation：true
- 期貨帳戶：1
- 正式環境存取：false
- 本次未送出、修改或取消委託。

## 缺少的 CLI

### `broker simulation-snapshot`

需求：

- 使用 `simulation=True` 查詢模擬期貨 margin 與 positions。
- 產生 Risk Tool 可驗證的不可覆寫 Snapshot。
- 明確標記 environment、simulation 與 production_accessed。
- 不輸出帳號或憑證。

### `broker simulation-instrument`

需求：

- 使用 `simulation=True` 取得 TXFR1 合約可用狀態、參考價與最小跳動。
- 不替 Agent 決定價格，只提供可稽核輸入。
- 不訂閱行情、不啟用 CA。

### Simulation 外部狀態刷新與對帳

需求：

- `execution-status` 必須能刷新 Shioaji 模擬端委託狀態。
- 只能透過已綁定的不可逆 `custom_field` 尋找唯一委託。
- 找不到或找到多筆時 fail-closed。
- `execution-reconcile` 必須核對外部委託狀態、取消結果與本地 Event Chain。
- 未完成外部核對時不得回傳 `external_state_verified: true`。

## 為何停止

- 使用 test-only Fixture 取代即時模擬帳務，會讓 Risk Authorization 失去實際風控意義。
- 使用正式帳務 Snapshot 會因環境不一致且目前可用保證金為 0 而不成立。
- 直接呼叫 Shioaji SDK 取得資料違反 Broker Tool 唯一出口。
- 只看本地事件鏈無法證明永豐模擬端已收到或取消委託。

## 驗收條件

1. 新能力先完成 CLI 契約、dry-run、路徑與不可覆寫規則。
2. Broker 與全平台離線測試通過。
3. `simulation-snapshot` 與 `simulation-instrument` 外部唯讀驗證成功。
4. 重新產生 Risk Decision 與短效 Execution Authorization。
5. 一口 TXFR1 模擬委託可完成 submit、外部 status、cancel 與 external reconcile。
6. 全程 `production_accessed: false`。

## 2026-07-24 實作結果

- `broker simulation-snapshot`：已實作，外部唯讀驗證成功。
- `broker simulation-instrument`：已實作，TXFR1 外部唯讀驗證成功。
- `execution-status --refresh`：已實作，唯一委託與事件鏈離線測試通過。
- `execution-reconcile --refresh`：已實作，外部狀態比對離線測試通過。
- Broker 測試 29/29，全平台測試 75/75。
- Simulation Snapshot Run：`3b1c2982dbe54aad8d7369cb13a7d9ad`。
- Simulation Instrument Run：`9c431bfe85894cab908517ab85246fd9`。
- 實際外部 submit/status/cancel/reconcile 尚未執行，因 Risk Tool 對零可用保證金回傳不可覆寫拒絕。
- 剩餘阻斷不是 CLI 缺失，而是 Simulation 資金模型治理決策。

## 2026-07-24 外部閉環驗收

- 後續已使用 Simulation Capital Ledger 產生 Risk Decision `risk-e375dc96687b42cc00d7`，23/23 通過。
- 永豐模擬環境一口 TXFR1 限價委託成功回傳 `Submitted / 00`。
- 外部狀態刷新、撤單與對帳完成，最終為 `Cancelled / 00`、`deal_quantity: 0`、`matched: true`。
- 全程 `simulation: true`、`production_accessed: false`，正式 Kill Switch 保持啟用。
- 完整證據：`reports/daily/2026-07-24/authorized-simulation-external-lifecycle.md`。

本 Tool Gap 已完成全部原驗收條件。這不構成策略 Paper、Live 或資金批准。
