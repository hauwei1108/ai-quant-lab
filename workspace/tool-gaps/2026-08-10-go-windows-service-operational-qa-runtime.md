---
tool_gap_schema_version: 1
tool_gap_id: go-windows-service-operational-qa-runtime-20260810
created_at: '2026-08-10T08:30:00+08:00'
reported_by: AI Hedge Fund Manager Agent
workflow: operational-release-preflight
step: Phase 3c Windows Service Operational QA and Paper Canary Entry
status: open_blocking_paper_canary
severity: operational_management
release_id: go-paper-runtime-rc-20260810-1
release_state: draft
formal_control_plane: windows_service
service_name: AIQuantLabRuntime
service_state: Manual_Stopped
runtime_verified: false
canary_authorized: false
paper_new_risk_effect: none
live_effect: none
required_sessions: [day, night, cross_midnight]
---

# Go Windows Service Operational QA Runtime 缺口

## 已完成

- 已分離不可互換的 Pre-Canary 零交易 QA capability 與 Canary capability，兩者都綁定 Release、Frozen QA Plan、bundle manifest 與 runtime config SHA-256。
- 已建立有限年度排程 Runner、ProgramData atomic apply／rollback library gate，以及 Windows Service QA Plan／Release schema 2。
- Windows Service Release 必須綁定舊 Codex Automation Definition 與已驗證為 `PAUSED` 的 Observation；舊 Automation receipt 不得充當 Service Runtime Evidence。

## 阻擋項目

- 尚無原生 Windows Service identity receipt 與對應 Operational QA Result parser。
- 尚無正式 production `TriggerExecutor` 與 handler wiring；現況只能 fail closed。
- 尚無獨立告警 connector 與 delivery receipt，無法驗證故障告警是否實際送達。
- ProgramData apply／rollback 目前只有受 gate 保護的 Go library API，尚無可稽核的正式執行控制流程。

## 安全結論

這些缺口阻止 Release Freeze、正式 Runtime Smoke、日盤／夜盤／跨午夜 E2E 與 Paper Canary。`AIQuantLabRuntime` 必須維持 `Manual / Stopped`；不得部署至 ProgramData、啟動 Service、恢復舊 Automation、增加 Paper 新風險或啟用 Live。

## 解除條件

由建置端完成上述四項能力並固定同一 Release bundle 後，交由未參與建置的 Operational QA Agent 凍結計畫並執行原生 Service Runtime、故障、告警及三 Session E2E；所有 required scenario 取得 `passed` 且建立 `canary_entry: passed` 決定前，本缺口不得關閉。
