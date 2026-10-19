---
name: deploy-ai-quant-lab-cloud-runtime
description: 安全建置、掃描、驗證、按需發布與失敗回復 AI Quant Lab 的 AWS Linux ARM64 Hybrid Runtime。用於 GitHub Actions／OIDC／ECR／SSM、有界 Codex 開發憑證、短期 AWS SSO、Shioaji Host Broker、CloudWatch、SNS 與 cloud-only Runtime 控制；不得用此 Skill 解鎖 Paper／Live。
---

# Deploy AI Quant Lab Cloud Runtime

本專案沒有本機 Runtime 控制或 Windows 相容路徑。Runtime 發布與操作走明確觸發的 GitHub OIDC 與固定 SSM Document；一般有界 CloudFormation 開發可使用專用 Codex development profile，高權限或超出白名單的基礎設施變更仍使用短期 AWS SSO。兩者都必須建立、檢查並執行 change set。

## 先讀取

- `AGENTS.md`
- `rules/platform-development-verification-stages.md`
- `rules/decision-change-control.md`
- `rules/version-control.md`
- `workspace/decisions/2026-08-24-bounded-codex-development-aws-access.md`
- `workspace/decisions/2026-08-11-aws-host-native-shioaji-broker.md`
- `docs/operations/aws-cloud-runtime.md`
- `deploy/aws/template.yaml`
- deploy/aws/prepare-host-control.py 與 deploy/host/install-control；修改 Host 行為時才讀 deploy/host/aiql-host／aiql-watchdog。
- `deploy/container/Dockerfile`
- `.github/workflows/cloud-runtime.yml`
- `.github/workflows/cloud-deploy.yml`
- `.github/workflows/cloud-operations.yml`

## 不可突破的邊界

- 只發布 ECR immutable exact digest，不使用 `latest` 或可移動 tag。
- GitHub 只用 OIDC 短期身分；不得設定長期 AWS Key。唯一長期例外是 Decision 批准的 `ai-quant-lab-codex-development`，它必須由 `deploy/aws/codex-development-access.yaml` 同時限制 grant 與 permissions boundary，並以 Windows Credential Manager／DPAPI 加 `credential_process` 保存。
- 專用 Codex development 身分不得讀取 Secret 值、管理 IAM／Access Key、AssumeRole、呼叫 SSM SendCommand／StartSession、操作 Paper／Live／Broker／Risk／Execution 或任意 Shell；白名單外變更 fail closed，不得臨時擴權。
- 保持 `transaction_authority=false`、`live_effect=none`。Image 發布不是 Paper／Live、Risk、Broker 或 Execution 批准。
- Development 不得取得 Shioaji Secrets 或 Broker Socket。
- Shioaji 候選驗證固定 production read-only、`subscribe_trade=false`、無 CA、無委託；只能走已登錄 Tool。
- Container、Host Gateway 與 wheelhouse 必須來自同一 exact digest。
- ARM64 child image 的 Critical 或 High finding 非零時停止發布。
- Paper Release 的已知失敗由 Go transaction 成對恢復原 image／Context；Runtime mutation、容器命令或服務終態不明時保留 pending／Recovery Gate，先證明原程序與容器世代已停止再走正式恢復，不能盲目重送或覆蓋舊版。
- Live promotion 只能經 `live-release` GitHub Environment、`main` branch policy、原始 `github.actor`、重跑的 `github.triggering_actor` 均等於 `github.repository_owner`，以及固定人工確認字串共同放行，使用目前 Paper exact digest 建立停止、零權限且不掛 Broker／Secret 的 Live skeleton；不得重建 Image 或啟動 Live。私人 Repository 方案不支援 required reviewer 時，不得刪除 Owner-only actor／triggering actor 與確認字串 Gate。

## 修改與驗證

先更新相容性測試，再修改 Workflow、CloudFormation、Host control、Dockerfile、Adapter、文件與 Decision。至少執行：

- 受影響的 Go、Python、Broker／Market／Cloud 單元與契約測試。
- CloudFormation／YAML parse、Host Shell 靜態檢查、`git diff --check`。
- 窄範圍 Secret scan；只查變數名稱與禁止格式，不讀取 Secret 值。
- 確認 Repository 不含 Windows Runtime、`scripts/cloud.ps1`、`.env`、本機資料庫、log 或 export。

## 發布流程

Dispatch 前先依 tracked diff 分類，不把分類邏輯塞進 Workflow：

- 先依 `AGENTS.md` 主線規則核對這次部署如何直接達成使用者目標。若目標是換指定策略，先確認其版本、資料、交易接線與退出規則已可實現；需要人類決定的重大差異先提出，不以報表或一般維護部署代替策略切換。
- 把必要修復整合後，先核對 Release ID、Contract、Binding 與準備建置的 Source 一致，再 dispatch 一個候選。此為現有發布前檢查，不新增核准表或 Gate。
- 失敗先讀原始結果並驗證實際活動版本與安全復原，再以可重現目標測試驗證修正。若必須做正式環境驗證，先限定待驗假設與復原方式；不得反覆換 Release ID 或部署猜測性修改。

- 先判定 `rules/experimental-paper-fast-path.md` 的有界修復條件。符合者完成受影響安全回歸、獨立檢視與最終 exact Runtime 的零交易演練後，依原批准範圍恢復 Paper；正式日盤結果於實際發生後記錄，不在進場前製造成交。

- Dashboard 使用獨立 build target 與 deployment target；純文件不部署。純研究變更只更新 Development，不替換 Paper；共享正式 Signal 實作改變仍按交易相依驗證。
- 改進 Image 的 Log／觀察性但不改變 Strategy、Risk、Broker、Execution、委託或平倉：執行 Image 建置、掃描、Development／Paper health 與目標測試，不要求完整交易日。
- 改變 Strategy、Risk、Broker、Execution、委託、停損、歸零或對帳行為：除 Runtime release 外，必須完成對應完整 Paper 流程與 Operational Release。

1. 在可驗證批次邊界 commit 並 push 候選分支；確認 CI 測試通過。
2. `.github/workflows/cloud-runtime.yml` 只建置指定 runtime|dashboard 映像（host-control 只建置 Host 程式包）、掃描 child digest，不部署。要發布時，另 dispatch `.github/workflows/cloud-deploy.yml`，明確提供已驗證 digest 與 `development|dashboard|paper` 目標；一般 push 不發布，省略目標不能預設為 Paper。
3. Development／Dashboard 只變更自己的版本與程序，失敗恢復原目標，並核對 Paper image／Context／timers／Broker 與 Live 狀態不變。它們不要求 Paper 暫停、Broker 驗證或交易週期。
4. Paper 先做隔離候選 Runtime health，之後才取得 Paper 發布鎖、執行真實 Shioaji 唯讀驗證及 Paper exact-digest health。此健康檢查不替代指定策略的完整安全驗證。Paper 發布不再替換 Development。
5. 失敗時確認 Workflow 與 SSM 實際退出碼，分辨已安全回復、仍在執行及未知終態。只有已知回復完成才宣稱舊 Paper exact digest healthy；未知時驗 Gate／pending 並使用固定恢復入口，不能只因 Workflow 結束就重送。

Image 發布結果本身不能證明 Paper 或 Live 已啟用；只有另經已授權正式控制面操作與狀態驗證，才可回報實際啟用結果。第一次 Live、提高硬風險上限或重大異常後重啟仍須本人批准。

## 雲端操作

狀態、日誌、資料同步、Development Tool、Host Tool 與 export 優先 dispatch `.github/workflows/cloud-operations.yml`。輸入必須符合固定 SSM 參數與 Tool JSON 契約；不得新增自由格式 Shell escape hatch。CloudFormation 一律使用 change set；一般白名單內開發使用 `ai-quant-lab-codex-development`，IAM、Secret、SSM remote control、Stack 保護或其他高權限變更使用短期 AWS SSO 與精確 Owner 決定。

## Owner 手機 SSO

只有現行邊界確實要求短期 Owner SSO，且既有 `ai-quant-lab` session 已失效時，才啟動裝置授權；一般開發與例行狀態查詢不得因此要求 Owner 登入。

Owner 使用手機時，Agent 必須自行啟動 AWS IAM Identity Center 的 device authorization，並在私人 Owner Thread 直接提供：

- 可點擊、已包含當次 `user_code` 的 `verificationUriComplete` 完整網址。
- 同一組 `user_code` 純文字，作為網址無法直接開啟時的備用。

不得只給 AWS Start URL、一般裝置授權首頁、要求 Owner 自己在電腦執行 CLI，或讓 Owner 尋找授權碼。網址與代碼都是當次短期 Capability；只能在目前私人 Thread 交付，不得寫入 Repository、log、報告、截圖或其他 Artifact。

非互動終端無法即時顯示 `aws sso login --use-device-code --no-browser` 輸出時，可改用 AWS 官方 SSO OIDC device authorization 取得 `verificationUriComplete`；`deviceCode`、OIDC client secret 與交換後 token 只可留在程序記憶體、stdin 或 AWS CLI 原有 SSO cache，不得建立自訂明文暫存檔。Owner 完成授權後，以 `aws sts get-caller-identity --profile ai-quant-lab --region ap-east-2` 驗證身分，再繼續原任務。

## 完成回報

第一句先說使用者主目標是否達成。原目標包含新策略或新版本時，部署成功或原 Paper 恢復只是支援步驟，必須另核對指定策略／版本與原定完成條件；不能將尚未切換、尚未啟動或未觀察的完整交易日說成已完成。若原目標僅是安全回滾或恢復服務，必要終態驗證通過即可完成，不要求再次部署。

回報 commit、workflow run、image index／ARM64 child digest、scan counts、Shioaji read-only 結果、Paper／Live／Development、Alarm、`transaction_authority`／`live_effect`、rollback 狀態與 blocker。有使用專用開發憑證時只回報 profile／身分驗證與 allow／deny 結果，永不回報 Access Key 值。移除暫存物並確認工作樹乾淨。

Host control 更新：以 prepare-host-control.py 從版本化 Source 產生可重現包，先上傳 artifact bucket 的 infrastructure/host-control/<sha>.tar.gz，再將該 SHA 傳入同次 CloudFormation change set 的 HostControlBundleSHA256。檢查短 bootstrap 先驗包的 SHA，再執行原子 installer；不要把控制程式重新塞回 SSM 參數，也不要為了 Host 程式包重建 Paper 映像。保留仍被活動 Stack 引用的包。

Go Paper 控制程式與 Runtime 必須成對升級時，依 `docs/operations/aws-cloud-runtime.md` 的固定 paired request 契約及 `PairedPaperUpgradeMode=apply|recover` 執行。先記錄原活動 binding、完整 timer set 與 `paper_was_active`，完成候選準備及驗證，再建立同時綁定 bundle／request SHA 的 change set。**此 change set 必須以 `execute-change-set --disable-rollback` 執行**：Go 擁有成對恢復；CloudFormation 不能在未知 Runtime mutation 後自動換回舊 Host。未知時保留失敗 Stack、Gate 與 pending，使用同一原請求進入 recover；不得重送 create／admit／activate。啟用成功後只剩清理失敗，不可關閉既有風控或回滾已接管的 target；只能驗證並清理自有備份，保留 Owner 現在的暫停狀態。

Host ARM64 binary 與私有 Host QA binary 不得進交易 Runtime image。正式 Host source 是 `cmd/quant-paper-control`／`internal/papercontrol`；SDK、模型及資料 Adapter 不得另外維持編排規則。切換或安全回復若停在 paused，原本活動 Paper 的同任務恢復責任仍未完成。完成後清除短期 paired request parameters 及自有暫存請求，並再次驗證 timer set、exact image／Context／Program、Paper／Broker、Live 與實際服務終態。
