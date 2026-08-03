---
tool_gap_schema_version: 1
tool_gap_id: tmf-paper-rc25-formal-runtime-handler-unavailable-20260803
created_at: '2026-08-03T12:42:00+08:00'
reported_by: Governance Release Manager Agent
workflow: manage-ai-quant-lab-schedules
step: RC25 獨立 Operational QA Runtime／Fault／Alert／Session E2E
status: open_blocking_for_formal_runtime
severity: operational_management
release_id: tmf-paper-rc-20260803-25
release_state: frozen
requested_automation_id: ai-quant-lab-rc21-qa-runtime
requested_status: PAUSED
formal_handler: codex_app.automation_update
handler_available: false
configuration_observation_path: workspace/automation/control-plane/2026-08-03/automation-control-plane-9eabdd67f29546b76b4d.json
configuration_observation_sha256: 862d21e8cc05d0ccae86373e2093f9194629da31b70430e7fea709fdcb43bca7
configuration_verified: true
runtime_status: unknown_handler_unavailable
runtime_verified: false
automation_created: false
automation_enabled: false
automation_executed: false
zero_transaction_effect: true
new_risk_effect: none
live_effect: none
required_sessions: [day, night, cross_midnight]
---

# RC25 正式 Runtime Handler 未可呼叫

## 已驗證事實

- RC25 draft Release `tmf-paper-rc-20260803-25` 已完成 Contract、Prompt、Definition、Candidate Bundle、Registry、Ops／Report Preflight 與 semantic cross-binding；Automation 仍為 `PAUSED`、零交易權限。
- `report automation-config-inspect` 已以 RC25 Registry snapshot 驗證 Prompt path／SHA、Definition binding 與本機設定為 `PAUSED`；這只代表 configuration verified，不代表 Scheduler 已載入或已執行。
- 本輪可用工具清單沒有正式 `codex_app.automation_update`，因此無法取得同身分正式 Runtime Identity Receipt，也不能安全執行 Runtime Smoke、Fault、Alert 或 day／night／cross_midnight formal E2E。
- Offline Ops／Report Preflight 已通過，但離線 trace 不得代替正式 Runtime 或三個 required Session 的獨立營運證據。

## 安全結論

RC25 必須維持 draft／PAUSED／零新風險；不得以本機 TOML、離線 replay、configuration observation 或聊天內容宣稱正式 Runtime 已建立、已執行或 operational_ready。RC24 與既有 Frozen artifact 不回寫。

## 唯一解除條件

正式 `codex_app.automation_update` Handler 可呼叫後，須以 RC25 版本化 Contract／Definition／Prompt／Registry 重新取得同一 QA 身分的正式 configuration 與 Runtime identity receipt，再由未參與建置的 Operational QA Agent 依 Frozen Plan 執行 Runtime、Fault、Alert 及 day／night／cross_midnight E2E；所有 Gate 通過前不得啟用 Canary、Paper 新風險或 Live。
