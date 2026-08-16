# AWS Cloud Runtime

AI Quant Lab 以 GitHub、Codex Cloud 與 AWS 作為唯一正式開發及 Runtime 路徑。本機電腦關機不影響建置、測試、資料同步、狀態查詢、發布、回復與告警。

## 架構

- `ap-east-2` 單一 ARM Linux EC2；Operational Container 常駐，Development Container 按需啟動。
- Shioaji 只在同機 Linux Host Broker Gateway 執行，Container 經 Unix Socket 呼叫。
- SQLite 與工作資料位於保留的加密 EBS；交換資料使用 S3；映像使用 ECR immutable exact digest。
- EC2 不開 inbound、不設 SSH Key；GitHub Actions 只以 OIDC 短期身分呼叫固定 SSM Document。
- CloudWatch 與 SNS 負責健康監控和告警。Repository 不含秘密、Runtime DB、log 或逐次 Evidence。

## 自動發布

`.github/workflows/cloud-runtime.yml` 在 `main` 更新後：

1. 建置並推送 `linux/arm64` exact digest。
2. 找出 ARM64 child digest；Critical 或 High 漏洞非零就停止。
3. 在 AWS 以固定 Shioaji read-only 契約驗證候選，不啟用 CA、交易訂閱或委託。
4. 啟動隔離的 Development Container 並驗證健康。
5. 發布 Operational Container 與同 digest Host Gateway。
6. 新版失敗時自動回復前一個 exact digest；回復也失敗時移除 Operational Container、停止 Host Broker、建立 Reconciliation Gate 並發 SNS 告警。

每個 Runtime Container 固定帶入 `AIQL_TRANSACTION_AUTHORITY=false` 與 `AIQL_LIVE_EFFECT=none`。Image 發布不是 Paper／Live、Risk 或 Broker 授權。

## 雲端操作

`.github/workflows/cloud-operations.yml` 提供固定選項：

- `status`：回報 Host Broker、Operational／Development Container，以及三個 Agent Paper timer 的 `load_state`、`unit_file_state`、`active_state` 與 `safe_paused`。只有 `disabled` 加 `inactive` 才視為安全暫停；缺失或讀取失敗回報 `unknown`。
- `logs`
- `sync-data`
- `run-tool`
- `run-host-tool`
- `upload-artifact`

Workflow 只能呼叫 `CloudOperationsDocument` 的白名單分支，不能傳任意 Shell。Tool request 仍由 Go Tool 邊界與活動 Context 驗證；Broker Tool 仍是唯一券商出口。

## GitHub Environment variables

第一次 CloudFormation 更新後設定：

- `runtime-release`: `AWS_DEPLOY_ROLE_ARN`、`AWS_REGION`、`AWS_ECR_REPOSITORY_URI`、`AWS_INSTANCE_ID`、`AWS_RELEASE_DOCUMENT_NAME`
- `cloud-operations`: `AWS_OPERATIONS_ROLE_ARN`、`AWS_REGION`、`AWS_INSTANCE_ID`、`AWS_OPERATIONS_DOCUMENT_NAME`
- `paper`: 保留既有 Paper Decision OIDC variables
- `infrastructure-plan`: `AWS_INFRASTRUCTURE_PLAN_ROLE_ARN`、`AWS_INFRASTRUCTURE_PREVIEW_FUNCTION`、`AWS_REGION`、`AWS_CLOUDFORMATION_STACK_NAME`、`AWS_ARTIFACT_BUCKET`
- `infrastructure-release`: `AWS_INFRASTRUCTURE_APPLY_ROLE_ARN`、`AWS_INFRASTRUCTURE_APPLY_FUNCTION`、`AWS_INFRASTRUCTURE_STATUS_FUNCTION`、`AWS_REGION`、`AWS_CLOUDFORMATION_STACK_NAME`、`AWS_ARTIFACT_BUCKET`

不得設定 `AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。

## 自動安全基礎設施變更

`.github/workflows/infrastructure-change.yml` 在 `main` 的 `deploy/aws/template.yaml` 更新後自動執行：

1. `infrastructure-plan` 以 OIDC 上傳加密且有版本號的 exact template；GitHub Role 本身沒有 CloudFormation 權限，只能呼叫 AWS 內固定的 Preview Broker 建立 property-level 變更集。沒有變更時正常結束，不部署。
2. 一般資源的新增與不需替換的原地修改可以進入自動通道；修改中的既有資源必須先證明 drift 為 `IN_SYNC`。
3. 刪除、替換、未知資源、缺少 property-level 細節、IAM、KMS、Secret、SSM Host Command、資源 Policy、Security Group，以及 EC2 的 Image／UserData／Instance Role 變更一律停止，標記 `manual_approval_required`。
4. Preview Broker 先把 digest、exact template SHA、分類與 AWS 時間寫入 GitHub 無權偽造的加密 preview record。自動套用前，AWS Apply Broker 非同步處理同一個 deterministic operation identity：讀取該 record 與 exact S3 object version、核對 SHA-256、收齊 CloudFormation 所有分頁、重新建立與分類變更集；完整差異雜湊必須和兩小時內的 AWS preview 一致，且修改資源再次通過 drift 才執行。執行前必須先把 `cleanup_pending` 寫入 AWS、刪除 exact template，再把清理完成寫回；任何一步中斷都會先重做清理，不能提前執行。獨立唯讀 Status Broker 從加密的 durable operation state 追蹤結果；`accepted`、`ready_to_execute`、`execution_requested` 或 `execution_unknown` 會以同一 client token 接續。重試全部用完時，加密 DLQ 的專用 consumer 會先把失敗寫回同一 operation，再直接向既有 SNS 告警主題發布通知；所有終止結果都統一回報 `async_retries_exhausted`，原始狀況留在 `prior_state`。CloudWatch Queue Alarm 另外監控 consumer 卡住造成的 backlog，因此不能靜默、混淆或誤報成功。
5. `infrastructure-release` OIDC Role 只有上傳 exact template 與呼叫 exact Apply Broker 的權限；沒有 CloudFormation、一般 AWS 服務、`iam:PassRole` 或修改 Broker 的權限。只有 AWS 內受保護且由 Lambda Service 使用的 Broker Role 能執行 safe change set 與必要 rollback，而且一般服務動作必須由 CloudFormation 呼叫。
6. Property-level Before／After 內容保留為七天 GitHub artifact。人工 `workflow_dispatch` 只做預覽，不會套用。

`infrastructure-plan` 與 `infrastructure-release` GitHub Environment 都限制只能從 `main` 使用。敏感、刪除或替換變更必須改走另行核准的 AWS 管理路徑；自動通道不授予 Paper、Broker、Risk、Execution 或 Live 權限。

## 一次性切換

GitHub Role 無權擴張自己的 IAM。第一次切換必須由既有 AWS 管理身分分兩階段完成：

1. 從主堆疊輸出取得 `AlertTopicArn`，以該值和 `BrokerDeploymentPhase=bootstrap` 更新 `deploy/aws/infrastructure-change-template.yaml`，只先建立不設到期日、啟用版本控制且 Retain 的專用 Broker Code Bucket；此時 GitHub 沒有 Broker invoke 權限。
2. 必須執行 `python deploy/aws/build_infrastructure_change_broker.py --output <temporary-path>/broker.zip`，產生固定只含 classifier 與 Broker 的 deterministic package；核對 SHA-256 後上傳到專用 Bucket 的 `cloudformation/infrastructure-broker/<exact-commit>/broker.zip`，取得 exact `VersionId`，再以 `BrokerDeploymentPhase=active`、exact key 與 version 更新同一控制堆疊。

完成後把控制堆疊輸出的 `AWS_INFRASTRUCTURE_PREVIEW_FUNCTION`、`AWS_INFRASTRUCTURE_APPLY_FUNCTION`、`AWS_INFRASTRUCTURE_STATUS_FUNCTION` 設到對應 GitHub Environment。控制堆疊還會建立專用失敗 consumer 與 SQS 可見訊息 Alarm；consumer 的直接通知與 backlog Alarm 都必須綁定上述 `AlertTopicArn`。專用 Code Bucket 沒有 lifecycle expiration；不得改用主 Artifact Bucket，因其 current／noncurrent objects 會自動到期。切換時要確認主 stack 的 `RoleARN=null`，並在確認無引用後移除舊 retained `AssociationChangeServiceRole`。日常安全變更不再使用本機 AWS CLI 或本機 SSO；敏感、刪除、替換或新增服務範圍仍需另行批准與管理身分。

Secrets Manager 的三個值與 SNS Email confirmation 仍由本人管理；不要把秘密貼進聊天、Repository 或 Workflow input。

## Recovery

- 一般程式發布由同一次 AWS release 自動回復。
- Recovery Gate 存在時，Operational 不得重啟；先完成 Broker Status／Reconcile，再由明確的人類批准清除 Gate。
- EBS／Snapshot 災難回復仍是高風險基礎設施操作，不由一般 Image workflow 自動執行；操作後 Operational 保持停止直到 Reconciliation 完成。
- Watchdog 每五分鐘檢查 Container、Host Broker 與 Unix Socket；不健康時自動重建同一 exact digest，失敗則 CloudWatch Alarm。

## 專案 Context

Codex Cloud 需要的 AGENTS、Skills、Agents、Rules、Workflows、CLI 契約與有效 Context 都在 Repository。秘密、資料、SQLite 與營運狀態在 AWS。個人 Codex Memory 與全域設定不會自動同步，也不得作為專案唯一事實來源。
