---
decision_schema_version: 1
decision_id: go-strategy-runtime-caller-switch-20260809
created_at: 2026-08-09T14:24:19+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
impact_scan_status: in_progress
unresolved_items: 4
decision_type: platform_runtime_caller_migration
decision_source: 使用者明確指示執行 Go 歷史期限結構與 Regime Repository Adapter、strategyengine.Request 轉換及離線 Runtime caller 切換
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go Strategy Runtime Caller 切換

## Fact

- `quant-runtime run-integrated` 目前透過 `internal/strategyeval` 呼叫 Python Strategy CLI 計算訊號。
- Go `strategyengine.Engine.Evaluate` 已離線驗證五個策略引擎，但既有 `marketdata.Summary` 不含完整歷史期限結構與 trailing Regime 所需資料。
- Repository 已有 manifest 綁定的 FinMind `TaiwanFuturesDaily` JSONL、版本化 Product Spec、Regime Spec、Strategy Definition 與 frozen Config。

## Human Decision

使用者批准：以 Go 建立唯讀歷史期限結構與 Regime Repository Adapter，轉成 `strategyengine.Request`，把離線 `runtimeintegration` caller 從 Python `strategyeval` 切到 Go `strategyengine`；Python 暫時只保留為 Oracle。所有第一方可執行程式仍以 Go 為目標。

## Implementation Choice Inventory

- 語言：Go；`human_confirmed`。
- Runtime：既有 `cmd/quant-runtime run-integrated`；不新增 Runtime。
- 資料庫：不新增；唯讀既有 manifest／JSONL。
- Framework：不新增。
- 部署與排程：不變。
- Concurrency：不新增。
- Module／Interface／Seam：保留 `runtimeintegration.EvaluationSource.Evaluate` 與 `strategyengine.Engine.Evaluate`；新增隱藏於 Adapter 後方的 Repository／Request Builder。
- 資料契約：驗證 manifest 與 dataset SHA-256，使用既有 Product／Regime／Strategy／Config 版本化檔案；錯誤時 fail closed。
- 遷移：只切換離線 Caller；`internal/strategyeval` 與 Python 保留作 Oracle，不刪除。

## 邊界

- 允許：Go 唯讀 Repository Adapter、Request Builder、`run-integrated` wiring、目標與 parity 測試、治理與報告。
- 禁止：Automation、Paper／Live 狀態、Risk、Broker、正式部署、策略升級或交易授權變更。
- Verification stage：`milestone_verification`；完成前不得宣稱 operational ready。
