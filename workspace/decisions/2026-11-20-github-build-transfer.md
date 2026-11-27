---
decision_schema_version: 1
decision_id: github-build-transfer-20261120
date: 2026-11-20
owner: Repository Owner
status: approved
decision_source: On 2026-11-20 11:17 Taipei the Owner chose "只加搬映像（建議）" on the project decision card "要讓 GitHub 那條路多一項「搬新版映像」的權限嗎？", after asking at 10:56 "為什麼還是需要我連AWS?" when the 11/20 release waited on a connector login. The card said the role may only upload and download in the folder that holds new builds, may not delete files or change host settings, and that the Agent applies the role update with the connector after one last login.
amends: github-host-command-20261106
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 換版搬映像改由 GitHub Actions 簽網址，不再依賴 AWS MCP 連接器

## 問題

`2026-11-06-github-host-command.md` 之後，例行主機指令都走 `host-command.yml`。換版仍有兩步要連接器：研究機 `build-paper <commit>:<request>` 上傳映像與控制包，和 Paper 主機 `import-release <commit>:<request>` 下載它們。兩者的請求都要 S3 預簽網址，而網址只有連接器能簽，所以每次換新程式都要 Owner 重連 IAM Identity Center（11/20 那次就卡在這裡）。

## Owner 決定（2026-11-20）

1. `host-command.yml` 新增兩個動作，輸入不帶網址，由 job 用自己換到的角色身分簽網址，再照原本的格式送原本的 Document 動作：
   - `research` / `build-paper-upload <40 字元 commit>`：簽兩個 PUT 網址，送 `build-paper <commit>:<request>`。先照舊用 `build-paper <commit>` 建好（建置比網址效期長）。
   - `paper` / `import-release-from-build <commit>/<image id>/<image sha256>/<bundle sha256>`：簽兩個 GET 網址，送 `import-release <commit>:<request>`。四個值就是 `build-paper` 回傳的 `image_id`、`image_sha256`、`bundle_sha256`。
   兩台主機的核對（網址只能是專案 bucket 的 `transfers/paper/builds/<commit12>/` 下那兩個檔、commit 要在 `origin/main`、sha256 與映像 ID）完全不變，Document 也不變。
2. 角色 `ai-quant-lab-github-host-command` 加一條：`s3:PutObject`、`s3:GetObject`，只限 `arn:aws:s3:::<ArtifactBucketName>/transfers/paper/builds/*/runtime-image.tar.gz` 與 `…/host-control.tar.gz` 兩種檔名。不能列目錄、不能刪、不能碰 bucket 其他路徑；permissions boundary 不變，四條底線照舊。
3. 網址帶角色的一小時身分，job 把它遮罩（`::add-mask::`），只送進 SSM 參數，不印在 log 或 summary。網址效期 3,000 秒，也不會比角色身分長。
4. 主機範本與指令單的 CloudFormation 更新（更新指令單）**不**交給 GitHub，照舊用連接器：那能改主機與 IAM，範圍大很多，而且一個月才一兩次。
5. `.claude/rules/deploy-ci.md` 對 `host-command.yml` 的描述加上「簽這兩個搬檔網址」。

## 生效需要

1. 合併帶本檔的 PR（工作流程與範本修改）。
2. 用新範本更新 stack `ai-quant-lab-github-host-command`：Owner 在卡片上選的選項已說明由 Agent 在 Owner 重連後用連接器更新。先建 change set，內容只能是 `HostCommandRole` 的 Modify（inline policy 多 `PaperBuildTransfers`）。

## 驗證

更新後下一次換版：`build-paper-upload` 回 `"status":"uploaded"`，`import-release-from-build` 回 `agent-build.json` 的內容；兩次的身分都是 `assumed-role/ai-quant-lab-github-host-command/…`。負面：IAM 政策模擬 `s3:GetObject` 於 bucket 其他前綴、`s3:DeleteObject`、`s3:ListBucket` 應為拒絕。結果記在本檔。

## 已知風險

- bucket 若有限制角色的 bucket policy 或改用 KMS 加密，上傳或下載會被拒；那時照舊改用連接器，並記錄原因（目前連接器與這個角色共用同一個 boundary，而 boundary 不准直接用 KMS，所以預期是 SSE-S3）。
- 角色不能刪檔，所以換版後清 `transfers/paper/builds/<commit12>/` 仍要連接器或 bucket 的 lifecycle 規則（不影響換版）。
- 有這個角色身分的人在一小時內可以覆寫這兩種檔案；Paper 主機匯入時照舊核對 sha256 與映像 ID，被換掉的檔案過不了核對。

## 狀態

- 2026-11-20：核准（上面的卡片）。
- 2026-11-20：PR #310 於 11:5x（台北時間）合併（merge commit `61283fa`）。
- 2026-11-20：生效。連接器當時已登入（`hauwei-admin`，AdministratorAccess），Agent 照卡片的說明以 `main` `61283fa` 的範本更新 stack `ai-quant-lab-github-host-command`：change set `build-transfer-20261120` 只有 `HostCommandRole` 的 Modify（Policies，不重建），新參數 `ArtifactBucketName` 用預設值、其他參數沿用原值，執行後 `UPDATE_COMPLETE`。

## 驗證結果（2026-11-20）

- IAM 政策模擬：`s3:PutObject` `transfers/paper/builds/<commit12>/runtime-image.tar.gz`、`s3:GetObject` `…/host-control.tar.gz` 為 `allowed`；同前綴的 `dashboard-image.tar.gz`、`development/` 下的物件、`s3:DeleteObject`、`s3:ListBucket` 都是 `implicitDeny`。
- bucket 沒有 bucket policy，預設加密 SSE-S3（AES256），所以「已知風險」第一點不成立。
- 真的以這個角色搬一次檔：`not_observed`，等下一次換版。

## 驗證結果（2026-11-26～27，第一次真的以這個角色搬檔）

- 2026-11-26 16:43（台北時間，host-command run 45785603552）：`build-paper-upload af24ecd53edc…` 由這個角色簽名，研究機回 `"status":"uploaded"`（image_sha256 `9307a89a…`、bundle `cc9f9164…`）。
- 2026-11-26 16:45（run 45785873653）：`import-release-from-build` 回 `"status":"imported"`（映像 ID `sha256:faf20578…`、config digest `sha256:bcc3d163…`、`paper_changed: false`），匯入 35 秒，順手清掉 1 個舊版。
- 2026-11-27 14:30～14:34（run 45952234550）：`upgrade-paired` 換上 `paper-aws-20261127-botexit-af24ecd5`（`paper_upgrade_applied`），這次換版從建版到上主機都沒有用連接器。上面「真的以這個角色搬一次檔」改為已觀察到。
- 仍要連接器的只剩清 `transfers/paper/builds/af24ecd53edc/`（角色不能刪檔，見「已知風險」第二點）。
