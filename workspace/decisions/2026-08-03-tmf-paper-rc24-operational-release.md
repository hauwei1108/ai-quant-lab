---
decision_id: tmf-paper-rc24-operational-release-20260803
decision_type: operational_release
status: approved_pending_propagation
impact_scan_status: blocked
unresolved_items: 4
release_id: tmf-paper-rc-20260803-24
supersedes_release_id: tmf-paper-rc-20260803-23
created_at: '2026-08-03T10:46:30+08:00'
owner: AI Hedge Fund Manager
scope: 以控制面 source seam refactor 後的 main commit 建立新的 RC24 Paper 候選，維持同一 PAUSED 零交易 Automation
decision: 建立新的版本化 Contract、Definition、Candidate Bundle、Registry Snapshot、Offline Preflight、Pre-execution QA Plan 與 Release；不得回填或修改 RC21、RC22、RC23 的不可變歷史證據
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
  - workspace/tool-gaps/2026-08-03-control-plane-refactor-old-release-binding.md
  - workspace/tool-gaps/2026-08-03-tmf-paper-rc21-automation-update-handler-unavailable.md
  - workspace/tool-gaps/2026-07-30-tmf-day-intraday-shadow-runtime.md
  - workspace/decision-impact-scans/2026-08-03-control-plane-source-seam-final.yaml
---

本 Decision 僅授權建立 RC24 候選與其治理證據鏈；不授權啟用正式 Automation、Paper、Live、Risk、Broker 或排程。
