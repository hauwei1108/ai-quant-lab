---
platform_handoff_schema_version: 1
handoff_id:
plan_id:
plan_sha256:
task_id:
parent_thread_id:
child_thread_id:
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

## Connector Preflight 與 Thread 重用

記錄本次使用的 `execution_surface`、`host_id`、`project_id`、`required_connectors`、live Preflight 結果，以及是否重用既有 Thread。若 Preflight 失敗、Handler 未掛載、Host／Project 不符或既有 Thread 不符合 idle／Heartbeat／Scope 條件，狀態必須是 `handler_unavailable_failed_closed`、`blocked` 或 `needs_scope_change`，不得以 TOML、聊天文字或歷史紀錄替代正式控制面。
