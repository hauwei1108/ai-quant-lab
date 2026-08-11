# AWS Cloud Runtime

AI Quant Lab 的雲端目標是 `ap-east-2` 單一 ARM Linux EC2。Operational Container 常駐，Development Container 平常停止；兩者使用隔離的 SQLite 與工作目錄。這是個人、成本優先的部署，不包含 Kubernetes、NAT Gateway、Load Balancer、RDS、多節點或公開管理端點。

## 安全邊界

- EC2 Security Group 沒有 inbound rule；管理命令只經 AWS Systems Manager。
- 本機 AWS CLI 使用 IAM Identity Center Profile `ai-quant-lab`，不建立長期 Access Key。
- GitHub Actions 使用 OIDC 暫時身分推送 ECR，不保存 AWS Access Key。
- Image 不含秘密。EC2 在啟動 Container 時從 Secrets Manager 讀取檔案，Entrypoint 才注入程序環境。
- Development 只可能取得 `FINMIND_TOKEN`，不掛載 Shioaji 機密；Remote Tool 也會拒絕在 Operational Environment 執行。
- EC2 強制 IMDSv2 且 hop limit 為 1，bridge Container 不能取得 Host Instance Role。
- 初始 Cloud Runtime 健康狀態固定 `transaction_authority=false`、`live_effect=none`。部署完成不等於 Paper 或 Live 已批准。

## Infrastructure

`deploy/aws/template.yaml` 在 `ap-east-2` 建立：

- 一個小型 VPC、公網 Subnet、無 inbound 的 Security Group 與固定 IPv4。
- `t4g.small` EC2、40 GB 加密 gp3 Root EBS 與每日 Snapshot（保留七份）。
- ECR Immutable Repository、暫時檔案 S3 Bucket 與 30 天清除規則。
- 三個空的 Secrets Manager Secret；值必須由使用者本人首次輸入。
- Systems Manager Instance Role、GitHub OIDC Deploy Role、CloudWatch Logs、EC2 Status Alarm與 SNS Email。

AWS Budgets 的 CloudFormation resource type 不在台北區域提供，因此 `deploy/aws/budget-template.yaml` 由同一個本機命令在 `us-east-1` 建立每月 USD 100 Budget；這仍是 IaC，不新增運算資源。

S3 Bucket、Log Group 與 Secrets 使用 Retain policy，刪除 Stack 不會默默刪除資料或秘密。

## Local Interface

所有命令從 Repository Root 執行：

```powershell
# 驗證 SSO 與 Region
.\scripts\cloud.ps1 preflight

# 建立或更新 Infrastructure；這一步開始產生 AWS 費用
.\scripts\cloud.ps1 deploy-infrastructure -AlertEmail you@example.com

# 查看兩個 Container
.\scripts\cloud.ps1 status

# 查看 Operational 日誌
.\scripts\cloud.ps1 logs -Environment operational -Lines 200

# 在 Development Container 執行 Tool
.\scripts\cloud.ps1 run-tool -Tool backtest -ToolArguments @('status')

# 將本機 Market Data 同步至 Development
.\scripts\cloud.ps1 sync-data

# 下載 Development workspace/exports 內的完整結果
.\scripts\cloud.ps1 download -RemotePath result.json -LocalPath .\result.json

# 回復前一個 exact digest
.\scripts\cloud.ps1 rollback -Environment development
```

`run-tool` 的參數會編碼成固定 JSON Request，由 Container 內的 Go Module 驗證 Tool 名稱，再以無 shell 程序呼叫既有 CLI。

## Image Release

`.github/workflows/cloud-runtime.yml` 在 `main` push 時建置 `linux/arm64` Image、推送 ECR，並以實際 digest 自動部署 Development。Operational 只能由手動 workflow dispatch 提供 `sha256:...`，不接受 `latest` 或可移動 tag。

Stack 建立後，必須把 Outputs 設成 GitHub Repository Variables：

- `AWS_DEPLOY_ROLE_ARN`
- `AWS_REGION=ap-east-2`
- `AWS_ECR_REPOSITORY_URI`
- `AWS_INSTANCE_ID`

## 本人操作

只有下列步驟需要本人完成：

1. AWS SSO／MFA 過期時完成瀏覽器登入。
2. 在 Secrets Manager 分別輸入 `FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`。不要把值貼到聊天、終端參數或 Repository。
3. 點擊 SNS 寄出的 Email confirmation link。
4. Operational Release 時人工批准 exact Image digest；第一次 Live 仍需另一個明確人類批准。

## Release Gate

正式切換前至少驗證：Container restart、SQLite persistence、事件鏈完整性、Development／Operational 隔離、Secrets 不出現在 Image／Docker inspect／日誌、SSM 操作、CloudWatch 告警、每日 Snapshot、exact-digest 回滾，以及實際 Exposure Scope 的 Runtime E2E。任何一項未完成都只影響正式發佈，不解鎖 Paper 或 Live。
