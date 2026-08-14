---
decision_schema_version: 1
decision_id: cloud-only-automatic-runtime-20260814
created_at: 2026-08-14T12:00:00+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: platform_runtime_formal_deployment
decision_source: 使用者在本 Task 逐項確認「不保留、全部搬走、完全自動」並指示開始
authority_effect: deployment_transport_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Cloud-only Automatic Runtime

## Human Decision

使用者批准以 GitHub、Codex Cloud 與 AWS 完全取代本機 Runtime 控制與 Windows 原生路徑：

1. 本機電腦關機時，建置、測試、資料同步、狀態查詢、部署、Shioaji 唯讀驗證、回復與告警仍可運作。
2. 不保留 Windows Service、ProgramData、Windows Credential Manager、本機 AWS SSO 控制腳本或相容副本。
3. `main` 更新後完全自動建置 Linux ARM64 exact digest、掃描、驗證並發布至 AWS Operational Runtime。
4. 新版本失敗時自動切回前一個已知 digest；回復也失敗時停止 Operational 與 Host Broker、留下 Reconciliation Gate 並透過 AWS 告警。
5. 專案必要的 AGENTS、Skills、Agents、Rules、Workflows 與有效 Context 必須存在 Repository；Runtime 秘密、資料、SQLite 與營運狀態存在 AWS。個人 Codex Memory 不作為專案唯一事實來源。

## Safety Boundary

- 自動發布只改變 Runtime Image，不授予投資決策、Risk、Broker、Execution、Paper 或 Live 權限。
- 每個容器固定宣告 `transaction_authority=false`、`live_effect=none`；正式交易權限仍須獨立的人類批准、有效 Task Context、Risk Authorization 與既有 fail-closed 機制。
- GitHub 只以 OIDC 使用短期 AWS 憑證，Role 只可呼叫固定 SSM Document；不得執行任意 Shell 或建立長期 Access Key。
- Shioaji 發布驗證維持 production read-only、無 CA、無下單、無交易訂閱。
- ECR ARM64 child image 的 Critical 或 High finding 非零時停止發布。

## Bounded Impact Scan

- Deployment：Development 人工 SSO 與 Operational 人工 digest 流程改為單一自動 release 流程。
- Recovery：Operational 人工 rollback 改為同一次 release 內自動回復；回復不確定時以停止交易優先。
- Operations：status、logs、data sync、Tool 與 export 改由 GitHub workflow 呼叫固定 SSM Document。
- Windows：移除 Windows SCM、Credential Store、Service Runtime、部署器、測試、文件與 Image binary。
- Context：兩個 AI Quant Lab 專案專用全域 Skill 移入 `.agents/skills`；本機 Memory 與一般全域設定不複製。
- Secret、Risk、Paper、Live：Secret 仍只在 AWS；現有交易安全邊界不放寬，Paper／Live 不因 Image 發布而啟用。

## One-time Bootstrap

現有 AWS Stack 的 GitHub Role 無權修改自身 IAM。第一次切換必須由既有 AWS 管理身分更新 CloudFormation Stack 與 GitHub Environment variables；完成後日常發布與操作不再依賴本機。這是一次性的權限建立，不是長期本機 Runtime 依賴。
