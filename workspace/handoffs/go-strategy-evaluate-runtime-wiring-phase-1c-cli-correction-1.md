---
platform_handoff_schema_version: 2
handoff_id: go-strategy-evaluate-runtime-wiring-phase-1c-cli-correction-1-20260809
supersedes:
  path: workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli.md
  sha256: d0e1e6d82b55c713037a1f70aa541204f6c33b7341ba443bf03a6d49090eb376
  reason: 修正 run-integrated strict semantic validation 與 TMF operating scope；原 Handoff 保持封存不變。
plan_id: go-strategy-evaluate-runtime-wiring-phase-1c
plan_sha256: 1cf3bf641def9334d153ba04069daca94c859b29a15522f583879c4e6687b1f3
task_id: phase-1c-quant-runtime-integration-correction-1
parent_thread_id: 019fdd64-adf2-7800-8adc-d8c3c8c6ac57
child_thread_id: 019fe470-139c-7073-9cd3-8c469cb471ba
orchestration_mode: native_subagent
fanout_batch_id: go-strategy-runtime-phase-1c-cli-correction-1
created_at: 2026-08-09T11:12:56+08:00
execution_surface: desktop_windows
host_id: local
project_id: 544ac81c-9bd2-4740-8adc-e04695f16be5
working_directory: C:\repos\AI Quant Lab
required_connectors: []
connector_preflight:
  status: not_required
  checked_at: 2026-08-09T11:12:56+08:00
  evidence_ref: local_repository_and_process_only
  handler_names: []
thread_reuse:
  reused_existing_thread: true
  candidate_thread_id: 019fe470-139c-7073-9cd3-8c469cb471ba
  candidate_status: active
  previous_handoff_status: complete
  previous_parent_fan_in_status: spec_review_correction_requested
  scope_compatible: true
  active_heartbeat: unknown
from_agent: platform-implementation
to_agent: platform-planner
status: complete
model: gpt-5.6-terra
model_alias: Terra
model_alias_status: confirmed_and_registered
skill_refs:
  - skills/platform-plan-execution/SKILL.md
  - .agents/skills/tdd/SKILL.md
allowed_paths:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli-correction-1.md
write_set:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli-correction-1.md
shared_contract_refs:
  - workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.3.0.yaml
  - internal/runtime/
  - internal/marketdata/
  - internal/toolclient/
shared_registry_refs: []
shared_template_refs:
  - workspace/templates/platform-execution-handoff.md
changed_paths:
  - cmd/quant-runtime/main.go
  - tests/runtime/cli_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-cli-correction-1.md
contract_refs:
  - cmd/quant-runtime/main.go: run-integrated strict manifest semantic boundary and TMF-only scope.
  - internal/runtime/runtime.go: replay text is consumed only after manifest acceptance and remains unchanged.
  - workspace/governance/operating-scope/ai-quant-lab-go-agent-runtime-1.3.0.yaml: products is restricted to TMF.
changed_files_sha256:
  - path: cmd/quant-runtime/main.go
    sha256: 61130c58d7c14ad36cf8820cfa60bec96eadb00e611a3a5d37a9efdbad3e0292
  - path: tests/runtime/cli_test.go
    sha256: 42526b76e1d678b51eb66acdc2a2ebb6714fd23e9dfedbdc2ffc42de9812179b
tests:
  - command: C:\Program Files\Go\bin\go.exe test -count=1 ./tests/runtime
    status: passed
    evidence: CLI black-box suite passed, including empty/blank/edge-whitespace cycle_id, replay required text, and TX scope rejection as usage exit 2.
  - command: C:\Program Files\Go\bin\go.exe test -count=1 ./...
    status: passed
    evidence: All Go packages passed, including existing run regression and Phase 1b TX market/toolclient coverage.
  - command: python -m unittest tools.common.tests.test_cli_contract_baseline
    status: passed
    evidence: Ran 2 tests in 4.743s; OK.
  - command: git diff --check
    status: passed
    evidence: No whitespace or patch-format errors; only working-copy line-ending warnings were emitted.
scope_drift:
  detected: false
  details: 僅修改 correction write set；未修改舊 CLI Handoff、Runtime、adapters、Phase 1b TX 支援、go.mod/go.sum、Python/CMD、Risk/Broker/Automation/Paper/Live、workspace/data 或 workspace/signals。
parent_report_contract:
  required: true
  schema_path: workspace/templates/platform-parent-report.yaml
  gate_package: internal/orchestration
  strict_validator: DecodeAndValidateParentReport
  schema_extension: Draft202012Validator_test_only_executable
  exact_payload_osresolver_parity: required
  expected_binding_fields: [task_id, child_thread_id, fanout_batch_id, handoff_status, handoff_path, handoff_sha256]
  expected_fanout_batch_id: FanInVerification.ExpectedFanoutBatchID
  transport: native_subagent_return
  required_fields: [task_id, status, terminal_status, child_thread_id, fanout_batch_id, changed_paths, changed_files_sha256, tests, blockers, handoff_path, handoff_sha256, commit_sha, remote_sha, next_step]
blockers: []
next_step: 父 Thread 驗證 correction Handoff 的 supersedes binding、SHA-256、Parent Report binding、write-set conflict 與 aggregate tests 後執行 correction fan-in。
---

# 平台子 Thread Correction Handoff

## 執行摘要

完成 `run-integrated` strict manifest 語意修正。CLI 現在於建立任何 production adapter 或呼叫 Runtime 前，拒絕空白／首尾空白的 `cycle_id` 與 replay 必填文字，並依 Operating Scope 1.3.0 只接受 TMF。

## 已完成變更

- `cycle_id` 必須非空、不得只有空白、不得含首尾空白或 NUL。
- replay 的 Risk reason、Execution order ID／reason 與 Reconciliation reason 均是可能由 Runtime 使用的必填 fixture，統一在 manifest 邊界拒絕空白、首尾空白或 NUL。
- `run-integrated product=TX` 固定回 `invalid_manifest`、usage exit 2；既有 `run` 與 Phase 1b market/toolclient 的 TX 支援未變。
- 未修改 Runtime 或任何 adapter。

## 測試與證據

以 CLI 黑箱測試先重現原行為：無效 cycle/replay text 會延後回 6 或被接受，TX 也會被接受；最小修正後全部改為 exit 2。指定 runtime suite、全庫 Go suite、Python CLI baseline 與 diff check 均通過。

## 未完成事項與阻塞

無。

## 範圍偏差

無；舊 Handoff SHA-256 重新驗證仍為 `d0e1e6d82b55c713037a1f70aa541204f6c33b7341ba443bf03a6d49090eb376`，未被修改。

## 接收者下一步

父 Thread 重新讀取本 correction Handoff、計算其 SHA-256，並執行 strict Parent Report binding 與 correction fan-in。

## Parent Report 契約

外部 Parent Report 的 `commit_sha` 與 `remote_sha` 均固定填基準 `21782ade16ad849f96c82f3599dce78ccdd4c5fd`；本 Handoff 不記錄自身 SHA-256或父層 acknowledgement。
