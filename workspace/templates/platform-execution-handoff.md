---
platform_handoff_schema_version: 2
handoff_id:
supersedes:
  path:
  sha256:
  reason:
plan_id:
plan_sha256:
task_id:
parent_thread_id:
child_thread_id:
orchestration_mode: native_subagent|standalone_thread
fanout_batch_id:
created_at:
execution_surface: mobile_direct|desktop_windows|remote_windows|cloud|unknown
host_id:
project_id:
working_directory:
required_connectors: []
connector_preflight:
  status: not_required|pending|passed|handler_unavailable_failed_closed|failed|unknown
  checked_at:
  evidence_ref:
  handler_names: []
thread_reuse:
  reused_existing_thread: false
  candidate_thread_id:
  candidate_status:
  previous_handoff_status:
  previous_parent_fan_in_status:
  scope_compatible: false
  active_heartbeat: unknown
from_agent: platform-implementation
to_agent: platform-planner
status: complete|blocked|needs_scope_change|needs_verification
model:
model_alias:
model_alias_status: not_requested|pending_human_decision|confirmed_and_registered
skill_refs: []
allowed_paths: []
write_set: []
shared_contract_refs: []
shared_registry_refs: []
shared_template_refs: []
changed_paths: []
contract_refs: []
changed_files_sha256: []
tests:
  - command:
    status: passed|failed|not_run
    evidence:
scope_drift:
  detected: false
  details:
parent_report_contract:
  required: true
  schema_path: workspace/templates/platform-parent-report.yaml
  gate_package: internal/orchestration
  strict_validator: DecodeAndValidateParentReport
  schema_extension: Draft202012Validator_test_only_executable
  exact_payload_osresolver_parity: required
  expected_binding_fields: [task_id, child_thread_id, fanout_batch_id, handoff_status, handoff_path, handoff_sha256]
  expected_fanout_batch_id: FanInVerification.ExpectedFanoutBatchID
  transport: native_subagent_return|standalone_message|parent_polling_acknowledgement
  required_fields: [task_id, status, terminal_status, child_thread_id, fanout_batch_id, changed_paths, changed_files_sha256, tests, blockers, handoff_path, handoff_sha256, commit_sha, remote_sha, next_step]
blockers: []
next_step:
---

# 平台子 Thread 執行 Handoff

## 執行摘要

## 已完成變更

## 測試與證據

列出實際執行的命令、輸出 Artifact、測試狀態與 SHA-256。聊天文字不得代替測試或正式 Evidence。

## 未完成事項與阻塞

## 範圍偏差

若有任何未列在 Execution Envelope 的檔案、Module、Contract、Model 或權限變更，狀態必須是`needs_scope_change`或`blocked`。

## 接收者下一步

## Parent Report契約

Handoff封存後，外部Parent Report必須直接列出所有`parent_report_contract.required_fields`，符合`schema_path`，並只由`strict_validator`連同父Thread建立的完整expected binding驗證。本檔頂層`status`、path與封存後計算的`handoff_sha256`都是該binding的一部分。本檔不得記錄自身SHA-256、Parent Report結果、父層acknowledgement或fan-in結果。

## Fan-in 限制

子Thread只可回報自己任務。只有父Thread可確認全部子任務終態、Handoff、write set衝突檢查與aggregate tests，並在Decision Impact Rescan寫入父層acknowledgement與fan-in結果；在此之前不得宣稱批次或總任務完成。

## Connector Preflight 與 Thread 重用

記錄本次使用的 `execution_surface`、`host_id`、`project_id`、`required_connectors`、live Preflight 結果，以及是否重用既有 Thread。重用時必須分別記錄 `previous_handoff_status`（前一份不可變 Handoff 的終態）與 `previous_parent_fan_in_status`（父 Thread 對前次外部 Report 的收件結果）；兩者不可互相改寫或推論。若 Preflight 失敗、Handler 未掛載、Host／Project 不符或既有 Thread 不符合 idle／Heartbeat／Scope 條件，狀態必須是 `handler_unavailable_failed_closed`、`blocked` 或 `needs_scope_change`，不得以 TOML、聊天文字或歷史紀錄替代正式控制面。
