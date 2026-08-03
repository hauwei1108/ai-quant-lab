# Issue Lifecycle Convergence Decision

- status: approved
- decision_type: github_issue_lifecycle_convergence
- decision_date: 2026-08-03
- authority_effect: none
- release_effect: none
- operational_effect: none
- release: `tmf-paper-rc-20260803-25`（Frozen／PAUSED／zero authority）
- commit: `c7569b505c069fe6c34e5ec5fae4fc69e4dd8b24`

## 決定

停止以歷史 RC Finding 觸發新的 RC 修復循環。GitHub Issue 只保留目前主軸的三個 canonical blocker：

- #2：正式 Runtime identity／workdir／receipt。
- #7：全域 Artifact classification 與安全提交邊界。
- #13：正式 bounded activation controller／run-now Handler。

Issue #9 為 #2 的重複項，已以 `duplicate` 關閉。#6 的狹義 Report CLI Heartbeat kind contract 已完成，已以 `completed` 關閉。#1、#3、#4、#5、#8、#11、#12 屬退役 RC 的歷史處理範圍，已留言說明並以 `not_planned` 關閉；這些關閉不宣稱正式 Runtime、Paper、Canary 或 Live 已通過。

## 邊界

RC25 Frozen Release 未被修改，未建立 RC26，未改變交易權限、Risk／Broker 權限或 Automation 狀態。正式 Handler 不可用與 Runtime identity 缺口仍由 #2／#13 保留；Artifact 全域分類缺口仍由 #7 保留。

RC25 的 offline regression、Preflight 與 Audit 只能作為目前程式與證據管線的 baseline，不能冒充 formal Runtime evidence。若未來正式 Handler 只恢復而沒有 Contract、Definition、Policy、Scope 或驗收標準變更，應沿用 RC25 Frozen Plan 重跑 QA；只有實質 binding 變更才建立新 RC。

## 證據

- GitHub Connector re-read：同步後只剩 open Issue #2、#7、#13。
- 本地同步記錄：`workspace/qa/issue-links/tmf-paper-rc-20260803-25-issue-lifecycle-triage.yaml`。
- RC25 QA Decision：`workspace/qa/decisions/operational-qa-decision-d9f1232f6ba54609726f.json`，formal Runtime 維持 `unknown`／fail-closed。
