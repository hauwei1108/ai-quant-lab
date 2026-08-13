# AWS Cloud Runtime

AI Quant Lab 的雲端目標是 `ap-east-2` 單一 ARM Linux EC2。Go Runtime 保持在 Operational Container；需要 Shioaji 網路連線的唯讀 Broker／Market Tool 由同機 Host Linux 的 Broker Gateway 執行。Development Container 平常停止，且與 Operational 使用隔離的 SQLite 與工作目錄。這是個人、成本優先的部署，不包含 Kubernetes、NAT Gateway、Load Balancer、RDS、多節點或公開管理端點。

## 安全邊界

- EC2 Security Group 沒有 inbound rule；管理命令只經 AWS Systems Manager。
- 固定 Elastic IP 關聯後，CloudFormation drift 可能把 `RuntimeInstance` 的 `AssociatePublicIpAddress` 顯示為 `false → true`；這是獨立 EIP 關聯造成的已知差異，不代表開放 inbound。不要只為消除此提示重建仍掛載保留資料碟的單機。
- 本機 AWS CLI 使用 IAM Identity Center Profile `ai-quant-lab`，不建立長期 Access Key。
- GitHub Actions 使用 OIDC 暫時身分推送 ECR，不保存 AWS Access Key。
- Image 不含秘密。EC2 從 Secrets Manager 讀取 Shioaji 機密到 Host 的 `/run` 記憶體暫存區，只交給 Host Broker Gateway 的子程序；Shioaji 機密不掛載進 Container，也不寫入 Data EBS、Root EBS 或 Snapshot。
- Development 只可能取得 `FINMIND_TOKEN`，不掛載 Broker Socket 或 Shioaji 機密；Remote Development Tool 也會拒絕在 Operational Environment 執行。
- Broker Gateway 只監聽 Unix Socket，沒有 TCP port。它只接受固定 JSON 與 Broker／Market 唯讀命令白名單，不接受任意 Shell、CA、交易訂閱、下單、取消或改單。
- EC2 強制 IMDSv2 且 hop limit 為 1，bridge Container 不能取得 Host Instance Role。
- 初始 Cloud Runtime 健康狀態固定 `transaction_authority=false`、`live_effect=none`。部署完成不等於 Paper 或 Live 已批准。

## Infrastructure

`deploy/aws/template.yaml` 在 `ap-east-2` 建立：

- 一個小型 VPC、公網 Subnet、無 inbound 的 Security Group 與固定 IPv4。
- `t4g.small` EC2、加密 Root EBS，以及獨立且保留的 20 GB gp3 Data EBS；SQLite 位於 Data EBS。Host Broker Gateway 與 Container 共用這台 EC2，不新增運算資源。
- Data EBS 與 Root EBS 每日 Snapshot（保留七份）；Data EBS 不隨 EC2 刪除。
- ECR Immutable Repository 會保留 pushed Image，避免 previous exact digest 在回滾前被自動刪除；暫時檔案 S3 Bucket 則使用 30 天清除規則。
- 三個空的 Secrets Manager Secret；值必須由使用者本人首次輸入。
- Systems Manager Instance Role、GitHub OIDC Deploy Role、CloudWatch Logs、EC2 Status Alarm與 SNS Email。

AWS Budgets 的 CloudFormation resource type 不在台北區域提供，因此長期資源使用兩個受控 Stack：`ap-east-2` Runtime Stack，以及 `us-east-1` 的 Global Budget Stack。後者只建立每月 USD 100 Budget，不新增運算資源。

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

# 經 Host Gateway 執行固定唯讀 Broker／Market Tool；可用於恢復後的 Status／Reconcile
.\scripts\cloud.ps1 run-host-tool -Tool broker -ToolArguments @('health', '--format', 'json')

# 將本機 Market Data 同步至 Development
.\scripts\cloud.ps1 sync-data

# 下載 Development workspace/exports 內的完整結果
.\scripts\cloud.ps1 download -RemotePath result.json -LocalPath .\result.json

# 回復前一個 exact digest
.\scripts\cloud.ps1 rollback -Environment development

# Operational rollback 仍須本人重新提供並批准 previous 的完整 digest
.\scripts\cloud.ps1 rollback -Environment operational -ImageDigest '<ECR-URI>@sha256:<approved-previous-digest>'

# Operational 只能由本人以 SSO 明確提供已批准的完整 ECR URI@sha256 digest
.\scripts\cloud.ps1 deploy -Environment operational -ImageDigest '<ECR-URI>@sha256:<digest>'

# 由一次性候選 Container 經 Unix Socket 驗證 Host-native Shioaji 真實唯讀登入與行情；不部署 Operational
.\scripts\cloud.ps1 validate-shioaji -ImageDigest '<ECR-URI>@sha256:<digest>'
```

`run-tool` 的參數會編碼成固定 JSON Request，由 Container 內的 Go Module 驗證 Tool 名稱，再以無 shell 程序呼叫既有 CLI。

本機介面只供人工部署、恢復與唯讀診斷。每日 Paper 的決策交接不使用本機 AWS CLI，也不依賴本機 AWS SSO：Codex Agent 只呼叫 `ops paper-decision submit`，由 GitHub Actions 透過短效 OIDC 權限把不可覆寫的決策放入 S3；AWS Host 再自行下載、驗證並執行。AWS SSO 只在正式部署、回滾或啟用 Operational Release 時需要，不在每日交易路徑上。

## Agent-directed daily Paper

Agent 於交易日前 08:15 產生盤前決策，08:20 只允許一次重試；沒有合格策略、資料失敗或 Agent 失敗都維持 cash。AWS 於 08:30 消費盤前決策，11:05 消費盤中複核，13:25 由獨立安全程序強制查部位、平倉及對帳。盤中決策只能續抱、平倉或切換至另一個已合格策略，而且每天最多切換一次。

Runtime 只允許 TMF 日盤、Shioaji simulation、一口、每筆預計最大損失新台幣 4,000 元，並禁止任何 Live 效果。Agent 決策本身不具 Risk 或 Broker 權限；AWS 會重新驗證 Strategy stage、檔案雜湊、有效期限、Task Context、exact image digest 與 Operational Release。三個正式交易日連續完成盤中複核、收盤歸零及對帳，且至少有一次真實 Shioaji simulation fill 後才自動暫停。

部署只安裝 `aiql-agent-paper-session.timer`、`aiql-agent-paper-intraday.timer` 與 `aiql-agent-paper-eod.timer`，三者預設都停用。只有 exact-digest Operational Release、獨立 QA、有效 Task Context、正式 Codex Automations 與至少一個合格策略全部通過後，才能正式啟用。

## Image Release

`.github/workflows/cloud-runtime.yml` 在 `main` push 時建置 `linux/arm64` Image、推送 ECR，並以實際 digest 自動部署 Development。Image 同時攜帶 Go Runtime、Host Broker Gateway、Python 3.9 ARM64 wheelhouse 與固定 Shioaji `1.7.2`；部署程式從同一 exact digest 解出 Host payload，因此 Container 與 Gateway 一起上版、一起回滾。Shioaji 不安裝在 Container Runtime venv。OIDC Trust 同時綁定不可變的 GitHub Owner／Repository ID 與 `development` Environment；Role 只能呼叫固定的 Development SSM Document，不能執行任意 Shell，也不能部署 Operational。Operational 只接受本人透過本機 SSO 命令提供完整 `ECR URI@sha256`，不接受 `latest` 或可移動 tag。

Stack 建立後，必須把 Outputs 設成 GitHub Repository Variables：

- `AWS_DEPLOY_ROLE_ARN`
- `AWS_REGION=ap-east-2`
- `AWS_ECR_REPOSITORY_URI`
- `AWS_INSTANCE_ID`
- `AWS_DEVELOPMENT_DOCUMENT_NAME`

## Recovery

- 不直接以單次 CloudFormation Update 替換仍掛載 Data EBS 的 EC2；AWS 不會先替這種 retained attachment 安全卸載舊主機。主機本身故障時先保留 Data EBS／Snapshot，再按下述受控恢復流程處理，不宣稱自動主機替換。
- Data EBS 故障時執行 `restore-data -SnapshotId snap-... -ImageDigest '<ECR-URI>@sha256:...' -ApproveDataRestore`。命令會先建立 Host Recovery Gate、停止 Watchdog，並以共用 lock 等待既有部署結束後才停止 Container、卸載檔案系統；Gate 存在期間，除狀態、日誌與完成恢復外，所有 Host 變更都會被拒絕。接著由 CloudFormation 替換 Volume、重新掛載，並以無 Broker／無 Secrets 的一次性 Container 驗證 SQLite。恢復後 Operational 保持停止；完成 Broker Status／Reconcile 後，由本人執行 `complete-recovery -ApproveReconciliation`，確認 Watchdog 已成功啟動後才清除 Gate，Operational 仍須另行啟動。舊 Volume 只加上 `ReplacedBySnapshotRestore` 標籤，不會在尚未人工確認時自動刪除。
- `aiql-watchdog.timer` 每五分鐘同時檢查 Operational Container 與 Host Broker Gateway Unix Socket；沒有 Recovery Gate 時以同一 exact digest 重新安裝 Gateway、重新建立 Container 並從 Secrets Manager 重載秘密，仍不健康則送出 CloudWatch Alarm。Recovery Gate 存在時絕不重啟，並維持 Alarm。
- 第一次從舊 Container-only Shioaji 切到 Hybrid Gateway 前，Host 尚無相容的 previous digest；Watchdog 以 migration marker 區分舊版，不會在 Infrastructure 更新後誤停既有 Container。第一次 Hybrid 部署成功才建立 marker。之後 rollback 只接受含 Host payload 的 previous exact digest；若第一次 Hybrid 上版後才發現問題且尚無第二個 Hybrid digest，保持 fail closed／不交易，修正後重新發版，不把 Shioaji Secrets 降回 Container。

## 本人操作

只有下列步驟需要本人完成：

1. 需要人工部署、恢復或本機唯讀操作時，若 AWS SSO／MFA 過期才完成瀏覽器登入；AWS 內的健康檢查與一次性診斷 Paper 排程不依賴這個登入。
2. 在 Secrets Manager 分別輸入 `FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`。不要把值貼到聊天、終端參數或 Repository。
3. 點擊 SNS 寄出的 Email confirmation link。
4. Operational Release 時人工批准 exact Image digest；第一次 Live 仍需另一個明確人類批准。

## Release Gate

正式切換前至少驗證：ARM64 child digest 的 ECR Scan 沒有 Critical finding、Host Python 3.9 wheel 安裝、Unix Socket 白名單與路徑隔離、Shioaji 真實唯讀登入與行情、Container／Gateway restart、SQLite persistence、事件鏈完整性、Development 無 Socket／無 Shioaji Secrets、Secrets 不出現在 Image／Docker inspect／日誌、SSM 操作、CloudWatch 告警、每日 Snapshot、Container 與 Gateway 的 exact-digest 一致回滾，以及實際 Exposure Scope 的 Runtime E2E。任何一項未完成都只影響正式發佈，不解鎖 Paper 或 Live。
