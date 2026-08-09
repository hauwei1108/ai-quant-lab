---
decision_schema_version: 1
decision_id: go-operational-release-sequencing-20260809
created_at: 2026-08-09T19:59:36+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_operational_release_sequence
decision_source: 使用者明確回覆「批准修正版順序」
authority_effect: none_until_operational_qa_and_canary
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go Operational Release 修正版順序

## Fact

- 現有 `quant-runtime-service` 尚未實作 Windows SCM Service；`runtime` 固定標示為 `offline_rehearsal`。
- Risk、Execution 與 Reconciliation 目前只由 Replay Adapter 提供，不能冒充 Paper Runtime。
- `AIQuantLabRuntime` 已由人類以系統管理員權限註冊為 Manual／Stopped／LocalService，但執行檔與設定尚不存在，且不得啟動。
- 現有日盤、夜盤與跨午夜排程契約為 `tmf-experimental-paper-automation-validation 2.13.3`；Codex Automation 仍是既有營運控制面。

## Human Decision

使用者批准以下順序：

1. Phase 3a 先把正式 Runtime 需要的 Portfolio、Risk、Paper Broker、Ops 與 Report 路徑實作成 Go；正式 Go Runtime 不得依賴 Python 子程序。
2. Phase 3b 才建立交易日循環、Windows SCM Adapter 與正式 Service 設定；排程時間沿用活動 Contract 2.13.3，交易日使用版本化 TAIFEX 年度日曆。
3. Windows Service 使用專用低權限身分；安裝後先保持 Manual／Stopped，既有 Codex 交易 Automation 保持 PAUSED，不刪除。
4. Phase 3c 完成 Operational Preflight、獨立 Operational QA、日盤／夜盤／跨午夜及故障情境後，才可進 Paper Canary。
5. Live 維持關閉；任何 Risk 拒絕、Kill Switch、資料或交易安全不明都不可由 Agent 或 Service 覆寫。

## Canonical Terms

- `Offline Runtime`：只允許 Replay Adapter，`operational_effect=none`。
- `Paper Runtime Candidate`：全部第一方正式執行路徑均為 Go，但尚未通過 Operational QA，因此不可建立 Paper 新風險。
- `Paper Runtime`：Paper Runtime Candidate 通過同 Release Operational QA 與 Canary Entry Gate 後的狀態。
- `Schedule Plan`：版本化、啟動時載入一次、由 TAIFEX 日曆展開的有限多交易日 Go Job 計畫。
- `Service Registration`：Windows SCM 設定狀態；它不等於 Runtime 已驗證、Scheduler 已執行或 Paper 已放行。

## Module／Interface／Seam／Adapter

- `Paper Runtime Module`：Interface 是一次交易週期所需的 Market、Signal、Portfolio、Risk、Paper Execution、Reconciliation 與 Evidence 終態；Implementation 必須全 Go。
- `Risk Seam`：Adapter 只能回傳批准或拒絕及不可變 Evidence；拒絕無覆寫入口。
- `Paper Broker Seam`：Adapter 只處理本地 Paper 委託、成交、停損、歸零、Snapshot 與 Reconciliation；正式券商出口與 Live 權限保持關閉。
- `Ops／Report Seam`：Adapter 提供 Claim、Heartbeat、Terminal、Outbox、Preflight 與 Readiness；不得包含投資判斷。
- `Windows SCM Seam`：Phase 3b 才加入 SCM Adapter；目前已註冊的空殼 Service 不得啟動。

## Release Gates

- Phase 3a 每個垂直切片先 Development 目標測試，再集中進 Operational Release 驗證。
- 任何正式 Go 路徑出現 Python executable、Python script 或 shell passthrough 相依即失敗。
- 日盤、夜盤、跨午夜缺任一 Session Evidence 時 fail closed。
- Service、Automation、Paper、Risk、Broker 與 Live 狀態在 Phase 3a 均不得改變。

