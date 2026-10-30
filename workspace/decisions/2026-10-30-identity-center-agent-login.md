---
decision_schema_version: 1
decision_id: identity-center-agent-login-20261030
date: 2026-10-30
owner: Repository Owner
status: in_effect
decision_source: On 2026-10-30 the Owner accepted in the project chat the proposal to sign the AWS MCP connector in through IAM Identity Center so the session lasts up to 90 days, and wrote in the thread "好的 然後我是要所有機器都能操作喔" (16:04 Taipei).
supersedes_in_part: aws-access-and-infrastructure-automation-20261018
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# AWS MCP 連接器改用 IAM Identity Center 登入，並涵蓋三台主機

## Owner 決定（2026-10-30）

1. claude.ai 的 AWS MCP 連接器改以 **IAM Identity Center** 登入，不再以 IAM 使用者 `ai-quant-lab-codex-development` 登入。理由：IAM 使用者的登入幾天就過期，Identity Center 的使用者互動工作階段最長可設 90 天。
2. 連接器使用的權限集（permission set）**必須**把 `deploy/aws-access/codex-development-access.yaml` 的 managed policy `ai-quant-lab-codex-development-boundary` 同時掛成授權與 permissions boundary，並附加 `ai-quant-lab-codex-development-main-stack-deny`。這維持 2026-10-18 決定「連接器只能授權權限不超過開發用憑證的身分」；四條底線對新身分同樣成立。
3. 連接器要能操作**三台主機**：Paper 主機（`i-03f68dda93a361e03`）、共用研究機（`i-00a653885562dc4aa`）、crypto-quant-lab 實盤／前測機（`i-0505322df6b72ab44`）。做法是在 IAM 邊界的 `ssm:SendCommand` 放行清單加入 crypto-quant-lab 的固定動作 Document `CQL-Research` 與實盤機。對每台主機的唯一入口仍是各自的固定動作 Document（`ai-quant-lab-agent-paper-ops`、`ai-quant-lab-research`、`CQL-Research`）；Session Manager、EC2 Instance Connect、修改 Document 與 IAM 寫入照舊拒絕。
4. IAM 使用者 `ai-quant-lab-codex-development` 與其唯一 Access Key 保留給 Owner 本機 CLI（2026-10-18 決定「開發用憑證」不變）。
5. 2026-10-18 決定的「不再使用短期 SSO」改為：Agent 的工作流程不要求 Owner 每次完成 SSO 或裝置授權；Owner 每最多 90 天在 claude.ai 重新登入一次連接器。`ai-quant-lab` profile（AdministratorAccess）原本只供 Owner 自行使用；Owner 2026-10-30 18:35（台北）改為：Agent 可經 Owner 的 Chrome 以 Identity Center 權限集 AdministratorAccess 操作 AWS 主控台（Owner 在決定卡選「完全開放管理員」）。CLAUDE.md「交易安全（不可協商）」各條照舊：不讀秘密、不碰 Live、Risk 拒絕不覆寫；主機指令仍只經 AIQuantLabAgent 連接器與固定 Document。這些限制在管理員身分下沒有 IAM 機制擋，只由 Agent 遵守。Agent 每次用完管理員工作階段即登出。

## 生效需要 Owner（Console）

- IAM Identity Center：Settings → Authentication → Session duration 設為 90 天；建立權限集（名稱建議 `AIQuantLabAgent`，附加上述兩個 customer managed policies，permissions boundary 指向 `ai-quant-lab-codex-development-boundary`，session duration 12 小時）；把它指派給 Owner 的 Identity Center 使用者在本帳號。
- CloudFormation：以本變更的範本更新 stack `ai-quant-lab-codex-development-access`（新參數 `CryptoHostInstanceId`、`CryptoResearchDocumentName` 預設即為現況）。
- claude.ai：AWS MCP 連接器重新登入，於 AWS Sign-In 選 Identity Center，帳號選本帳號、角色選該權限集。

## 驗證

切換後 `sts:GetCallerIdentity` 應回 `assumed-role/AWSReservedSSO_AIQuantLabAgent_*`，且 `ssm:SendCommand` 的 `status` 類動作在三台主機各能成功回傳；`sso:ListInstances`、`ssm:StartSession`、`iam:CreateUser` 應仍被 boundary 拒絕。2026-10-30 17:11 台北驗證完成：GetCallerIdentity 回 `assumed-role/AWSReservedSSO_AIQuantLabAgent_d7cb97af9f128ffe/hauwei-admin`；stack `ai-quant-lab-codex-development-access` 為 UPDATE_COMPLETE（boundary 政策版本 v7，Sid 已縮短，PR #215）；三台主機的 `status` 都回 Success（Paper 主機 `ai-quant-lab-agent-paper-ops`、研究機 `ai-quant-lab-research`、crypto 實盤機 `CQL-Research`）；`ssm:StartSession`、`sso:ListInstances`、`iam:CreateUser` 都被 boundary 明確拒絕。連接器登入方式：在瀏覽器先由 access portal 開啟 AIQuantLabAgent 的 Console 工作階段，再在 claude.ai 連線，AWS Sign-In 頁選「Authorize using an active session」中的該角色。

## 已知風險

- Identity Center 使用者就是 Owner 本人的管理員帳號：同一個登入也能選 AdministratorAccess。連接器只在授權時選定一個權限集；若誤選 AdministratorAccess，等於繞過四條底線，所以 Agent 每次下主機指令前先核對 GetCallerIdentity 的角色名稱含 `AIQuantLabAgent`，不符就停。
- 90 天工作階段讓外洩的 refresh token 有效更久。撤銷只能由 Owner 在 Identity Center「Users → Active sessions」結束工作階段，或在 claude.ai 中斷連接器。
- crypto-quant-lab 實盤機放著交易所 API key。`CQL-Research` 的 `forward-*`／`status` 動作能影響該專案的 dry-run bot，但 Document 不提供 shell，秘密參數 `/cql-live/*` 另有拒絕；對該專案資源的變更仍以其 repo 的規則為準。
