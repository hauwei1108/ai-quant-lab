---
decision_schema_version: 1
decision_id: bounded-codex-development-aws-access-20260824
supersedes: on-demand-cloud-deployment-20260820
created_at: 2026-08-24T12:04:06+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: cloud_deployment_transport_and_codex_development_identity
decision_source: 使用者在私人 Owner Thread 完成逐題 grill-me，明確要求 Codex 跨任務開發不再依賴互動式 SSO
runtime_release_trigger: explicit_dispatch
infrastructure_deployment: bounded_codex_long_term_access_or_short_lived_sso
codex_development_credential: approved_bounded_long_term_access_key
credential_storage: windows_dpapi_credential_process
authority_effect: bounded_cloud_development_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Bounded Codex Development AWS Access

## Human Decision

Repository Owner 決定讓 Codex 的一般 AI Quant Lab 雲端開發不再每次依賴手機完成 AWS SSO：

1. 建立唯一專用 IAM User `ai-quant-lab-codex-development` 與一把長期 Access Key。
2. Key 只以 Windows 目前使用者的 DPAPI 保護，透過 AWS CLI profile `ai-quant-lab-codex-development` 的 `credential_process` 在程序記憶體中取用；不得寫入 AWS shared credentials 明文檔、環境變數、命令列、Repository、聊天、log、Memory 或 Runtime。
3. 專用身分只能操作 `ai-quant-lab` 指定 Stack 的 change set、Runtime ECR、Development／transfer S3 prefix、CloudWatch／Runtime log 唯讀及 log retention。
4. CloudFormation 仍先建立並檢查 change set，再明確執行。底層 AWS 權限逐項驗證；超出開發白名單的變更 fail closed。
5. GitHub Runtime 發布仍為明確 dispatch、OIDC 短期身分與 exact digest；一般 push 不發布。
6. 高權限基礎設施工作仍可使用 `ai-quant-lab` 短期 SSO，但不得為了方便擴張專用 Key。

## Hard Boundary

專用長期 Key 無論任何理由都不得：

- 讀取 Secrets Manager Secret 值、SSM Parameter 值或執行 KMS decrypt。
- 建立、修改或刪除 IAM 身分、Policy、Role、Password、Access Key 或其他永久入口。
- Assume Role、取得 Federation Token、操作 AWS Organizations 或 Account 管理。
- 呼叫 SSM SendCommand／StartSession、任意 Shell、Broker、Risk、Execution、Paper 或 Live 控制。
- 刪除主 Stack、修改 Stack Policy／Termination Protection、把 S3／ECR Policy 改成外部可存取。
- 讓 Runtime、GitHub Actions、Codex decision container 或交易程序取得這把 Key。

最不能接受的失敗是 Key 外洩後取得秘密、建立後門、控制整個 AWS 帳號或觸發 Paper／Live／交易。這些使用 explicit deny 與 permissions boundary fail closed；寧可開發變更失敗，也不得自動擴權。開發 Artifact 或 Runtime ECR 被破壞屬可重建故障，不授予擴權理由。

## Credential Lifecycle

- Access Key 不由 CloudFormation 建立或輸出；CloudFormation 只建立專用 User、同一份 grant／permissions boundary 與非秘密識別資訊。
- Agent 以短期 Owner SSO 建立第一把 Key，直接在記憶體中寫入 Windows Credential Manager／DPAPI，成功後不回顯 Secret。
- DPAPI 寫入或驗證失敗時，立即停用並刪除新 Key。
- 定期用 IAM access-last-used 檢查；不再需要、疑似外洩、Windows 使用者遺失或邊界驗證失敗時立即撤銷。輪替採先建立新 Key、驗證、切換，再刪除舊 Key；同時最多一把 Active。

## Bounded Impact Scan

- 權限：新增一個無 Console Password 的專用 IAM User；permissions boundary 與 attached policy 為同一份版本化契約，不能自行修改自身或建立其他憑證。
- Secret：Runtime Secret、OpenAI key、Shioaji、FinMind、SQLite 與 AWS credential 隔離不變；專用 Key 只能存在 Windows DPAPI 與短暫程序記憶體。
- Runtime／Broker：沒有 SSM SendCommand、StartSession、Broker Socket、Risk、Execution、Paper 或 Live 能力；`transaction_authority=false`、`live_effect=none` 不變。
- Deployment：Source push 不發布；Runtime release 保持 GitHub OIDC。專用 Key 的 CloudFormation change set 只能在底層白名單允許時成功。
- Recovery：Key 可由 Owner 的短期 SSO 管理員身分立即停用／刪除；Access Stack 不保存 Secret，可獨立檢查與更新。

## Completion Contract

只有以下全部成立才算完成：Repository 契約、測試與 access template 已 commit／push；Access Stack change set 已檢查並成功執行；Key 已以 DPAPI 保存；`aws sts get-caller-identity` 能以專用 profile 成功；允許的 CloudFormation／ECR／S3／observability 行為可用；Secret、IAM credential、AssumeRole、SSM remote control 與 Paper／Live 路徑均為 explicit deny。這項完成不代表部署、Paper、Live、Risk、Broker 或 Execution 已批准。
