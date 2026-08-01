---
decision_schema_version: 1
decision_id: rc18-clean-release-after-rc17-failed-closed-20260802
created_at: "2026-08-02T04:14:09.7262451+08:00"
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

# RC18 以鎖定 Tool bytes 重建乾淨離線 Release 候選

## 決定

`tmf-paper-rc-20260802-17` draft 因舊 Tool／Trace Binding 不可安全 amendment，固定為
`failed_closed`，不得修改、重用或冒充已修復 Release。建立全新
`tmf-paper-rc-20260802-18`（`2.10.0-rc18`），只使用兩個獨立 reviewer 已通過且完整回歸
`178/178` 的鎖定 Ops／Report bytes，重新產生 Contract、Prompt、Definition、Candidate Bundle、
Regression Inventory、32 個 Scenario、fresh Builder Preflight 與 Report Offline Preflight。

RC18 正式 Automation ID 為 `ai-quant-lab-rc18-qa-runtime`。本輪僅建立未啟用、零交易權限的
版本化候選，正式控制面 creation 狀態維持 `pending exact human approval`；Builder 禁止建立、
修改、啟用或執行正式 Automation，也禁止直接建立或修改 `automation.toml`。

## 依據

- RC17 的 draft 狀態不授權以 amendment 換入實質不同的 Tool／Trace bytes；若繼續沿用將使
  Release identity 與實際驗證來源混鏈。
- Report 已修復 schema 2 release-scoped Audit 相容性；Ops 與 Report 對受治理文件的 schema
  version 皆要求 exact integer type，拒絕 YAML bool／float 冒充整數版本。
- Source lock 後完整回歸為 Ops `70/70`、Report `102/102`、Operational Cycle E2E `6/6`，
  合計 `178/178`；兩個獨立 reviewer 均未發現剩餘 exact-type finding。
- 離線測試只證明 `offline_verified` 候選，不代表正式 Scheduler、Runtime、Paper 或 Live 已可靠。

## 不變邊界

- required Sessions 維持日盤、夜盤與跨午夜；Operational Ready 仍需三個完整真實市場週期。
- Market 投資分析、Portfolio、Risk、Broker、Simulation、Canary、Watchdog、Paper 新風險與 Live
  全部關閉；本決定不授予投資、交易、資金或執行權限。
- 正式 Automation 的每日 23:55 Asia/Taipei、Project、cwd、模型、推理強度、通知、sandbox、
  Windows sandbox 與 approval policy 均仍須精確人類批准，建立時只能為 `PAUSED`。
- Builder 與獨立 Operational QA 必須身分分離；QA 未通過時 Automation 維持 `PAUSED`。
- 受保護、quarantine、unsafe、raw-token 或 non-qualifying Evidence 原文不得讀取、複製、修改、
  刪除或作為 RC18 證據；後續 Audit 與 QA 僅可使用 qualified native trace 或安全索引。
- 工作樹既有 Runtime／QA Artifact 不得整批 stage、刪除、reset 或改寫，只能處理 RC18 明確範圍。

## 影響掃描

初掃：`workspace/decision-impact-scans/rc18-clean-release-after-rc17-failed-closed-20260802-initial.yaml`，
SHA-256 `33c121aa7382bd38c5b901d4ab5adf46e12f004691758a2124dc3c56cdcfe917`，目前
`unresolved_items: 8`。在完成同步後的固定點重掃為零、fresh Builder／Report Offline Preflight、
Secret Scan、release-scoped Audit 與版本控制同步全部通過前，本決定維持
`approved_pending_propagation`，不得 Freeze、建立或啟用正式 Automation、Canary、Watchdog、
Paper 新風險或 Live。
