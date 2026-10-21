---
name: deploy
description: Owner 的 /deploy：建置、掃描、按需發布與失敗回復 AWS Runtime（Development、Dashboard、Paper）及 Paper 排程變更；不解鎖 Paper／Live。
disable-model-invocation: true
---

# 部署 AWS Runtime

Owner 輸入 `/deploy` 就是這次正式部署的決定，範圍以 Owner 指定的目標與已核准的方案為準。每個 dispatch 仍經過 settings 與 guard 的確認。

## 先讀

- `rules/decision-change-control.md`
- `workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md`
- `workspace/decisions/2026-10-17-go-paper-orchestration.md`、`workspace/decisions/2026-10-19-go-paper-takeover.md`（Go Host 成對升級與一次性 Owner Console 例外）
- `workspace/decisions/2026-08-11-aws-host-native-shioaji-broker.md`
- `docs/operations/aws-cloud-runtime.md`
- `deploy/aws/template.yaml`、`deploy/container/Dockerfile`
- `.github/workflows/cloud-runtime.yml`、`cloud-deploy.yml`、`cloud-operations.yml`、`paper-release.yml`
- `deploy/aws/prepare-host-control.py` 與 `deploy/host/install-control`；修改 Host 行為時才讀 Go 編排器 `cmd/quant-paper-control`／`internal/papercontrol`，以及 Adapter `deploy/host/aiql-host`、`deploy/host/aiql-paper-tools`、`deploy/host/aiql-watchdog`。
- 排程變更：[references/schedules.md](references/schedules.md)

## 不可突破的邊界

- 只發布 ECR immutable exact digest，不使用 `latest` 或可移動 tag。
- GitHub 只用 OIDC 短期身分，不設定長期 AWS Key。唯一的長期 Key 是開發用憑證 `ai-quant-lab-codex-development`，grant 與 permissions boundary 都由 `deploy/aws/codex-development-access.yaml` 限制。
- Agent 只用 `--profile ai-quant-lab-codex-development`，不用 `ai-quant-lab`（SSO）或 `default`，也不要求 Owner 做 SSO 或裝置授權。主 Stack 的變更只走 `infrastructure-change-set.yml`（`2026-10-19-infrastructure-change-set.md`），開發用憑證對主 Stack 只能讀。其他超出開發用憑證權限的基礎設施變更（底線見 2026-10-18 AWS 決策與 `rules/security.md`）沒有可用路徑：回報 blocker 並 fail closed，不臨時擴權。
- 保持 `transaction_authority=false`、`live_effect=none`。Image 發布不是 Paper／Live、Risk、Broker 或 Execution 的批准。
- Development 不得取得 Shioaji Secrets 或 Broker Socket。
- Shioaji 候選驗證固定 production read-only、`subscribe_trade=false`、無 CA、無委託，只走已登錄的 Tool。
- Container、Host Gateway 與 wheelhouse 來自同一 exact digest。
- ARM64 child image 的 Critical 或 High finding 非零時停止發布。
- Paper Release 的已知失敗由 Go transaction 成對恢復原 image／Context。Runtime mutation、容器命令或服務終態不明時，保留 pending 與 Recovery Gate；先證明原程序與容器世代已停止，再走正式恢復入口，不能盲目重送或覆蓋舊版。
- Live promotion（`live-runtime-promotion.yml`）只由 Owner 在 GitHub 親自執行，Agent 不 dispatch。它要同時通過 `live-release` Environment、`main` branch policy、原始 `github.actor` 與重跑的 `github.triggering_actor` 都等於 `github.repository_owner`，以及固定的人工確認字串，用目前 Paper exact digest 建立停止、零權限、不掛 Broker／Secret 的 Live skeleton；不重建 Image、不啟動 Live。私人 Repository 方案不支援 required reviewer，所以不得刪除 Owner-only actor／triggering actor 與確認字串的 Gate。

## 修改與驗證

先更新相容性測試，再改 Workflow、CloudFormation、Host control、Dockerfile、Adapter、文件與 Decision。至少執行：

- 受影響的 Go、Python、Broker／Market／Cloud 單元與契約測試。
- CloudFormation／YAML parse、Host Shell 靜態檢查、`git diff --check`。
- 窄範圍 Secret scan：只查變數名稱與禁止格式，不讀 Secret 值。
- 確認 Repository 沒有 Windows Runtime、`scripts/cloud.ps1`、`.env`、本機資料庫、log 或 export。

## 發布前

- 先說清楚這次部署如何直接達成 Owner 的目標。目標是換指定策略時，依 `paper-ops` 確認版本、資料、交易接線與退出規則已能實現；需要 Owner 決定的差異先提出，不用報表或一般維護部署代替策略切換。
- 必要修復整合成一個可驗證批次後，核對 Release ID、Contract、Binding 與準備建置的 Source 一致，再 dispatch 一個候選。
- 部署需要暫停 Paper 時，依 `paper-ops` 的計畫性暫停與同任務恢復。
- 有界修復與完整 Operational Release 的分流、獨立檢查與同 Runtime 演練，依 `paper-ops`。

## 依變更分類

Dispatch 前依 tracked diff 分類；分類邏輯不塞進 Workflow。

- 純文件：不部署。
- Dashboard：使用獨立的 build target 與 deployment target。
- 純研究變更：只更新 Development，不替換 Paper。共享的正式 Signal 實作改變，仍按交易相依驗證。
- 只改 Image 的 Log 或觀察性，不改 Strategy、Risk、Broker、Execution、委託或平倉：Image 建置、掃描、Development／Paper health 與目標測試，不要求完整交易日。
- 改變 Strategy、Risk、Broker、Execution、委託、停損、歸零或對帳行為：除 Runtime release 外，還要依 `paper-ops` 分流完成對應流程（Experimental Paper 入口、有界修復，或命中 operational-release reference「何時適用」時的完整 Operational Release）。
- 排程（day plan 與 timers）：[references/schedules.md](references/schedules.md)。

## 發布流程

1. 變更合併到 `main` 並確認 CI 通過後才發布；所有 dispatch 用 `--ref main`。
2. `cloud-runtime.yml` 只建置指定的 runtime 或 dashboard 映像（host-control 只建置 Host 程式包）並掃描 child digest，不部署。要發布時另 dispatch `cloud-deploy.yml`，明確給已驗證的 digest 與 `development`、`dashboard` 或 `paper` 目標。一般 push 不發布；省略目標不能預設為 Paper。
3. Development 與 Dashboard 只變更自己的版本與程序，失敗時恢復原目標，並核對 Paper 的 image、Context、timers、Broker 與 Live 狀態不變。它們不需要 Paper 暫停、Broker 驗證或交易週期。
4. Paper 先做隔離候選的 Runtime health，再取得 Paper 發布鎖，執行真實 Shioaji 唯讀驗證與 Paper exact-digest health。這項健康檢查不代替指定策略的完整安全驗證。Paper 發布不替換 Development。
5. Portfolio Paper 的新 Release 走 `paper-release.yml`：`expected_sha` 必須是 main 上的精確 commit，流程依序是 `paper-switch-check`、`status`、建置、`paper-daily-prepare`、`paper-daily-migrate`、`status`。`paper-daily-migrate` 成功後，依最後一次 `status` 更新 `workspace/releases/paper-current.yaml`（release_id、image digest、Host bundle SHA、source SHA、prepare／migrate 時間與 workflow run）並 commit、push；主機側 `workspace/automation/runtime-control/` 是工作副本，不進 Git。
6. 失敗時確認 Workflow 與 SSM 的實際退出碼，分辨已安全回復、仍在執行與終態不明。只有已知回復完成，才宣稱舊 Paper exact digest healthy；終態不明時核對 Gate 與 pending，改用固定恢復入口（`paper-release-recover`，`object_key` 為原 pending 的 exact digest），不能因 Workflow 結束就重送。

失敗後的重試規則（不盲目重新部署）以 `.claude/rules/deploy-ci.md` 為準。

## Host control 更新

Host 包由 `infrastructure-change-set.yml` 安裝：
- 先依 `paper-ops` 讓 Paper 暫停且空手，並記錄 `paper_was_active`。
- dispatch `-f mode=dry-run -f template=previous -f expected_sha=<main HEAD> -f parameters='{"HostControlBundleSHA256":"<sha>"}'`，讀 summary，確認只有 `HostControlAssociation` 一列。
- 以相同輸入 dispatch `execute`。workflow 會用 `deploy/aws/prepare-host-control.py` 從同一 commit 重建包、上傳 `infrastructure/host-control/<sha>.tar.gz`、執行 change set，再以 `status` 驗證主機 SHA。
- 完成後依 `paper-ops` 在同任務恢復 Paper。

短 bootstrap 先驗包的 SHA，再執行原子 installer。不把控制程式塞回 SSM 參數，也不為了 Host 程式包重建 Paper 映像。保留仍被活動 Stack 引用的包。

正式 Host 編排 Source 是 `cmd/quant-paper-control` 與 `internal/papercontrol`；`aiql-host`、`aiql-paper-tools`、SDK、模型與資料 Adapter 只承接固定外部能力，不另外維持編排規則。Host ARM64 binary 與私有 Host QA binary 不得進交易 Runtime image。

### Go 控制程式與 Runtime 成對升級

依 `docs/operations/aws-cloud-runtime.md` 的固定七欄位 paired request 與 `PairedPaperUpgradeMode=apply|recover` 執行，Go 端實作是 `internal/papercontrol/deployment_upgrade.go`、`deployment_activation.go`、`install_paired.go` 與 `deployment_recover.go`。

- 先記錄原活動 binding、完整 timer set 與 `paper_was_active`，完成候選準備與驗證，再建立同時綁定 bundle SHA 與 request SHA 的 change set。
- 這個 change set 經 `infrastructure-change-set.yml` 執行：參數帶 bundle SHA 與 `PairedPaperUpgradeRequestKey`／`PairedPaperUpgradeRequestSHA256`／`PairedPaperUpgradeMode`，先 `dry-run` 再 `execute`；cleanup 與 recover 也用同一個 workflow。時機與前後檢查依 `paper-ops`。Agent 不以開發用憑證執行、回滾或取消主 Stack 的更新。
- 執行時必須停用自動回滾（CLI 的 `--disable-rollback`，Console 的「保留成功佈建的資源」）：Go 負責已知失敗的成對恢復，CloudFormation 不能在終態不明的 Runtime mutation 後自動換回舊 Host。
- 終態不明時保留失敗的 Stack、Gate 與 pending，以同一原請求進入 `recover`；不得重送 create／admit／activate。
- 成功是單向的（決定 4）：Go 會清除自己的復原紀錄，沒有退回舊 Bash Host 的路徑。成功後只剩清理失敗時，不關閉既有風控、不回滾已接管的 target，只驗證並清理自有備份，保留 Owner 當下的暫停狀態。成功的 active Upgrade 不恢復 review timer，要另外經 `paper-review-enable` 啟用。
- 切換或安全恢復若停在 paused，原本活動 Paper 的同任務恢復責任仍未完成（`paper-ops`）。完成後清空短期 paired request parameters 與自有暫存請求，再驗證 timer set、exact image／Context／Program、Paper／Broker、Live 與實際服務終態。

## 雲端操作

- 狀態查詢用 `paper-status`。日誌與資料同步走 `cloud-operations.yml` 的固定 action，輸入符合固定 SSM 參數與 Tool JSON 契約；不新增自由格式 Shell escape hatch。
- `run-tool`、`run-host-tool`、`upload-artifact` 與 `agent-paper-replay-entry` 對 Agent 一律被 guard 拒絕；確實需要時，印出精確指令由 Owner 執行。
- CloudFormation 一律建立、檢查、再執行 change set，不跳過預覽直接更新 Stack。

## 完成回報

- 第一句說 Owner 的主目標是否達成。目標包含新策略或新版本時，部署成功或原 Paper 恢復只是支援步驟，策略狀態依 `paper-ops` 的切換階梯回報。目標只是安全回滾或恢復服務時，必要終態驗證通過即完成，不要求再部署一次。
- Paper 目標的部署分開寫 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`，四欄的值依 `paper-ops` 的 [end-to-end-chain.md](../paper-ops/references/end-to-end-chain.md)「完成回報欄位」；未實際走過的委託、成交、持倉、停損、歸零、對帳層另外逐層標 `not_observed`。
- Image 發布本身不能證明 Paper 或 Live 已啟用；只有另經正式控制面操作與狀態驗證，才能回報實際啟用結果。第一次 Live、提高硬風險上限或重大異常後重啟由誰執行、誰批准，以 `CLAUDE.md`「交易安全」為準。
- 回報 commit、workflow run、image index 與 ARM64 child digest、scan counts、Shioaji read-only 結果、Paper／Live／Development、Alarm、`transaction_authority`／`live_effect`、rollback 狀態與 blocker。用到開發用憑證時，只回報 profile、身分驗證與 allow／deny 結果，永不回報 Access Key。
- 移除暫存物並確認工作樹乾淨。
