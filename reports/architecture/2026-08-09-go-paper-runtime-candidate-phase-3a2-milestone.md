# Go Paper Runtime Candidate Phase 3a2 Milestone

## 結論

Phase 3a2 已完成前兩個可整合切片：`phase_3a2a_candidate_caller_wired` 與 `phase_3a2b1_safe_event_replay_wired`。正式 Go Candidate Caller 現在具備受限 Portfolio／Risk／Local Paper Broker ports、不可變 Risk Evidence、SQLite Journal、Event Replay 與三個 Runtime coverage 的 fail-closed Readiness；所有路徑仍固定 `operational_effect=none`、`new_risk=false`、`canary_eligible=false`。

本里程碑未啟動已註冊的 Windows Service；`AIQuantLabRuntime` 維持 `Manual／Stopped／LocalService`。Automation、Paper、Risk、Broker 與 Live 外部狀態均未變更。

## 已完成

- Typed `CandidateCaller` 與正式 `JournaledCandidateCaller` 分離既有 `offline_rehearsal`；外部呼叫端不能以任意字串切換模式，也不能取得 sealed Execution ports。
- 確定性 Portfolio adapter 只能接受 Runtime 已計算的 desired target，不能選策略、覆寫方向或放大 `max_contracts`。
- Candidate Risk Gate 即使收到 approved immutable Decision，非零 target 仍固定以 `operational_qa_required` 拒絕；原始 rejected Decision 的原因與 Evidence identity 均保留。
- Local execution／reconciliation adapter 只封裝記憶體 `paperbroker.LocalLedger`，正式 Candidate Caller 不會呼叫 Execution 或建立 position。
- `JournaledCandidateCaller` 自動將 Cash 或 Risk-Rejected 終態寫入 typed `CandidateJournalPort`；Journal 失敗回傳 `GovernancePending=true` 並 fail closed。
- `opsruntime` 使用既有 `runtime_events` 與 `artifact_outbox`，不新增 SQL migration；Event／Outbox 同 transaction、重播冪等、衝突拒絕、非法 transition 在 commit 前拒絕。
- Projection 只從已驗證 Event Chain 重建；day、night、cross_midnight 全部 terminal 後仍固定 `operational_qa_required`，不會自動升級。

## 驗證

- `CGO_ENABLED=0 go test -count=1 ./internal/opsruntime ./internal/runtime ./tests/opsruntime ./tests/paperruntime ./tests/runtime`：通過。
- `CGO_ENABLED=0 go test -count=1 ./...`：通過。
- `CGO_ENABLED=0 go vet ./...`：通過。
- `gofmt`、`git diff --check`、YAML、秘密與 production source dependency scan：通過。
- Migration SHA-256 未變：`001_initial.sql=3821ecbce0dafcb2590b4d69d23649d349968f702e95a09fa000201d09164910`；`002_operational_qa_gate.sql=c0f72137895c72e00016ecd08e2dd3f68d35a5144af85b7d0906d1065a5610a2`。
- Repository Audit：2,752 項檢查、0 項阻斷失敗；143 項既有歷史完整性缺口依 lifecycle policy 保持非阻斷。

## 雙軸 Review

- Standards 硬性 finding：繁中錯誤訊息已修正；3a2b 狀態由本最終影響掃描固定。Data Clumps、enum switches 與跨 package 測試 fixture 重複屬非阻斷 judgement calls，保留 typed explicitness 與測試邊界。
- Spec blocking finding：正式 Caller 未接 Journal 已由 `JournaledCandidateCaller` 修正；Risk immutable Evidence 亦已帶入 Runtime result 與 evidence。
- `cross_midnight` 的 night Broker Policy 與跨交易日映射明確保留為 `phase_3a2b2`，本里程碑不宣稱已完成正式 Broker 規則或完整 Paper Runtime。

## 下一步

Phase 3a2b2 依 Luna Oracle 順序完成：Risk fail-closed Golden、TMF 日盤一口委託生命週期、夜盤跨午夜映射、日夜共用帳戶風險，以及完整 Ops／Report Readiness。完成後才進 Phase 3b Windows SCM 與循環排程。
