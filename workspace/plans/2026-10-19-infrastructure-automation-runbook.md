# 全自動基礎設施變更：Owner 一次性建立身分

依 `workspace/decisions/2026-10-19-infrastructure-change-set.md`，之後主 Stack 的變更都改由 GitHub Actions 執行，不必再開 Console。需要的身分只能由你建立，因為開發用憑證不能建立 IAM（底線 2）。這是最後一次 Console 操作。

## 綁定

- Template：`main:deploy/aws/infrastructure-automation.yaml`，SHA-256 `d53abfadadcfeb6b7b0570327dccaae07030ba7422dcaf62aeb44f6fb65c4d13`
- Stack：`ai-quant-lab-infrastructure-automation`（ap-east-2）
- 變更集：`infrastructure-automation-create`（類型 CREATE）。Agent 以開發用憑證從上面那份 Template 建立；只能建立，不能執行。
- 建立變更集前，Agent 會先跑一次 claim 檢查：身分還不存在，那次 run 會停在取得 AWS 身分那一步，這是預期的。Agent 從中確認 GitHub 實際送出的身分與信任條件逐項相符。

## 你的操作（約 5 分鐘）

1. AWS Console，區域選「亞太地區（台北）ap-east-2」，進 CloudFormation →「堆疊」→ `ai-quant-lab-infrastructure-automation`。狀態應該是 `REVIEW_IN_PROGRESS`。
2. 打開「變更集」分頁，點 `infrastructure-automation-create`，確認「變更」**剛好 3 列**，動作都是新增（Add）：
   - `GitHubInfrastructureRole`（`AWS::IAM::Role`）
   - `CloudFormationExecutionRole`（`AWS::IAM::Role`）
   - `DevelopmentMainStackDeny`（`AWS::IAM::ManagedPolicy`）
3. 打開「範本」分頁，用瀏覽器搜尋確認這幾段文字都在：
   - `refs/heads/main`、`infrastructure-change-set.yml@refs/heads/main`、`actor_id`（只有 main 上這個 workflow、由你的帳號觸發才能用）
   - `secretsmanager:GetSecretValue`、`ssm:SendCommand`、`stage-live-runtime`、`GitHubLivePromotionRole` 都出現在 `Effect: Deny` 的段落裡（秘密、直接控制主機與 Live 被擋）
   - `iam:PassedToService` 與 `AmazonSSMManagedInstanceCore` 出現在 `Effect: Deny` 的段落裡（Role 只能交給 EC2／DLM，不能掛 AdministratorAccess 這類 policy）

   列數、名稱或內容不同就停下來，回對話告訴 Agent，不要執行。
4. 按「執行變更集」，失敗選項用預設即可。等 Stack 變成 `CREATE_COMPLETE`（約 1 分鐘）。
5. 回對話說「身分已建立」。

不需要改 GitHub 設定：environment `infrastructure-change-set` 會在第一次執行時自動出現。分支、workflow 與帳號的限制都寫在 AWS 端的信任條件裡。

## 建立之後會變的事

- 主 Stack 的變更改走 PR → `main` → workflow。Agent 每次 dispatch，Claude Code 會先問你一次。
- 開發用憑證只能讀主 Stack 和這個新 Stack，不能再建立或執行主 Stack 的 change set。
- 待執行的 `go-host-artifact-fix-20261019` 仍可由你在 Console 執行，也可改由 workflow 安裝同一個 bundle `5b8e9e8e…`（之後 Agent 會先問你）。

## 撤銷

在 Console 刪除 `ai-quant-lab-infrastructure-automation` Stack：兩個身分與開發用憑證的新禁止會一起移除。主 Stack 已掛上的執行身分被刪除後，主 Stack 的更新會失敗，直到你處理；主機與 Paper 本身不受影響。
