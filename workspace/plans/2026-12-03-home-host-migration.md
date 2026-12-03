# Paper 主機從 AWS 搬到 Owner 家裡的迷你電腦

狀態：方案，待 Owner 核准。核准前不改任何程式、不關或刪任何 AWS 資源。

## 目標

Owner 2026-12-03 決定不續用 AWS，並在決定卡選「A. 家裡放一台迷你電腦」。目標：七個策略 bot（與之後的 Paper／Live 路徑）改在 Owner 家裡的一台 Ubuntu 迷你電腦上跑，Agent 照舊不必登入任何雲端就能送固定指令；AWS 上 ai-quant-lab 的資源全部刪除、帳單歸零。

完成條件（可觀察）：

1. 新機器上 `bot-status` 七個 bot 都在、一個完整交易日（日盤＋夜盤）正常判斷，資料工作 07:40 抓到資料。
2. Agent 經 GitHub `host-command.yml`（`host=home`）送 `status`、`bot-status` 成功，不經 AWS。
3. 切換沒有讓任何開市日停掉（週末切換）。
4. AWS 停機留一週後，經 Owner 同意刪除；Cost Explorer 次月 ai-quant-lab 費用約 0。

## 現況（可沿用的能力）

| 能力 | 狀態 | 沿用方式 |
| --- | --- | --- |
| 主機安裝流程「從零安裝」，支援 Linux amd64／arm64（`docs/operations/paper-host.md`） | 已實際觀察（在 EC2 arm64） | 照用；新機器是 amd64，`build-host-control.py --arch amd64` 與 `wheelhouse-amd64.sha256` 已在 Repo |
| `aiql-agent-paper`、`aiql-agent-deploy` 控制面與 bot 指令 | 已實際觀察 | 不改 |
| 指令單白名單（SSM Document `ai-quant-lab-agent-paper-ops` 的 `allowedValues` 與參數字元限制） | 已實際觀察 | 搬成主機上的固定入口，內容相同 |
| `host-command.yml` 經 OIDC → SSM | 已實際觀察 | 新增 `host=home` 走自架 runner；切換後刪 AWS 部分 |
| 建版：研究機 `build-paper` → S3 → `import-release-from-build` | 已實際觀察 | 改在新機器本身建版，研究機與 S3 不再需要 |
| 每日磁碟快照（DLM） | 已實際觀察 | 改成新機器每天把 `/srv/aiql` 備份到本機另一個目錄（可加 USB 碟） |
| Dashboard 經 Session Manager port forwarding | 已部署 | 改成只在新機器本機看（維持只綁 localhost） |

## 必要修改

1. **指令通道（走 PR，safety-reviewer）**
   - 新機器跑 GitHub Actions 自架 runner（標籤 `aiql-home`），以沒有 sudo、不在 docker 群組的使用者 `aiql-runner` 執行；只往外連 GitHub，不開任何 port。
   - 新增 root 固定入口 `/usr/local/bin/aiql-agent-host-command <action> <argument>`：action 白名單、參數字元 `[A-Za-z0-9_.:/=-]` 與長度限制照抄 SSM Document，再呼叫 `aiql-agent-paper`／`aiql-agent-deploy`；sudoers 只放行這一支。Owner 專屬動作（`stage-live`、`refresh-secrets`、`bootstrap*`、`validate-shioaji`、`start`、`run-host-tool`、讀秘密）照舊不在白名單。
   - `host-command.yml` 加 `host=home`，`runs-on: [self-hosted, aiql-home]`；同一主機一次一個指令的 concurrency 保留。Repo 是 private，自架 runner 不吃 Actions 免費分鐘。
   - 為什麼要改：現在的通道靠 AWS IAM 角色與 SSM，離開 AWS 後沒有東西能把指令送進家裡的機器。
2. **建版（走 PR，同一批）**
   - 新增 `build-release <40 字元 commit>`：GitHub job 用 `actions/checkout` 取出 `origin/main` 上那個精確 commit，打成 `git archive` 放進 runner 的固定 spool；root 入口核對 commit 與檔案雜湊後在本機建 amd64 映像與控制包，接著照現有 `import-release` 匯入。之後的 `prepare-daily`、`upgrade-paired` 不變。
   - 為什麼要改：研究機與 S3 搬檔是 AWS 專用。
3. **備份**：每天 02:00 把 `/srv/aiql`（不含秘密）與 `/var/lib/aiql-host` 用 SQLite 安全備份方式複製到 `/srv/aiql-backup`，留 7 份。
4. **一次性搬資料**：切換時把 EC2 上 `/srv/aiql`（bot 帳本、Runtime Evidence SQLite、行情資料）與 `/var/lib/aiql-host` 打包，經現有 `research-export` 的 S3 預簽網址搬一次，新機器 `research-import` 等價的固定動作取回；搬完核對檔案雜湊。不搬 `/etc/aiql/secrets`。
5. **作業系統更新**：開 unattended-upgrades 但關掉自動重啟服務（needrestart 設成只列出），重開機排在週末（11/26 曾被自動更新重啟行情服務）。
6. **文件與決定書**：新決定書取代 `2026-10-27-aws-paper-host.md` 的主機位置；`paper-host.md` 改寫「AWS EC2 主機」「共用研究機」兩節為「家用主機」；切換完成、AWS 刪除後同一變更刪掉 `deploy/aws-host/`、`deploy/aws-research/`、`deploy/aws-access/`、`deploy/research-host/` 與 `host-command.yml` 的 AWS 部分（取代即刪除）。

## Owner 要做的事（只有 Owner 能做）

1. 買機器：Intel N100／N150、16GB、512GB SSD、有線網路；600VA 左右 UPS；8GB 以上隨身碟。
2. 依 Agent 提供的圖文步驟裝 Ubuntu 24.04 LTS Server（約 30 分鐘）。
3. 執行一行安裝指令（Agent 準備，內容在 Repo、先給 Owner 看）：裝 Docker、建帳號與目錄、註冊 GitHub runner（Agent 用 `gh api` 產生一次性註冊 token 貼給 Owner）。
4. 放秘密：在新機器輸入 `SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`、`FINMIND_TOKEN`（Agent 給逐行指令，值只由 Owner 輸入）；確認永豐 API 金鑰沒有綁 IP 白名單，有的話改成家裡的 IP。
5. 在新機器執行 `sudo aiql-agent-paper validate-shioaji` 與 `bootstrap`（Owner 專屬動作）；時間約在平日 15:15 以後或週末，避開有 bot 在用連線的時段。

## 切換（週末，不停任何開市日）

1. 週五：確認所有 bot 空手（T1、B1、E1 留倉策略週五收盤前不能有持倉；有的話延到下一個週末）。
2. 週六 05:00 夜盤結束後：EC2 上 `bot-stop` 七個 bot，打包資料搬到新機器（必要修改 4）。
3. 新機器 `bot-start` 七個 bot，週六日 `bot-status`、`verify-runtime` 核對。
4. 週一：看一個完整交易日；EC2 保持停機（stop，不刪）。
5. 一週後 Owner 同意：刪 CloudFormation stack（`ai-quant-lab-paper-host`、`ai-quant-lab-research`、`ai-quant-lab-codex-development-access`、GitHub 角色）、快照、ECR、S3 bucket、固定 IP、Secrets Manager 5 組（Owner 自己刪）。

回復方式：第一週內新機器出問題時，新機器 `bot-stop`，EC2 開機、`bot-start`，同一時間只有一邊登入永豐（連線上限 5）。

## 不納入

- crypto-quant-lab 的 5 個 Freqtrade bot（另一個 Repo）：同一台機器跑得下，但另開串、掛那個 Repo 再做；那台 EC2 在搬完前照常開著。
- 網格主機 shioaji-grid-7729（已停機）：要刪或搬另外問 Owner。
- Live：完全不碰。將來上 Live 前要重新評估家用環境的停電與斷網風險。
- Dashboard 對外公開、LINE 通知。

## 驗證

- 開發環境：白名單入口的單元測試（允許與拒絕的 action、字元、長度）；`build-host-control.py --arch amd64` 建得出；`host-command.yml` 的 `host=home` 分支用 `actionlint` 檢查。
- 新機器：`status`、`bot-status`、資料工作一輪、行情服務一次登入；一個完整交易日。沒走過的寫 `not_observed`。
- safety-reviewer：指令通道與建版那一批 PR。

## 估工

- Agent：程式與文件約 1～2 個工作串；新機器安裝與切換各一個週末。
- Owner：買機器；裝 Ubuntu＋貼安裝指令約 1 小時；放秘密與 `validate-shioaji` 約 15 分鐘。
- 日曆：含寄送約 1～2 週。

## 未知

- 家用網路與停電頻率（`UNKNOWN`，用 UPS 緩衝；真的停掉那天 bot 會記資料沒到、不進場，不會下錯單）。
- 家用 IP 會變動時永豐是否接受（`not_observed`，Owner 的 `validate-shioaji` 判定）。
- 新機器上 Docker 建 amd64 映像的時間（預期比研究機模擬 arm64 快很多，`not_observed`）。
