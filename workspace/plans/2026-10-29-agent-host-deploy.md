# 方案：Agent 自己建映像、建控制包與安裝控制面

狀態：**已核准**（Owner 2026-10-29 在決定卡選「核准，全部照方案」），決定記在 `workspace/decisions/2026-10-29-agent-host-deploy.md`。本檔不授予任何 Paper／Live、Risk 或部署權限。延伸 `workspace/decisions/2026-10-28-agent-host-commands.md`。

## 1. 目標與完成條件

一句話目標：換版時 Owner 不必再登入主機。Agent 經同一份白名單指令單，完成建映像、建控制包、安裝控制包（含成對升級）、`review-enable` 與 `resume-strategy`，而且仍然碰不到 shell、秘密或 Live。

可觀察的完成條件：

1. Decision、範本、主機腳本、文件與測試進 `main`，CI 全綠。
2. Owner 更新 stack `ai-quant-lab-paper-host` 成功，主機沒有被替換。
3. Owner 最後一次親自安裝含新腳本的控制包（之後都由 Agent 做）。
4. Agent 經指令單完成一次 `build-release <commit>`，取回 `image_id` 與控制包 `sha256`，結果與 Owner 以前的手動步驟相同。
5. IAM 不變：`AWS-RunShellScript`、Session Manager 與其他主機照舊被拒。

## 2. 現況

| 白名單外、仍要 Owner 手動 | 現在的做法 |
| --- | --- |
| clone／建映像 | root 在 `/opt/ai-quant-lab` checkout `main` 的 commit，`bash scripts/build-runtime-image.sh` |
| 建控制包 | `python -B scripts/build-host-control.py`，解到空目錄，手寫 `host-control.conf` |
| 安裝控制包、成對升級 | `paper-upgrade-request.py` 產生七欄位請求檔（效期 30 分鐘），`sudo bash ./install-control host-control.conf [request.json [recover]]` |
| `review-enable <release-id>` | `sudo aiql-agent-paper review-enable …` |
| `resume-strategy <策略> <版本>` | `sudo aiql-agent-paper resume-strategy …`（目前文件寫明「Owner 親自解除」） |

這些步驟需要任意 shell（clone、寫檔、帶多個參數），所以不能直接加進目前的指令單；給 `AWS-RunShellScript` 等於 root shell，能讀秘密，不考慮。

## 3. 設計

新增一支固定腳本 `deploy/host/aiql-agent-deploy`，隨 Host 控制包安裝到 `/usr/local/bin/`。指令單只多幾個 `action`，交給這支腳本。腳本只做下列固定流程，參數照舊只接受 `[A-Za-z0-9_.:/=-]`。

| action | 參數 | 做什麼 | 什麼時候可以用 |
| --- | --- | --- | --- |
| `build-release` | 40 字元 commit SHA | 在 `/opt/ai-quant-lab` `git fetch`，**要求該 commit 在 `origin/main` 上**，否則拒絕。在新的 `/opt/aiql-paper-build-<sha12>` 建乾淨 worktree，執行 `build-runtime-image.sh` 與 `build-host-control.py`，把控制包解到 `/opt/aiql-host-control-<sha8>`，用主機現有的 `/etc/aiql/host-control.conf` 寫新的 conf（只換 `CONTROL_BUNDLE_SHA256`），最後印出 `image_id`、`source_sha` 與控制包 `sha256` | 平日只在台北時間 14:30 到隔天 05:59 開始，週末不限（腳本檢查；建置要 20–40 分鐘，避開 07:45 覆盤、08:15 盤前決策與 14:05 的失敗保護期限） |
| `install-control` | 控制包 sha256 | 核對解包目錄的 sha256 後執行 `install-control host-control.conf`（Paper 要已暫停、空手，安裝程式本身就會檢查） | Owner 核准該次換版後 |
| `upgrade-paired` | `<目標 release-id>/<目標 image>/<控制包 sha256>` | 用 `status` 讀出目前 release、Context、Program 與 image，以 build 目錄的 `paper-upgrade-request.py` 寫七欄位請求檔（存在 `/var/lib/aiql-host/agent-requests/`），再執行成對升級 | Owner 核准該次換版後 |
| `upgrade-paired-recover` | 同一組參數 | 用上次存下的同一份請求檔做 `recover`，不產生新請求 | 成對升級終態不明時 |
| `review-enable` | release-id | `aiql-agent-paper review-enable` | 換版完成後 |
| `resume-strategy` | `<策略>/<版本>` | `aiql-agent-paper resume-strategy <策略> <版本>` | **每次都要 Owner 在對話中點名哪個策略** |

- 建置時會以 root 執行 Repo 裡的腳本與 Dockerfile。限制只建已合併進 `main` 的 commit，而且不能比上一次建置的 commit 舊（不准降版）。
- 建置與安裝一次只跑一個（主機上的鎖）；建置的完整輸出只寫在主機的 `/var/log/aiql-agent-build-<sha12>.log`（root 0600），Run Command 只回傳結果 JSON。
- 只安裝 `build-release` 自己建出、而且壓縮檔與設定檔 sha256 都對得上的控制包。
- 主機用來 fetch 私有 Repo 的既有唯讀權限不變；腳本不讀、不印任何憑證或秘密。
- IAM 邊界不用改：還是同一份 Document、同一台主機。
- 仍然不進白名單：`stage-live`、`refresh-secrets`、`install-host-broker`、`bootstrap*`、`complete-recovery`、`portfolio-recover`、`recover-release`、`validate-shioaji`、`start`、`switch-paper`、`release-dashboard`。

## 4. 規則

- 換版類動作（`install-control`、`upgrade-paired`、`prepare-daily`、`migrate-daily`、`release`、`update-selector`）仍只執行 Owner 在對話中核准的那一次；`build-release` 不改變 Paper，可以先建好。
- `resume-strategy` 會解除自動停用的保護，所以每次要 Owner 點名，Agent 不自行判斷。
- 同一時間只送一個指令，其他工作串在主機上操作時先協調。

## 5. 風險

- 建置約 20–40 分鐘，Run Command 上限設 3600 秒；超過時腳本留下狀態檔，Agent 用 `status` 查，不重送。
- 腳本有錯時，可能留下半套 build 目錄；它只動 `/opt/aiql-paper-build-*` 與 `/opt/aiql-host-control-*`，不碰正在跑的 Paper。真正改主機的是 `install-control`，它本身失敗會復原。
- 第一次要靠 Owner 安裝含新腳本的控制包，之後才由 Agent 接手。

- **誰能合併到 `main`，就等於能在主機以 root 執行程式。** 目前所有 PR 都由 Owner 合併；Agent 有 GitHub 合併權限但不會自行合併。建議 Owner 在 GitHub 為 `main` 開分支保護（需要 Owner 審核才能合併），讓這一點由機制保證，不只靠對話。
- `.claude/rules/deploy-ci.md` 仍寫「Agent 碰不到主機」，Agent 不能改 `.claude/` 規則，需 Owner 更新那一行。

## 6. Owner 要做的事

1. 核准本方案。
2. 合併實作 PR 後，在 CloudFormation 更新 `ai-quant-lab-paper-host`（只改 Document）。
3. 下一次換版時，最後一次親自執行 `install-control`，裝上 `aiql-agent-deploy`。

## 7. 不做

Dashboard 安裝、改 IAM、crypto 專案、Live 相關、自動決定要不要換版。
