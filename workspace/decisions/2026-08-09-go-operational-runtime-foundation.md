---
decision_schema_version: 1
decision_id: go-operational-runtime-foundation-phase-2a-20260809
created_at: 2026-08-09T16:18:47+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: platform_runtime_storage_scheduler_host_migration
decision_source: 使用者在本 Thread 明確批准 Phase 2a Driver 與 Module／Interface／Seam 選擇
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Go Operational Runtime Foundation Phase 2a

## Fact

- Python `tools/ops` 已固定 SQLite、WAL、Migration、Release、Cycle、Schedule Claim、Heartbeat、Terminal、Event Chain、Transactional Outbox 與 Recovery 契約。
- 既有 SQL Migration 位於 `tools/ops/migrations/001_initial.sql` 與 `002_operational_qa_gate.sql`，本階段不得改寫。
- Go Runtime 已完成 Policy Lease、離線 Cycle、Strategy Engine、歷史 Repository 與離線 Caller 切換，但尚無 Go 持久化、Scheduler 或常駐 Host。

## Human Decision

使用者批准：

1. SQLite Driver 固定為 `modernc.org/sqlite v1.56.0`，使用 `database/sql`，禁止 CGO。
2. `opsruntime` 為深 Module，隱藏 Migration、WAL、Transaction、Cycle Claim、Heartbeat、Event Chain、Outbox 與 Recovery。
3. 外部契約保留既有 `ops` CLI 語意；Go 移植不得改變既有 Schema、錯誤、冪等或 immutable semantics。
4. Scheduler Interface 只暴露有界執行生命週期；Windows Runtime Host 只暴露啟動、停止與健康狀態。
5. Phase 2a 僅建立離線候選，不安裝 Service、不啟用正式排程、不接 Risk、Broker、Paper 或 Live。

## Implementation Choices

- Language／Runtime：Go 1.26.5；既有已批准選擇。
- Database：既有 SQLite；Schema 與 Migration 不變。
- Driver：`modernc.org/sqlite v1.56.0`；人類批准。
- Framework：無；`database/sql` 與標準函式庫。
- Deployment：單一 Windows Runtime Host 候選；不安裝、不註冊、不啟用。
- Concurrency：沿用已批准有界工作並行；同一 Release／Cycle／Schedule／Attempt 由既有唯一鍵與 Lease fail closed。
- Module／Seam：`opsruntime`、`scheduler`、`runtimehost`；外部 CLI 契約不變。
- Adapter：SQLite production Adapter 加暫存資料庫測試 Adapter；Scheduler 使用可注入 Clock／Executor。
- Migration：expand–migrate；Python `ops` 保留作 Oracle，Go 先做離線 parity，不切換營運 Caller。

## Boundary

- Verification stage：`development`，里程碑結束時集中升級為 `milestone_verification`。
- 禁止修改 Automation、Paper、Live、Risk、Broker、既有 SQL Migration、正式 SQLite DB、Windows Service Registry 或排程控制面。
- 本 Decision 不構成 `operational_ready`、Canary 或 Live 批准。

## Milestone Result

- Phase 2a 已完成離線 Go SQLite、Schedule Run 與 Runtime Host 基礎。
- Python `ops` 驗證器可重算並通過 Go 寫入的事件鏈；完整 Event／Outbox snapshot、Asia／Taipei timestamp、Terminal artifact 冪等與既有 Lease 語意已固定。
- 本結果僅為 `offline_milestone_verified`，沒有正式 Scheduler、Service 安裝或任何投資／交易權限效果。
