---
name: deploy-ai-quant-lab-cloud-runtime
description: 安全建置、掃描、驗證、部署與回復 AI Quant Lab 的 AWS Linux ARM64 Hybrid Runtime Image。用於 Shioaji／Host Broker Gateway 相依套件升級、GitHub Actions／ECR Image 發布、Development 部署、真實 Shioaji 唯讀相容性檢查、Operational exact-digest 上版、main 同步、CloudWatch 驗證與回滾；不得用此 Skill 解鎖 Paper／Live 或建立長期 AWS Access Key。
---

# Deploy AI Quant Lab Cloud Runtime

只發布不可變的 ECR digest。把建置、Development 與 Operational 分成不同權限邊界，任何不確定狀態都停止上版。

## 先讀取

從 Repository Root 工作，先讀取：

- `AGENTS.md`
- `rules/platform-development-verification-stages.md`
- `rules/decision-change-control.md`
- `rules/version-control.md`
- `workspace/decisions/2026-08-11-aws-linux-container-runtime.md`
- `workspace/decisions/2026-08-11-aws-host-native-shioaji-broker.md`
- `docs/operations/aws-cloud-runtime.md`
- `deploy/container/Dockerfile`
- `.github/workflows/cloud-runtime.yml`
- `scripts/cloud.ps1`

只在 Recovery 工作時再讀取 Recovery 直接相關實作與規則。

## 不可突破的邊界

- 使用 AWS CLI Profile `ai-quant-lab` 與 IAM Identity Center；不得建立 Root、IAM 或 GitHub 長期 Access Key。
- 保持 `transaction_authority=false`、`live_effect=none`。Image 部署不是 Paper／Live 批准。
- Development 不得取得 Shioaji Secrets；GitHub OIDC Role 不得部署 Operational 或執行任意 SSM Shell。
- Operational 只接受本人以 SSO 明確批准的完整 `ECR URI@sha256`。
- 不輸出 Secret、帳號識別、未遮蔽 Broker 回應或公網 IP。
- 不使用 `latest`、可移動 tag 或未掃描 digest；不得跳過 Critical finding。
- Broker／Market 真實驗證只能呼叫固定的 Repository Tool 契約，不得臨時直接使用 Shioaji SDK。
- Shioaji 只在同機 Host Broker Gateway 執行；Operational Container 只透過 Unix Socket 呼叫唯讀白名單。Development 不得掛載 Socket，Gateway 不得開 TCP、Shell、CA、交易訂閱或 Execution 命令。
- Host Gateway、wheelhouse、Tool 與 Container 必須來自同一 exact digest，部署與回滾不得只切換其中一側。
- 使用者批准的是特定 workflow run 產生的 index digest。後續 `main` build 即使程式內容相同，只要 digest 不同就視為新候選，不得替換已批准 digest。

## 發布流程

### 1. 固定範圍與階段

檢查工作樹、目前分支、AWS SSO、Stack、Container、Alarm 與目前／前一個 digest。保留無關變更。

凡是外部 SDK、Broker、正式部署或 Operational 狀態變更，使用 `operational_release`。外部契約改變時新增版本化 Decision 與有界影響檢查，不覆寫歷史 Decision。

### 2. 修改與本機驗證

先新增或更新相容性測試，再修改 Adapter、版本、Dockerfile、Host Gateway、控制面、文件與契約測試。至少執行：

- 受影響的 Broker／Market／Cloud 單元與契約測試。
- Host Gateway 白名單、路徑轉換、Unix Socket Client 與相關 Go 測試。
- PowerShell parse、CloudFormation validate、YAML parse 與 `git diff --check`。
- 窄範圍 Secret scan；不得讀取 Secret 值。

外部 SDK 重大版本不得只改 Dockerfile 版本號。核對官方升版指南、wheel 平台、Python ABI、登入參數、合約模型與目前 Adapter 使用面。

Shioaji `1.7+` 固定檢查：

- Broker／Market 共用 CLI envelope 的 `schema_version` 是字串 `"1"`；validator 不得用數字 `1` 比對。
- 優先使用小寫 `api.contracts`。列舉期貨使用 `api.contracts.futures(root)`，`TX → TXF`、`TMF → TMF`；只有新介面不存在時才 fallback 舊的 `api.Contracts`。
- 將 `SJ_LOG_PATH` 指向 Host `/run` 可寫路徑，避免預設 `shioaji.log` 污染 stdout 或寫入 read-only release。
- 確認 Host release directory 可被 `aiql-broker` traverse，Secret runtime directory 只允許必要群組 traverse；不得放寬 Secret file mode。

### 3. 建置 Development 候選

在可驗證批次邊界 commit 並 push。以 `.github/workflows/cloud-runtime.yml` 對該 commit 手動 dispatch 或由 `main` 觸發：

1. 確認 Workflow 使用 GitHub OIDC、固定 Action commit SHA，且 run 的 `headSha` 等於候選 commit。
2. 建置 `linux/arm64`、推送 ECR Immutable Repository，記錄 Image index digest。
3. 找出 ARM64 platform child digest；ECR 掃描以 child digest 為準，不可只查 index。
4. 確認 Workflow 只自動部署 Development exact digest。

若 workflow 尚未存在 default branch，GitHub UI 可能不提供 branch dispatch。先確認 connector／CLI／UI 都不能 dispatch，再使用受控 fallback：

1. 只在候選分支暫時把該分支加入 `push.branches`，不得修改 `main`。
2. push 明確的 trigger commit，記錄該 run 的完整 `headSha`。
3. run 結束後立即移除暫時 branch trigger、commit 並 push。
4. 合併前確認 workflow 已恢復 `main`-only。不得讓功能分支持續自動部署。

### 4. 漏洞門檻

等待 ECR scan `COMPLETE`。只要 `Critical > 0` 就停止 Operational Release。逐項判斷 High finding 是否有已知可利用面、官方修補或必要例外；未完成判斷不得宣稱安全。

記錄 Base Image digest、Shioaji 版本、Image index digest、ARM64 child digest與 finding counts。不得把舊 Image 的較高風險當作放行新 Image 的理由。

### 5. Development 驗證

驗證 Development 已部署候選 exact digest、Container 可啟動、Host wheelhouse 存在且可在 Amazon Linux Python 3.9 安裝、Runtime health 正常、SQLite fail closed／持久性未退化。Hybrid 架構下還必須確認：

- Image 與 Docker config 都綁定候選 exact index digest，platform 為 `linux/arm64`。
- Container 內 Shioaji package 不存在；Shioaji 只存在候選 Host wheelhouse／Gateway。
- 沒有 `SHIOAJI_API_KEY`／`SHIOAJI_SECRET_KEY` env、Secret mount 或 `/run/aiql-broker` mount。
- `FINMIND_TOKEN` mount 允許存在。檢查 mount destination 的精確路徑，不得因來源同在 `/run/aiql-secrets` 而誤判為 Shioaji Secret。
- 第一次 Hybrid 切換前，migration marker 應不存在。

輪詢健康狀態時，在 deadline 到達後再評估最後一次 status sample；不得因容器剛在最後一次 sample 變成 healthy 而誤報 timeout。Tool 完成後停止 Development。

### 6. 真實 Shioaji 唯讀驗證

只有使用者明確批准後，執行：

```powershell
.\scripts\cloud.ps1 validate-shioaji -ImageDigest '<ECR-URI>@sha256:<candidate-index-digest>'
```

此固定命令必須：

- 從 Secrets Manager 讀入 `/run` 暫存，不把值帶回本機、EBS、日誌或 Docker inspect。
- 從候選 exact digest 暫時安裝 Host Gateway，並使用一次性、無 CA、無委託權限的 Container 經 Unix Socket 呼叫；驗證後恢復目前 Operational digest 的 Host Gateway。
- 以明確 `production_read_only` Broker Context 驗證登入與期貨帳戶能力。
- 以明確 `production_market_data` Context 驗證合約／行情讀取。
- 固定 `subscribe_trade=false`、不啟用 CA、不呼叫下單、取消或改單。
- Shioaji Secrets 只存在 Host `/run` 暫存區，不掛載進候選 Container；只輸出版本、成功／失敗與非識別性計數，結束後刪除暫存 Context、輸出與 Container。
- 驗證 Broker 與 Market envelope 的 schema、SDK 版本、read-only 欄位、帳戶／合約非零計數；postcondition 失敗必須輸出去識別的 stage／code，不得只留下無法定位的 `jq` exit code。
- Shioaji `1.7+` 合約 probe 必須走 `api.contracts.futures("TXF")` 對應的 Market Tool Adapter，不得因 deprecated `api.Contracts` 仍可存取就視為相容。

任何登入、行情、清理或安全斷言失敗都停止上版。

### 7. Operational 人工批准與部署

向使用者回報 exact index digest、ARM64 child digest、測試、唯讀 probe、掃描結果與回滾 digest，再要求本人批准該 exact digest。未取得批准不得部署。

取得批准後執行：

```powershell
.\scripts\cloud.ps1 deploy -Environment operational -ImageDigest '<approved-ECR-URI>@sha256:<digest>'
```

驗證 Operational `running healthy`、Host Gateway active 且 Socket 為 local、兩側使用同一實際 digest、`transaction_authority=false`、`live_effect=none`、Development stopped、兩個 CloudWatch Alarm 為 `OK`，以及日誌與 Docker inspect 無 Secret。不得以此宣稱 `operational_ready`、Paper 或 Live。

Operational 驗證必須逐項比對：

- `/srv/aiql/deployments/operational.current`、Docker `.Config.Image` 與 Host Broker `current` symlink 都是批准的同一 index digest。
- Operational health JSON 為 `state=ready`、`sqlite_integrity=verified`、`transaction_authority=false`、`live_effect=none`。
- Host Broker service active 且 Unix Socket 存在；Development 不在 running。
- Container env／mount 沒有 Shioaji Secret，Runtime logs 沒有 Secret 變數名稱或值。
- 部署前 Operational 停止時 Container Alarm 可合理為 `ALARM`；記錄 `analysis_as_of`，等待 Watchdog 新 metric 後確認兩個 Alarm 都轉為 `OK`，不得用舊狀態宣稱失敗或成功。

### 8. 同步 main 與處理新 digest

使用者要求變更進入 `main` 時：

1. 重新 fetch，確認工作樹乾淨、候選分支遠端 SHA 一致，且 `origin/main` 是候選 HEAD 的 ancestor。
2. 只做 non-force fast-forward；不得覆寫 main 或混入其他工作。
3. 若不希望 `main` build 與 Operational 部署同時進行，先完成批准 digest 的 Operational 驗證，再 fast-forward `main`。
4. 監看 `main` push 觸發的 GitHub Actions。它只能部署 Development，且結束後 Development 必須 stopped。
5. 記錄 `main_sha` 與新 run。新 run 產生的 digest 即使 Runtime payload 等價，也不是原批准 digest；保留為 Development 候選，除非使用者另行批准，不得自動切換 Operational。

### 9. 回滾與失敗

部署失敗或健康度退化時停止新風險，使用已知 previous exact digest；命令必須同步還原 Host Gateway 與 Container：

```powershell
.\scripts\cloud.ps1 rollback -Environment operational -ImageDigest '<approved-previous-ECR-URI>@sha256:<digest>'
```

第一次 Hybrid migration 的舊 digest 不含 Host payload，不得降級成 Container Secrets 路徑冒充相容 rollback。只有已驗證含 Host payload 的 previous digest 才可執行上述 rollback；尚無相容 previous 時保持 fail closed／不交易並修正後重新發版。

在宣稱 rollback digest 可用前，建立一次性 Container 檢查 previous image 是否含 `/opt/aiql/host-broker` payload；只回報相容性，不輸出 ECR 帳號 URI。previous 含 Host payload 時才列為 Hybrid rollback candidate，且仍需本人批准；否則標記 `rollback_compatible=false`。

委託狀態不明時先 Status／Reconcile，絕不盲目重送。Recovery Gate 存在時不得繞過。回滾後重新驗證健康、交易權限與 Alarm。

## 完成回報

先給結論，再列：

- `status`
- `candidate_commit`
- `main_sha` 與 GitHub workflow run
- `image_index_digest` 與 `arm64_child_digest`
- `shioaji_version`
- `tests` 與真實唯讀 probe 結果
- ECR Critical／High／Medium counts
- Operational／Development 狀態與 Alarm
- `transaction_authority`／`live_effect`
- rollback digest 與 `rollback_compatible`
- blockers 與唯一必要下一步

確認工作樹乾淨、本機與遠端 SHA 一致；移除本次產生的暫存檔、export、log 與重複 Evidence。
