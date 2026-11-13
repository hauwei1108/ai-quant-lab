---
decision_schema_version: 1
decision_id: github-host-command-20261106
date: 2026-11-06
owner: Repository Owner
status: proposed
decision_source: On 2026-11-06 14:32 Taipei the Owner wrote in the project "必須把程式運行跟AWS權限解藕 AWS對我來說只是sever而已 不該影響到要他的權限程式才能正常運行", after the daily check was blocked again by the expired AWS MCP connector login. Merging the pull request that carries this file is the approval.
supersedes_in_part: aws-access-and-infrastructure-automation-20261018
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 例行主機指令改由 GitHub Actions 送出，不再依賴 AWS MCP 連接器

## 問題

Paper 本身在主機上自己跑（進出場、每分鐘風控、收尾、看門狗都是主機 systemd 排程），不依賴任何 AWS 登入。依賴的是 Agent 這一層：查狀態、每日判斷檢查、換版，以及 Paper 自動上鎖後的解鎖，全部經 claude.ai 的 AWS MCP 連接器送 SSM 指令。該連接器的互動式登入最長 12 小時（AWS Sign-In 的 refresh token 上限；非互動式登入需要 SigV4 金鑰，claude.ai 不支援），過期後 Owner 要在電腦前重連，期間 Agent 對主機完全無法操作，上鎖也沒人解。

## Owner 決定（2026-11-06）

1. 新增 GitHub Actions workflow `.github/workflows/host-command.yml`：`workflow_dispatch` 輸入主機（`paper`／`research`／`crypto`）、`action`、`argument`，由 GitHub 向 AWS 以 OIDC 換一小時的短期身分，對該主機送現有的固定動作 Document（`ai-quant-lab-agent-paper-ops`、`ai-quant-lab-research`、`CQL-Research`），等待並把 `GetCommandInvocation` 的輸出寫進 job log 與 step summary。另有 `research` 的 `start-instance`，啟動閒置自動關機的研究機。
2. 新增 IAM Role `ai-quant-lab-github-host-command`（範本 `deploy/aws-access/github-host-command-role.yaml`，獨立 stack `ai-quant-lab-github-host-command`）。Trust 綁定本 repo 的 `repository_id`、Owner 的 `repository_owner_id` 與 `actor_id`、`refs/heads/main`、environment `host-command`、workflow 檔 `host-command.yml`。權限只有：對上述三台主機送三份 Document、讀指令結果、啟動研究機；permissions boundary 與連接器、開發用 IAM 使用者相同（`ai-quant-lab-codex-development-boundary`），四條底線照舊成立。不存任何 AWS 金鑰。
3. Agent 的例行主機指令**預設走這條路**；AWS MCP 連接器保留給主機範本（CloudFormation）、S3、IAM、帳單等非主機指令工作，以及 GitHub Actions 額度用完時的備援。
4. 指令單內容不變：Owner 專屬動作（`stage-live`、秘密、`bootstrap*`、`portfolio-recover` 等）仍不在任何 Document 內。`prepare-daily`、`migrate-daily`、`release`、`replay-entry`、`stop paper` 仍要 Owner 對該次動作的核准（`workspace/decisions/2026-10-30-agent-host-max-allowlist.md`）；`complete-recovery` 的條件照 `2026-10-28-agent-host-commands.md` 第 6 項。
5. 2026-10-18 決定「OIDC Role 不得取得 Paper、Live 或 Broker 控制」改為：這一個 OIDC Role 可經固定 Document 執行 Paper 主機的 Agent 清單動作；Live 與 Broker 控制照舊拿不到（`stage-live` Document 在 boundary 的 F3Live 拒絕，Document 內沒有 Broker 直接操作）。`.claude/rules/deploy-ci.md`「不得新增可取得雲端憑證或可遠端控制 Paper 主機的 workflow」加上唯一例外 `host-command.yml`。

## 生效需要 Owner

1. 合併本 PR（＝核准本決定與第 5 項的規則修改）。
2. 建立 stack `ai-quant-lab-github-host-command`（範本見上，參數預設即為現況）。Owner 可在 Console 建立，或在對話中明說由 Agent 以連接器建立；建立 IAM Role 是權限新增，Agent 不自行建立。
3. GitHub repo 的 environment `host-command` 在第一次執行時由 GitHub 自動建立，不需設定保護規則。

## 驗證

合併與建 Role 後，Agent 在連接器**未登入**的狀態下以 `host-command.yml`（`paper` / `status`）執行一次，job 應回 `Success` 且 summary 含 `status` 的 JSON；對 `research` 與 `crypto` 各跑一次 `status`。負面驗證：以同一 Role 的身分對其他 Document 或其他主機 `SendCommand` 應被拒絕（Role 內的 Deny 與 boundary 雙重）。結果記在本檔。

## 已知風險

- 每次指令約消耗 1 分鐘 GitHub Actions 額度（等待時間計入）；與 CI 共用每月 2,000 分鐘，月底額度用完時這條路會停，改回連接器。長時間動作（研究機 `build-paper`、`sync-data`）用 `wait_minutes` 控制等待，超時只是不再等，指令在主機繼續跑。
- Owner 的 GitHub 帳號成為能觸發主機指令的鑰匙之一（trust 綁 `actor_id`）；建議啟用兩步驟驗證。repo 為私人，job log 外人看不到；log 內容只有 Document 的輸出，Document 本身不印秘密。
- 多個對話同時操作同一主機時，workflow 的 concurrency group 讓同主機指令排隊，不會並行。

## 狀態

- 2026-11-06：核准。PR #257 於 2026-11-06 16:02（台北時間）合併（merge commit `4745a79`）；依本檔 `decision_source`，合併就是核准。frontmatter 的 `status` 是合併當時留下的 `proposed`；既有 Decision 不改寫，所以沒有動，狀態以本節為準。
- 2026-11-13：生效。Owner 於 2026-11-13 09:39（台北時間）在專案對話寫「角色我授權你幫我建」，符合「生效需要 Owner」第 2 項的「在對話中明說由 Agent 以連接器建立」。Agent 用連接器的管理員登入，以 `main`（`4490234`）上的範本與預設參數建立 stack `ai-quant-lab-github-host-command`：先建 change set，內容只有新增 `HostCommandRole` 一項，執行後 09:46 `CREATE_COMPLETE`。stack 內的範本與 Repo 的檔案逐字相同。

## 驗證結果（2026-11-13，時間為台北時間）

- 角色讀回：trust 的條件與範本相同；掛著 `ai-quant-lab-codex-development-boundary`；只有 inline policy `HostCommandsOnly`；`MaxSessionDuration` 3600 秒。
- 第一次實跑 `paper` / `status`（09:47，run 43347447025）失敗。角色有換到身分（CloudTrail 有這次的 `AssumeRoleWithWebIdentity`），失敗的是 assume 步驟裡同一個 shell 的身分檢查：`$GITHUB_ENV` 只對後面的步驟生效。PR #285 修正並補了測試。
- `paper` / `status`（10:11，run 43350315479，`main` `a839c6f`）：job `success`，指令 `Success`，summary 有完整的 `status` JSON（`release_id` `paper-aws-20261112-d1window-5870c39f`、`gate_present` false、0 口、tick timer active）。
- `research` / `status`（10:12，run 43350463926）：job `success`，指令 `Success`，回 `{"status":"ok",…}`。
- `crypto` / `status`：`not_observed`。`CQL-Research`（version 5）每個動作都要 40 碼的 `gitSha`，進入點程式在 crypto-quant-lab，本 Repo 看不到 `status` 會不會動到那台主機上的版本，所以沒有送。
- 送出指令的身分：兩次都是 `assumed-role/ai-quant-lab-github-host-command/host-command-<run id>`（job log 的 `get-caller-identity`，以及 CloudTrail 在這個 session 名下的 `SendCommand` 與 `GetCommandInvocation`），不是連接器的登入。job log 裡三個臨時憑證都顯示為 `***`。
- 連接器未登入時執行：`not_observed`。當時連接器是登入的（Owner 09:36 剛重連）；上一點說明這條路沒有用到它。
- 負面驗證：只做了 IAM 政策模擬（`SimulatePrincipalPolicy`）。實際以這個角色的身分送出而被拒是 `not_observed`：workflow 只會送三份 Document，Agent 也拿不到這個角色的身分。模擬結果：三組 Document 與主機 `allowed`；`AWS-RunShellScript`、帳號內的其他 Document、送到其他主機、`ssm:StartSession`、`ssm:UpdateDocument`、`ssm:GetParameter`、停止或終止 Paper 主機、`iam:CreateRole`、`sts:AssumeRole` 都是 `explicitDeny`；啟動研究機 `allowed`，啟動 Paper 主機 `implicitDeny`。
- `start-instance`：`not_observed`（研究機當時已經開著）。

已知缺點記在 issue #286：`wait_minutes` 超過約 55 分鐘時 job 會失敗而且看不到結果，修好之前不要超過 55；同一台主機同時送三個以上時，等待中的那一個會被取代，所以「已知風險」第三點的「排隊」只對一個等待中的指令成立；crypto 的 sha 檢查比 Document 寬。
