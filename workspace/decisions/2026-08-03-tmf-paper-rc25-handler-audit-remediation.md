---
decision_id: tmf-paper-rc25-handler-audit-remediation-20260803
decision_type: operational_release
status: approved_pending_propagation
impact_scan_status: blocked
unresolved_items: 2
release_id: tmf-paper-rc-20260803-25
supersedes_release_id: tmf-paper-rc-20260803-24
created_at: '2026-08-03T12:05:00+08:00'
owner: AI Hedge Fund Manager
scope: 修復Automation Registry prompt綁定稽核、歷史Artifact Lifecycle分類與Operational QA Runtime Plan template，建立新的RC25候選
decision: 建立新的版本化Contract、Prompt、Definition、Candidate Bundle、Registry Snapshot、Offline Preflight、獨立QA Plan與Release；RC24及更早Frozen artifact不得回填或修改
effects:
  configuration_verified: false
  runtime_verified: false
  operational_ready: false
  new_risk_permitted: false
  paper_live_risk_broker_effect: none
constraints:
  automation_id: ai-quant-lab-rc21-qa-runtime
  required_status: PAUSED
  runtime_execution: forbidden_until_independent_qa_passes
  canary_activation: forbidden
  paper_activation: forbidden
  live_activation: forbidden
  risk_access: forbidden
  broker_access: forbidden
  main_registry_mutation: forbidden
  frozen_history_mutation: forbidden
known_blockers:
  - workspace/tool-gaps/2026-08-03-tmf-paper-rc21-automation-update-handler-unavailable.md
  - workspace/tool-gaps/2026-08-03-rc24-release-scoped-audit-failure.md
  - workspace/decision-impact-scans/tmf-paper-rc25-handler-audit-remediation-20260803-initial.yaml
---

本 Decision 僅授權建立 RC25 候選與其治理證據鏈，並允許在正式 Handler 不可呼叫時，依既有 Automation Change Control 對現有 PAUSED TOML 做最小 prompt binding 修正；不授權啟用正式 Automation、Paper、Live、Risk、Broker 或任何新風險排程。
