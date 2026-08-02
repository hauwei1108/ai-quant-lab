---
decision_schema_version: 1
decision_id: rc19-fresh-post-control-plane-evidence-release-20260802
created_at: "2026-08-02T10:45:23.0322668+08:00"
owner: Governance Release Manager Agent
status: approved_pending_propagation
impact_scan_status: in_progress
unresolved_items: 10
authority_effect: none
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# RC19 以正式控制面固定點重建全新零交易 Evidence Chain

## 決定與人類授權

使用者已明確批准建立 `tmf-paper-rc-20260802-19` 與正式 Automation
`ai-quant-lab-rc19-qa-runtime`，並批准將 RC18 Draft 退役為 failed closed。RC18 Release 已由
`ops release retire` 轉為 `retired`；RC18 Automation 必須維持 `PAUSED`、不得刪除或執行。

RC19 正式 Automation 固定為：

- 名稱：`AI Quant Lab RC19 QA Runtime 零交易驗收`
- 狀態：`PAUSED`
- 排程：每日 23:55，`Asia/Taipei`
- Project：`544ac81c-9bd2-4740-8adc-e04695f16be5`
- 工作目錄：`C:\repos\AI Quant Lab`
- Model／Reasoning：`gpt-5.6-sol`／`xhigh`
- 通知：只通知失敗執行
- 執行：本機 Project、`danger-full-access`、Windows elevated、approval never
- Handler：`ops qa runtime-smoke`
- 權限：只允許 Ops、Report 與正式 Automation 控制面的零交易 Operational QA；禁止 Market
  投資分析、Portfolio、Risk、Broker、Simulation、Canary、Watchdog、Paper 新風險與 Live。

## 修復原則

RC19 必須先完成版本化 Contract、Prompt、Definition 與 Registry，再建立正式控制面並取得
`PAUSED` 設定固定點；32 組 Builder Scenario／Trace、Builder／Report Preflight、QA Plan 與 Audit
全部只能在該正式設定固定點後，以 RC19 全新路徑產生。不得重用、覆寫或重綁 RC18 歷史 Evidence。

任何 create 後狀態不是 `PAUSED`、設定必要欄位 unknown、Trace Candidate Definition Binding 不一致、
Secret Scan／Audit／回歸失敗或 Git 固定點不完整，都必須維持 RC19 `draft` 與 Automation `PAUSED`。
只有全部離線 Gate 通過後才可 Freeze；Freeze 後也只允許一次、最多 300 秒的同身分零交易 Runtime
QA，完成後立即恢復 `PAUSED`。QA passed 仍不授予 Canary、Paper 新風險或 Live。

## 不變邊界

- Required Session 維持日盤、夜盤與跨午夜，不因 QA 排程時間縮減。
- RC18 與其 Evidence 保持不可變；RC18 Automation 不刪除、不啟用。
- 不建立或讀取 `.env`，不保存秘密、Capability／Claim Token、帳號或未去敏通知內容。
- 受保護、quarantine、unsafe、raw-token 與 non-qualifying Evidence 原文不得讀取、複製、修改、
  刪除或輸出；只可使用核准的安全索引。
- 不整批 stage、刪除、reset 或改寫工作樹中的歷史 Runtime／QA Artifact。

## 影響掃描

初始掃描：
`workspace/decision-impact-scans/rc19-fresh-post-control-plane-evidence-release-20260802-initial.yaml`，
記錄 `unresolved_items: 10`。完成全部同步後必須再掃描至零；本決定不得冒充正式設定、Preflight、
Audit、Freeze、Runtime QA、交易安全或投資驗證。
