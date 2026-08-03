---
tool_gap_schema_version: 1
tool_gap_id: tmf-paper-rc24-release-scoped-audit-failure-20260803
created_at: '2026-08-03T11:18:28+08:00'
reported_by: Governance Release Manager Agent
workflow: operational-qa-release-gate
step: release-scoped audit and final impact rescan
status: open_blocking_for_operational_ready
severity: release_governance
release_id: tmf-paper-rc-20260803-24
audit_path: reports/audit/2026-08-03/audit-a53e25cac3c2.json
audit_sha256: 01a27ac39311183b1e8c2bcf8ea34a71c51dcda1c274462130e13a60b8509efc
check_count: 2740
failure_count: 134
blocking_classes:
- current_integrity
- historical_json_integrity
operational_qa_decision_created: false
new_risk_effect: none
paper_live_effect: none
---

# RC24 Release-scoped Audit 未通過

最新 audit 未通過，包含目前 QA decision evidence SHA 漂移與既有 RC8 JSON artifact parse failures；歷史 evidence 不得回填。RC24 保持 Frozen、PAUSED、`runtime_verified=false`、`operational_ready=false`，直到未參與建置的 QA Agent 完成全部 required gate 且 audit 可通過。
