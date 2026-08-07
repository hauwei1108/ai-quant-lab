---
platform_handoff_schema_version: 1
handoff_id:
plan_id:
plan_sha256:
task_id:
parent_thread_id:
child_thread_id:
created_at:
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
