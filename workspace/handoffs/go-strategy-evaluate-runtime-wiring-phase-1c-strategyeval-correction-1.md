---
platform_handoff_schema_version: 2
handoff_id: go-strategy-evaluate-runtime-wiring-phase-1c-strategyeval-correction-1-20260809
supersedes:
  path: workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-strategyeval.md
  sha256: f9fccb588139ff18fd6663defcd58d8d475983b6dba6a5e56a1f603a842b0bad
  reason: 原 Strategy evaluate production 輸出的 market_manifest Evidence 合法包含 manifest_sha256 與 data_path；舊 decodeEvidence 以固定三欄拒絕，造成正式契約不相容。
plan_id: go-strategy-evaluate-runtime-wiring-phase-1c
plan_sha256: 1cf3bf641def9334d153ba04069daca94c859b29a15522f583879c4e6687b1f3
task_id: phase-1c-strategy-evaluate-correction-1
parent_thread_id: 019fdd64-adf2-7800-8adc-d8c3c8c6ac57
child_thread_id: 019fe468-9172-7722-891d-7abe19117080
orchestration_mode: native_subagent
fanout_batch_id: go-strategy-runtime-phase-1c-adapters-correction-1
created_at: 2026-08-09T10:50:41+08:00
execution_surface: desktop_windows
host_id: local
project_id: 544ac81c-9bd2-4740-8adc-e04695f16be5
working_directory: C:\repos\AI Quant Lab
required_connectors: []
connector_preflight:
  status: not_required
  checked_at: 2026-08-09T10:50:41+08:00
  evidence_ref: local_repository_and_process_only
  handler_names: []
thread_reuse:
  reused_existing_thread: true
  candidate_thread_id: 019fe468-9172-7722-891d-7abe19117080
  candidate_status: active
  previous_handoff_status: complete
  previous_parent_fan_in_status: rejected_for_contract_incompatibility
  scope_compatible: true
  active_heartbeat: unknown
from_agent: platform-implementation
to_agent: platform-planner
status: complete
model: gpt-5.6-luna
model_alias: Luna
model_alias_status: confirmed_and_registered
skill_refs:
  - skills/platform-plan-execution/SKILL.md
  - .agents/skills/codebase-design/SKILL.md
  - .agents/skills/tdd/SKILL.md
allowed_paths:
  - internal/strategyeval/adapter.go
  - tests/strategyeval/adapter_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-strategyeval-correction-1.md
write_set:
  - internal/strategyeval/adapter.go
  - tests/strategyeval/adapter_test.go
  - workspace/handoffs/go-strategy-evaluate-runtime-wiring-phase-1c-strategyeval-correction-1.md
shared_contract_refs:
  - internal/toolclient/toolclient.go
  - internal/runtimeintegration/contracts.go
  - tools/common/CLI_PROTOCOL.md
  - tools/strategy/CLI.md
shared_registry_refs: []
shared_template_refs:
  - workspace/templates/platform-execution-handoff.md
changed_paths:
  - internal/strategyeval/adapter.go
  - tests/strategyeval/adapter_test.go
contract_refs:
  - internal/strategyeval/adapter.go: required Evidence fields plus validated market_manifest metadata extension
  - internal/runtimeintegration/contracts.go: EvidenceReference intentionally excludes extension metadata
  - tools/strategy/CLI.md: Strategy evaluate Evidence output contract
changed_files_sha256:
  - path: internal/strategyeval/adapter.go
    sha256: c4e486c21b804ee4e3c4103dfe39398d5d3a71059d45e6d7ec27a8d33560ed22
  - path: tests/strategyeval/adapter_test.go
    sha256: f1ef96c319bec717360470da3ca2e985d3b8ee9c9602a3a909cf79068692afd8
tests:
  - command: C:\Program Files\Go\bin\go.exe test -count=1 ./tests/strategyeval
    status: passed
    evidence: correction tests passed, including legal market_manifest manifest_sha256/data_path metadata, metadata non-mapping into runtime contract, and missing/type/hash rejection.
  - command: git diff --check
    status: passed
    evidence: no whitespace or patch-format errors reported.
scope_drift:
  detected: false
  details: only the declared adapter, tests, and correction handoff were changed; the superseded handoff was not modified and no foundation, go.mod/go.sum, Python/CMD, Risk/Broker/Automation/Paper/Live, or workspace/data/signals paths were changed.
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
next_step: parent thread validates this correction handoff SHA, supersession binding, write-set disjointness, and strict Parent Report binding before correction fan-in.
---

## 執行摘要

完成 Strategy evaluate Evidence compatibility correction。`decodeEvidence` 現在嚴格要求每項 Evidence 具備合法 `type`、`path`、`sha256`，並允許既有 CLI 契約的附加 metadata。

## 已完成變更

- 支援合法 `market_manifest` Evidence 的 `manifest_sha256` 與 `data_path`。
- 對附加 metadata 做必要格式驗證；`manifest_sha256` 必須是小寫 64 字元 SHA-256，`data_path` 必須是非空字串且不得含 NUL。
- 附加 metadata 不映入 `runtimeintegration.EvidenceReference`，維持 runtime contract 最小化。
- 保留缺少必要欄位、錯型別、錯 hash 的 fail-closed 行為與 `errors.Is` domain errors。

## 測試與證據

以 fake runner 通過 public `EvaluationSource` seam 測試正式 market_manifest Evidence shape、metadata 不映射，以及 metadata/必要欄位錯誤。指定 Go 測試與 `git diff --check` 均通過。

## 未完成事項與阻塞

無。

## 範圍偏差

無；舊 Handoff 未修改。

## 接收者下一步

父 Thread 驗證 correction handoff SHA、supersedes binding、write set 與 Parent Report binding 後進行 correction fan-in。

## Parent Report 契約

Parent Report 的 `commit_sha` 與 `remote_sha` 均固定填基準 commit `ac4aa8a3a5c744c44657a5d1d06b6ec7c61dcc1f`；本 handoff 不記錄自身 SHA。
