---
decision_schema_version: 1
decision_id: rc16-draft-before-control-plane-20260801
created_at: "2026-08-01T20:20:54.2176221+08:00"
owner: Governance Release Manager Agent
status: approved_pending_propagation
impact_scan_status: in_progress
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# RC16 必須在 Draft 階段建立正式零交易 Automation

## 決定

建立全新 `tmf-paper-rc-20260801-16` 候選，不回填或修改 Frozen RC15。RC16 先建立版本化
Contract、Prompt、Definition、Candidate Definition Bundle 與明確 Registry 條目；完成逐情境
Preflight 與完整 Manifest 後，只透過 `ops release create` 產生 draft。

正式 `ai-quant-lab-rc16-qa-runtime` 必須在 RC16 仍為 draft 時，由 Agent 使用
`codex_app.automation_update` 建立為 `PAUSED`。QA Plan 凍結與 Release Frozen 前不得執行；正式
Runtime 身分、故障注入、Heartbeat、Claim、Watchdog、告警與日／夜／跨午夜 E2E 仍由未參與建置的
Operational QA Agent 驗收。

## 依據

- RC15 已 Frozen，`ops release verify` 通過且零漂移；不得原地補入正式控制面。
- RC15 獨立 QA Decision 為 `unknown／failed_closed`，正式 Automation Runtime Identity 未驗證。
- RC15 Definition 明定正式控制面須在 Release draft 階段建立，但 RC15 在凍結前未建立。
- 當時 `tools/REGISTRY.yaml` 沒有 RC15 正式 Automation 條目，只有 Candidate Definition；
  Definition、TOML 或離線測試都不能冒充正式 Runtime。
- 本輪完整工具目錄仍無 `automation_update`，因此 RC16 只能先準備 source 與 draft，不能建立、執行或
  啟用 Automation。

## 不變邊界

- 使用者已批准建立未啟用、零交易 Operational QA Automation；本決定不擴張該範圍。
- `desired_status: PAUSED`；Market、Portfolio、Risk、Broker、Simulation、Watchdog、Canary、
  Paper 新風險與 Live 權限全部為零。
- required Sessions 維持日盤、夜盤與跨午夜；Task Context 的日盤範圍不得縮減平台驗收範圍。
- 受保護、quarantine、unsafe、raw-token 或 non-qualifying Evidence 原文不得讀取或提交。
- `automation_update` 未掛載時維持 `handler_unavailable_failed_closed`，不得直接建立 TOML，也不得要求
  使用者代做。

## 影響掃描

初掃：
`workspace/decision-impact-scans/rc16-draft-before-control-plane-20260801-initial.yaml`，SHA-256
`dd3deee2cce10fd923de9026025f7a4264fb456064b4293fe38405c43e63a2e7`。

目前未完成項目是 RC16 Preflight、完整 Manifest／draft Release，以及正式 handler 恢復後的 PAUSED
控制面建立。完成同步並固定點重掃前，本決定維持 `approved_pending_propagation`，不得 Freeze、
Canary 或恢復任何新風險。
