---
tool_gap_schema_version: 1
tool_gap_id: tmf-paper-rc23-contract-invalid-for-ops-derive-20260803
created_at: '2026-08-03T11:10:30+08:00'
reported_by: Governance Release Manager Agent
workflow: operational-release-preflight
step: 建立 RC24 Contract
status: resolved_by_new_versioned_contract
severity: governance_artifact
release_id: tmf-paper-rc-20260803-23
requested_capability: 以正式 ops contract derive 從 RC23 Contract 產生下一版 Contract
outcome: automation_contract_invalid_missing_schedules
evidence_command: python tools/ops/bin/ops.py contract derive --source workspace/automation/contracts/tmf-experimental-paper-2.13.1-rc23.yaml
resolution: RC23 Contract 保留 immutable；改由格式有效的 workspace/automation/contracts/tmf-experimental-paper-2.13.1.yaml 以 ops contract derive 建立 RC24 Contract 2.13.2。
automation_executed: false
zero_transaction_effect: true
new_risk_effect: none
live_effect: none
---

# RC23 Contract 無法作為 ops derive source

RC23 的歷史 Contract 缺少目前 `ops` loader 要求的 `schedules` 結構，CLI 以 `automation_contract_invalid` fail closed。未修改 RC23；RC24 已改由格式有效的前一版 Contract 產生，並在新 Release 做完整 semantic cross-binding。
