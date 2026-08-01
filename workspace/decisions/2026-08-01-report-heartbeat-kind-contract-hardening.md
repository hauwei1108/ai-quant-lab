---
decision_schema_version: 1
decision_id: report-heartbeat-kind-contract-hardening-20260801
created_at: "2026-08-01T23:56:38.3859847+08:00"
owner: Governance Release Manager Agent
status: approved
decision_type: tool_contract_hardening
impact_scan_status: completed
unresolved_items: 0
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 收緊 Heartbeat Report CLI 的 kind 驗證契約

## 決定

`report heartbeat-automation-inspect` 與 `report heartbeat-automation-verify` 只接受
`kind=heartbeat`。任何 `cron`、空值或非字串 kind 都必須以
`heartbeat_automation_config_invalid` 拒絕，不能把非 Heartbeat Automation 冒充為
Heartbeat 的零交易觀測或正式收據驗證。

## 依據

- GitHub Issue #6 的原始 Tool Gap 明定需要支援並驗證正式 `kind=heartbeat`。
- 去敏控制面觀測已確認 Heartbeat Automation 使用 `kind: heartbeat`；沒有讀取或改寫
  Automation TOML。
- 新增拒絕測試，並完成 79 項完整 Report 回歸。

## 不變邊界

- 未改變 Operating Scope、日盤／夜盤／跨午夜範圍、Context、Policy、Registry、Prompt、模型或排程。
- 未建立、更新、啟用或執行任何 Automation；RC16 維持 frozen 與 PAUSED。
- 不授予投資、Risk、Broker、Paper 新風險、Canary 或 Live 權限。
- 未讀取、複製、改寫或提交 quarantine、unsafe、raw-token 或受保護 Trace 原文。

## 決策影響掃描

- 初掃：[report-heartbeat-kind-contract-hardening-20260801-initial.yaml](../decision-impact-scans/report-heartbeat-kind-contract-hardening-20260801-initial.yaml)，SHA-256 `bacd8833aeacb6d112485b437d55cac63b27aa0567ad28c3d49b56387b5d94cc`。
- 固定點重掃：[report-heartbeat-kind-contract-hardening-20260801-final.yaml](../decision-impact-scans/report-heartbeat-kind-contract-hardening-20260801-final.yaml)，SHA-256 `c67301027177bf159b6efa80f3d2485d5b811b9e688bd369ca80e64c49cf1d33`。
- 第二次掃描 `unresolved_items: 0`；所有 required Session 保持在原先的 Release／QA 範圍中。

## 驗證與後續 Gate

- `python tools/report/tests/test_report_cli.py`：79 項通過。
- `report tool-gaps --status unresolved` 不再列出原始 Heartbeat Tool Gap。
- Resolution：[2026-08-01-report-heartbeat-automation-verification.yaml](../tool-gaps/resolutions/2026-08-01-report-heartbeat-automation-verification.yaml)，SHA-256 `5e3ae7b37c24f03cb6702a33c9e94d1fa05dbde589675736c38e38149818269b`。

本決定只完成 #6 的來源層 Tool Gap 修復；GitHub Issue 關閉仍須新候選 Release、獨立 Operational QA、Release-scoped Audit、Secret Scan 與 GitHub／本機記錄一致。它不會消除 #2／#9 的正式 Runtime 身分收據阻塞。
