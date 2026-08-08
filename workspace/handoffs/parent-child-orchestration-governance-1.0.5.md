---
platform_handoff_schema_version: 2
handoff_id: parent-child-orchestration-governance-1.0.5
supersedes:
  path: workspace/handoffs/parent-child-orchestration-governance-1.0.4.md
  sha256: 923ac66d7aefc74a5e0df693038240486232d6c6e8d822413e1f73bc12357e7e
  reason: 最終收斂批次層 ExpectedFanoutBatchID、Draft 2020-12 與 Go strict seam 的同 payload 契約
plan_id: parent-child-orchestration-governance
plan_sha256: 12cd89b6426a1ae5c75cd065d56a5e416c843a2f89e1ec670964316a91dc64d7
task_id: finalize-orchestration-gate-contract
parent_thread_id: 019fdd64-adf2-7800-8adc-d8c3c8c6ac57
child_thread_id: 019fe0dd-8fde-7693-8bee-645cee0fbb59
orchestration_mode: native_subagent
fanout_batch_id: parent-child-orchestration-governance-20260808-final-contract-1
created_at: 2026-08-08T20:09:48+08:00
execution_surface: desktop_windows
host_id: local
project_id: 544ac81c-9bd2-4740-8adc-e04695f16be5
working_directory: 'C:\repos\AI Quant Lab'
required_connectors: []
connector_preflight:
  status: not_required
  checked_at: 2026-08-08T20:09:48+08:00
  evidence_ref: Frozen Plan 1.0.5 的 required_connectors 為空；本任務未呼叫 Connector
  handler_names: []
thread_reuse:
  reused_existing_thread: true
  candidate_thread_id: 019fe0dd-8fde-7693-8bee-645cee0fbb59
  candidate_status: previous_complete_idle
  scope_compatible: true
  active_heartbeat: false
  evidence:
    - 父 Thread preflight 確認前次任務為 complete
    - 父 Thread preflight 確認目前 idle 且無 active heartbeat
    - 父 Thread preflight 確認同一 Project 與同一工作目錄
    - 父 Thread preflight 確認 Scope 1.0.4 為相容 superseding 版本
from_agent: platform-implementation
to_agent: platform-planner
status: complete
model: gpt-5.6-terra
model_alias:
model_alias_status: not_requested
skill_refs:
  - skills/platform-plan-execution/SKILL.md
  - codebase-design
  - tdd
allowed_paths:
  - skills/platform-plan-execution/SKILL.md
  - workflows/platform/plan-to-execution-model-separation.md
  - agents/platform-planner/AGENT.md
  - agents/platform-implementation/AGENT.md
  - workspace/templates/platform-plan.yaml
  - workspace/templates/platform-execution-handoff.md
  - workspace/templates/platform-parent-report.yaml
  - internal/orchestration/path.go
  - internal/orchestration/gate.go
  - internal/orchestration/parent_report.go
  - tests/orchestration/gate_test.go
  - workspace/handoffs/parent-child-orchestration-governance-1.0.5.md
write_set:
  - skills/platform-plan-execution/SKILL.md
  - workflows/platform/plan-to-execution-model-separation.md
  - agents/platform-planner/AGENT.md
  - agents/platform-implementation/AGENT.md
  - workspace/templates/platform-plan.yaml
  - workspace/templates/platform-execution-handoff.md
  - workspace/templates/platform-parent-report.yaml
  - internal/orchestration/path.go
  - internal/orchestration/gate.go
  - internal/orchestration/parent_report.go
  - tests/orchestration/gate_test.go
  - workspace/handoffs/parent-child-orchestration-governance-1.0.5.md
shared_contract_refs:
  - skills/platform-plan-execution/SKILL.md
  - workflows/platform/plan-to-execution-model-separation.md
  - workspace/templates/platform-parent-report.yaml
shared_registry_refs: []
shared_template_refs:
  - workspace/templates/platform-plan.yaml
  - workspace/templates/platform-execution-handoff.md
changed_paths:
  - skills/platform-plan-execution/SKILL.md
  - workflows/platform/plan-to-execution-model-separation.md
  - agents/platform-planner/AGENT.md
  - agents/platform-implementation/AGENT.md
  - workspace/templates/platform-plan.yaml
  - workspace/templates/platform-execution-handoff.md
  - workspace/templates/platform-parent-report.yaml
  - internal/orchestration/path.go
  - internal/orchestration/gate.go
  - internal/orchestration/parent_report.go
  - tests/orchestration/gate_test.go
contract_refs:
  - workspace/plans/parent-child-orchestration-governance-1.0.5.yaml
  - workspace/governance/operating-scope/platform-parent-child-orchestration-1.0.4.yaml
  - workspace/decisions/2026-08-08-parent-child-orchestration.md
  - workspace/decision-impact-scans/parent-child-orchestration-20260808-final-contract-initial.yaml
changed_files_sha256:
  - {path: skills/platform-plan-execution/SKILL.md, sha256: e22afdaea2711996c5e981132d372d928fd17f6fc090418aab5bc797dd021ae2}
  - {path: workflows/platform/plan-to-execution-model-separation.md, sha256: 63020eaf93b5eb8ee8c75bdeadb54a89b19f11e0a7a80e96825c92c0613aa079}
  - {path: agents/platform-planner/AGENT.md, sha256: 05b40c6310ccd4c6d03c6aad571b9d2cec73bc0a20cee0f1acc2f2a7ba70d5a7}
  - {path: agents/platform-implementation/AGENT.md, sha256: d6df94fd5a129e23e48f1ee8ab609b9044dd870b530e550ac7048b3428ff7aac}
  - {path: workspace/templates/platform-plan.yaml, sha256: 2baaa03054135d2887009b2f43c478d3abd686faf9ce11459b2ca0177ea62736}
  - {path: workspace/templates/platform-execution-handoff.md, sha256: 9f4672342ff9106c3b18a5f05babb31b0d9a63002a42193740f447a67766d26e}
  - {path: workspace/templates/platform-parent-report.yaml, sha256: 2498d9e9711e97d4fbd1c92fccd5584b742fc6655ecd3ef0aabbfb17f212c548}
  - {path: internal/orchestration/path.go, sha256: a43899d662f18d09c23692952638d7e1ff58a81c28dc840a1831581317751534}
  - {path: internal/orchestration/gate.go, sha256: 23e255e601f162ed096c47e5e6b43c81acd52017531d2a6d39a6df47eae359d5}
  - {path: internal/orchestration/parent_report.go, sha256: a53161a8c4a1a5b23d947a6842b2a550f1ad4518772f080df59bb927592a8fd8}
  - {path: tests/orchestration/gate_test.go, sha256: f1b793e1b6563642dc13ef66513f59f9402cb78282315e360f5eade83c8dffb3}
tests:
  - command: TDD red 1 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: 預期編譯失敗；FanInVerification 尚未提供 ExpectedFanoutBatchID，未提交失敗狀態
  - command: TDD green 1 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: batch-level expected binding 與 cross-batch child 拒絕通過
  - command: TDD red 2 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: 預期發現 Schema 接受 complete failed test，且 Go 接受 required arrays=null，未提交失敗狀態
  - command: TDD green 2 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: Draft 2020-12 conditional 與 Go strict seam 同 payload matrix 一致
  - command: TDD red 3 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: 預期治理契約尚未要求 ExpectedFanoutBatchID，未提交失敗狀態
  - command: TDD green 3 — go test -count=1 ./tests/orchestration
    status: passed
    evidence: Skill、Workflow、Agent 與 Templates 已同步 batch-level strict 契約
  - command: gofmt -d internal/orchestration tests/orchestration
    status: passed
    evidence: 無輸出
  - command: go test -count=1 ./internal/orchestration ./tests/orchestration
    status: passed
    evidence: strict public seams、same payload matrix、獨立 duplicate regressions 與 archived 1.0.4 fixture 通過
  - command: go test -count=1 ./...
    status: passed
    evidence: 全專案 Go tests 通過
  - command: go vet ./internal/orchestration ./tests/orchestration
    status: passed
    evidence: 無輸出
  - command: python -m unittest tools.common.tests.test_cli_contract_baseline
    status: passed
    evidence: Ran 2 tests; OK
  - command: python Draft202012Validator preflight and same payload matrix
    status: passed
    evidence: jsonschema 4.25.1；矩陣由 Go public seam test 實際呼叫 Draft202012Validator
  - command: JSON Schema and YAML template parse
    status: passed
    evidence: Parent Report Schema 與 Plan Template 成功解析
  - command: git diff --check
    status: passed
    evidence: 無輸出且 exit 0
  - command: report audit --cycle 2026-08-08
    status: passed
    evidence: run_id=c7970db6ad8f42aa9d06c45d61ad991e；2752 checks、0 blocking failures、143 既有 non-blocking legacy gaps
scope_drift:
  detected: false
  details: 僅修改 Frozen Plan 1.0.5 授權的 11 個非 Handoff 路徑，並建立本替代 Handoff；未修改 Plan、Scope、Decision、Impact Scan、go.mod、CLI、Automation、Paper、Live、Risk 或 Broker。
parent_report_contract:
  required: true
  schema_path: workspace/templates/platform-parent-report.yaml
  gate_package: internal/orchestration
  strict_validator: DecodeAndValidateParentReport
  expected_fanout_batch_id: FanInVerification.ExpectedFanoutBatchID
  expected_binding_fields: [task_id, child_thread_id, fanout_batch_id, handoff_status, handoff_path, handoff_sha256]
  transport: native_subagent_return
  required_fields: [task_id, status, terminal_status, child_thread_id, fanout_batch_id, changed_paths, changed_files_sha256, tests, blockers, handoff_path, handoff_sha256, commit_sha, remote_sha, next_step]
blockers: []
next_step: 父 Thread 重新計算本封存 Handoff 的 SHA-256，以本 Plan 唯一 batch 建立 ExpectedChildEvidence 與 ExpectedFanoutBatchID，驗證 External Parent Report、11 個非 Handoff 檔案雜湊及 acknowledgement，完成獨立 standards/spec 審查、fan-in 與 Decision Impact Rescan；子 Thread 不得宣稱整批完成。
---

# 父子 Thread 編排 Gate 最終契約 Handoff 1.0.5

## 執行摘要

已完成最終可執行編排契約修正：fan-in 現在要求 batch-level `ExpectedFanoutBatchID`，所有 child binding 與 External Parent Report 都必須精確屬於該 batch。Draft 2020-12 Schema 與 Go strict seam 以同一 payload matrix 實際交叉驗證，required arrays 為 `null` 時 fail closed。

本 Handoff 為封存證據，不保存自身 SHA-256、Parent acknowledgement、fan-in 結果或可變 Parent Report 結果。

## 已完成變更

- `FanInVerification` 以 `ExpectedFanoutBatchID` 驗證每個 child binding；Report 仍以同一 binding 的 batch 通過 strict decoder 驗證。
- Schema 的 `if`／`then`／`contains` 條件明確要求 complete 的 tests 全數 passed 且 blockers 為空；non-complete 必須有 blocker 或 failed/not_run evidence。
- strict Go decoder 在解碼前拒絕四個 required array 欄位的 JSON `null`，但保留契約允許的 blocked no-change 空陣列。
- 測試以獨立來源讀取 Frozen Plan 1.0.4、實際封存 Handoff 1.0.4，並使用不共用常數的 Report JSON literal；duplicate task、child、Handoff 各自獨立回歸。

## 未完成事項與阻塞

無子任務阻塞。父 Thread 的獨立 standards/spec 審查、fan-in、acknowledgement 與 final Decision Impact Rescan 尚未由子 Thread 執行。

## 範圍偏差

無。

## 接收者下一步

父 Thread 須驗證本封存 Handoff、External Parent Report 與 11 個非 Handoff 檔案雜湊；以唯一 canonical receipt 完成獨立審查、aggregate tests 與 Decision Impact Rescan。

## Parent Report 契約

本 Handoff 封存後，Native Subagent 終局 return／notification 必須以嚴格 JSON 傳遞 External Parent Report。父 Thread 必須以本 Handoff 的 task、child、唯一 batch、頂層 status、path 與封存後 SHA 建立 ExpectedParentReportBinding，並將同一 batch 設定為 `ExpectedFanoutBatchID`；只可由 `DecodeAndValidateParentReport` 驗證。封存後 `handoff_sha256` 只出現在外部 Report 與父層 receipt，不可回寫本檔。
