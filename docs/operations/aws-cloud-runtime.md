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
- `infrastructure-plan`: `AWS_INFRASTRUCTURE_PLAN_ROLE_ARN`、`AWS_REGION`、`AWS_CLOUDFORMATION_STACK_NAME`、`AWS_ARTIFACT_BUCKET`
- `infrastructure-release`: `AWS_INFRASTRUCTURE_APPLY_ROLE_ARN`、`AWS_INFRASTRUCTURE_SERVICE_ROLE_ARN`、`AWS_REGION`、`AWS_CLOUDFORMATION_STACK_NAME`、`AWS_ARTIFACT_BUCKET`

不得設定 `AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。

## 受限基礎設施變更

`.github/workflows/infrastructure-change.yml` 只接受人工觸發：

1. `preview` 先確認三個允許更新的 Association drift 全部為 `IN_SYNC`，再以 OIDC 建立不帶 service role 的變更集、計算完整 property-level 差異雜湊後刪除，不部署也不把角色綁到主堆疊。
2. Property-level Before／After 內容會以保留七天的 GitHub artifact 提供人工審閱；Workflow summary 同時列出資源、動作、是否替換及 artifact SHA-256。
3. `apply` 等待 `infrastructure-release` 的人工批准；批准後再次確認同三個 Association drift 為 `IN_SYNC`，以同一 commit、run、參數重新建立帶 service role 的變更集。新的完整差異雜湊必須與已批准預覽完全相同才可執行。
4. 只允許原地更新 `HostControlAssociation`、`ShioajiValidationAssociation`、`AgentPaperHostAssociation`。新增、刪除、替換或觸及其他資源一律拒絕。
5. CloudFormation service role 也只具有三個既有 Association ID 的 Describe／List／Update 權限，因此 Workflow 檢查不是唯一安全邊界。

`infrastructure-plan` 與 `infrastructure-release` GitHub Environment 都必須限制只能從 `main` 部署；`infrastructure-release` 必須設定 required reviewer。這個通道不允許任意 CloudFormation、SSM Shell、EC2、IAM、Secret、交易或 Live 操作。

## 一次性切換

現有 GitHub Role 無權擴張自己的 IAM。第一次必須由既有 AWS 管理身分建立 `deploy/aws/infrastructure-change-template.yaml` 的獨立控制堆疊，再設定上述 GitHub Environment variables。完成後，日常受限 Association 變更、發布與操作不再使用本機 AWS CLI 或本機 SSO；超出該範圍的基礎設施變更仍需另行批准與管理身分。

Secrets Manager 的三個值與 SNS Email confirmation 仍由本人管理；不要把秘密貼進聊天、Repository 或 Workflow input。

## Recovery

- 一般程式發布由同一次 AWS release 自動回復。
- Recovery Gate 存在時，Operational 不得重啟；先完成 Broker Status／Reconcile，再由明確的人類批准清除 Gate。
- EBS／Snapshot 災難回復仍是高風險基礎設施操作，不由一般 Image workflow 自動執行；操作後 Operational 保持停止直到 Reconciliation 完成。
- Watchdog 每五分鐘檢查 Container、Host Broker 與 Unix Socket；不健康時自動重建同一 exact digest，失敗則 CloudWatch Alarm。

## 專案 Context

Codex Cloud 需要的 AGENTS、Skills、Agents、Rules、Workflows、CLI 契約與有效 Context 都在 Repository。秘密、資料、SQLite 與營運狀態在 AWS。個人 Codex Memory 與全域設定不會自動同步，也不得作為專案唯一事實來源。
