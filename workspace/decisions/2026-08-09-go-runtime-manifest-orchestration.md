---
decision_schema_version: 1
decision_id: go-runtime-manifest-orchestration-phase-2b-20260809
created_at: 2026-08-09T18:27:27+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: platform_runtime_schedule_manifest_and_execution_wiring
decision_source: 使用者在本 Thread 明確回覆「批准」，選定版本化 JSON Schedule Manifest、啟動時載入一次及內部 Timer
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go Runtime Manifest Orchestration Phase 2b

## Fact

- Phase 2a 已完成純 Go SQLite `opsruntime`、有限批次 `scheduler` 與尚未安裝的 `runtimehost` 候選。
- Go Strategy Runtime 已可透過既有整合 Caller 讀取歷史市場資料、執行 Strategy Engine 並產生離線 Evidence。
- `quant-runtime-service` 目前仍使用不執行交易 Runtime 的 idle Task；Scheduler Executor 也尚未回傳真實 Runtime 終態。
- 現行營運仍由既有控制面負責；本階段沒有正式 Windows Service、正式排程、Paper 新風險、Risk、Broker 或 Live 權限。

## Human Decision

使用者批准：

1. Runtime Host 的 Job 來源採版本化 JSON Schedule Manifest。
2. Manifest 在 Host 啟動時只載入一次，不以 SQLite 或 Codex Automation 持續輪詢。
3. 已載入的有限 Job 由 Go 標準函式庫內部 Timer 依具體時間觸發。
4. 延續既有單一常駐 Windows Runtime Host、有界併發、不拆微服務、Go 1.26.5、純 Go SQLite 與禁止 CGO 的決定。
5. Phase 2b 只完成離線全鏈與日盤、夜盤、跨午夜測試；循環規則、Service 安裝、正式排程及任何營運啟用均另行進入 Operational Release。

## Implementation Choices

- `schedulemanifest`：嚴格解碼 schema v1，拒絕未知欄位、重複 Job、無效 Session、無效時間、越界 Lease 與缺失路徑。
- `integratedruntime`：抽出現有 `run-integrated` 的 Go in-process wiring，CLI 與 Scheduler 共用同一入口，不複製策略判斷。
- `runtimeexecutor`：把 Scheduler Execution 映射為一次整合 Runtime 執行，回傳可持久化的 Outcome、Transaction、Governance 與 Artifact digest。
- `runtimetask`：啟動時載入一次 Manifest、驗證既有 Release／event chain、使用 Timer 等待有限 Job，再透過 Scheduler 執行。
- `opsruntime` 增加 schedule lifecycle 唯讀查詢，讓重啟流程可區分 terminal、active 與 expired；這是既有資料表與權限內的 `implementation_detail`，不新增 Migration、寫入語意或外部契約。
- Scheduler 的 Executor seam 增加結構化 terminal result；此為本里程碑內部共享 seam，外部 `ops` CLI 與 Evidence 語意維持不變。
- Manifest 路徑與 SQLite 路徑由明確 CLI 參數提供；不新增 `.env` 或新的環境變數契約。

## Boundary

- Verification stage：先以 `development` TDD，完成 Caller／共享 Seam 切換後集中升級為 `milestone_verification`。
- 只允許有限、具體時間的離線 Job；不在 Phase 2b 固定日曆循環或市場假日規則。
- 禁止修改既有 SQL Migration、正式 SQLite DB、Automation、Paper、Live、Risk、Broker、Windows Service Registry 或正式排程控制面。
- Python 只保留作 Oracle；本階段不刪除 Python。
- 本 Decision 不構成 `operational_ready`、Canary 或 Live 批准。

## Acceptance

- Host 不再使用 idle Task；服務候選可從 Manifest 執行一次完整 Go Runtime 鏈。
- Scheduler 將真實 `signal`／`no_trade`／失敗結果與 Artifact SHA-256 寫入 OpsRuntime terminal／event／outbox。
- 重啟不重複已完成 Job；活動 Claim、過期 Lease 與 event-chain 異常 fail closed。
- 日盤、夜盤與跨午夜皆有完全離線 E2E 測試。
- `CGO_ENABLED=0` tests／build、完整 Go tests、`go vet`、雙軸 Review、Repository Audit 與最終 Impact Scan 通過後，才可標記 `offline_milestone_verified`。

## Milestone Result

- Phase 2b 已完成版本化 JSON Manifest、啟動時單次載入、內部 Timer、真實 Go Strategy Runtime Caller、結構化 Scheduler terminal 與 OpsRuntime event／outbox 全鏈。
- 日盤與夜盤以 Production Adapter 進入 Go Strategy Engine；跨午夜以固定離線市場輸入進入實際 Go Cross-session Engine，不改寫目前仍為 `backtested` 的正式 Strategy State，也不放寬 Lifecycle Gate。
- 已完成 restart terminal suppression、active／expired fail closed、event-chain recovery、Manifest 單次載入與三個 required Session E2E。
- 本結果僅為 `offline_milestone_verified`；Service 安裝、循環規則、正式排程、Automation、Paper、Risk、Broker 與 Live 仍未啟用。
