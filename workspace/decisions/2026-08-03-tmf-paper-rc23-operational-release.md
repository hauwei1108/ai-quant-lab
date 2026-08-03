---
decision_id: tmf-paper-rc23-operational-release-20260803
decision_type: operational_release
status: approved_pending_propagation
release_id: tmf-paper-rc-20260803-23
supersedes_release_id: tmf-paper-rc-20260803-22
created_at: '2026-08-03T09:20:00+08:00'
owner: AI Hedge Fund Manager
scope: RC23 修正 Frozen RC22 configuration verification 欄位不一致，維持同一 PAUSED 零交易 Automation
decision: 建立新版本化 Release，將 Definition、Registry、Decision 與正式 inspect 的 configuration_verified 統一記錄為 false；不得回填 RC21 或 RC22。
effects:
  configuration_verified: false
  runtime_verified: false
  operational_ready: false
  new_risk_permitted: false
  paper_live_risk_broker_effect: none
constraints:
  automation_id: ai-quant-lab-rc21-qa-runtime
  required_status: PAUSED
  runtime_execution: forbidden
  canary_activation: forbidden
  frozen_rc21_mutation: forbidden
  frozen_rc22_mutation: forbidden
  main_registry_mutation: forbidden
---
