# Paper 主機從 AWS 搬到 Owner 家裡的電腦

狀態：Owner 2026-12-03 09:40（台北）在決定卡選「可以，一直放家裡開著」，依當時的說明即核准本方案。切換前不關或刪任何 AWS 資源；刪除另問。

實際切換（改變了「週末切換」的條件）：Owner 2026-12-03 14:51「直接切了」、14:55「現在切」，所以平日下午就切，bot 在筆電從零記帳（AWS 帳本留存，刪 AWS 前另存一份）。14:56～15:01 AWS 七個 bot `bot-stop`（E1 15:00 照規則出場後才停）；筆電 15:14 `bootstrap`（映像 `sha256:8139a2ef…`，main `2ea54b90`，在筆電 `build-release`；Context `workspace/context/paper-home-20261203-daily-context.json`）；15:15～15:17 七個 bot `bot-start`。資料沒搬（現有固定動作搬不了 bot 帳本），開發環境的 TX 分鐘線也沒搬。當晚夜盤 bot 錯過 15:00 進場。

## 目標

Owner 2026-12-03 決定不續用 AWS，在決定卡選「A. 家裡放一台迷你電腦」，09:37 改成「裝在我目前這台電腦」（Windows x64 筆電 `laptop-duu3uo3a`），不另外買機器。目標：七個策略 bot（與之後的 Paper／Live 路徑）改在這台筆電的 WSL2 Ubuntu 24.04 裡跑（`paper-host.md` 已支援 WSL2 amd64），Agent 照舊不必登入任何雲端就能送固定指令；AWS 上 ai-quant-lab 的資源全部刪除、帳單歸零。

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

## 這台筆電要先設好的（Windows 端）

- WSL2＋Ubuntu 24.04，開 systemd；Docker Engine 裝在 WSL 裡（不用 Docker Desktop）；`.wslconfig` 給 WSL 固定記憶體上限（依筆電記憶體決定，至少 4 GB）。
- Owner 登入 Windows 時由工作排程器叫醒 WSL，bot 的 systemd 服務跟著起來。2026-12-03 14:29 改：筆電沒有系統管理員權限，Owner 選「筆電用不需權限的做法」，所以重開機後要等 Owner 登入才恢復（原本寫的是開機不必登入）。
- 電源：插電時永不睡眠、闔上螢幕不動作；Windows Update 的使用時段設成 07:00～05:00 以外才重開，或週末才更新。
- 筆電本身的電池就是不斷電，不必另買 UPS；但筆電帶出門、關機、睡著時 bot 就停。
- Owner 自己在這台電腦上用永豐 API 金鑰的程式，與 bot 的行情服務算在同一個 5 條連線上限內（`shioaji-connection-budget`）。

## 必要修改

1. **指令通道（走 PR，safety-reviewer）**
   - WSL 裡跑 GitHub Actions 自架 runner（標籤 `aiql-home`），以沒有 sudo、不在 docker 群組的使用者 `aiql-runner` 執行；只往外連 GitHub，不開任何 port。
   - 新增 root 固定入口 `/usr/local/bin/aiql-agent-host-command <action> <argument>`：action 白名單、參數字元 `[A-Za-z0-9_.:/=-]` 與長度限制照抄 SSM Document，再呼叫 `aiql-agent-paper`／`aiql-agent-deploy`；sudoers 只放行這一支。Owner 專屬動作（`stage-live`、`refresh-secrets`、`bootstrap*`、`validate-shioaji`、`start`、`run-host-tool`、讀秘密）照舊不在白名單。
   - `host-command.yml` 加 `host=home`，`runs-on: [self-hosted, aiql-home]`；同一主機一次一個指令的 concurrency 保留。Repo 是 private，自架 runner 不吃 Actions 免費分鐘。
   - 為什麼要改：現在的通道靠 AWS IAM 角色與 SSM，離開 AWS 後沒有東西能把指令送進家裡的機器。
2. **建版（走 PR，同一批）**
   - 新增 `build-release <40 字元 commit>`（`aiql-agent-deploy`）：root 的 `/opt/ai-quant-lab` 經唯讀 deploy key `git fetch`，只建 `origin/main` 上、不早於上一次的 commit，在本機以低優先權建映像與控制包（平台跟著本機），結果記法與 `import-release` 相同。之後的 `prepare-daily`、`upgrade-paired` 不變。
   - 為什麼要改：研究機與 S3 搬檔是 AWS 專用。
3. **備份**：每天 02:00 把 `/srv/aiql`（不含秘密）與 `/var/lib/aiql-host` 用 SQLite 安全備份方式複製到 `/srv/aiql-backup`，留 7 份。
4. **一次性搬資料**：切換時把 EC2 上 `/srv/aiql` 整個（bot 帳本、Runtime Evidence SQLite、行情資料，含開發環境 `/srv/aiql/development/workspace/data/market` 的 TX 分鐘線：main 81221f2 起資料工作的 `tx_history` 每天從那裡複製 2026-01-02 起的快照給 B1，沒搬 B1 會記 `lookback_history_insufficient`）與 `/var/lib/aiql-host` 打包，經現有 `research-export` 的 S3 預簽網址搬一次，新機器 `research-import` 等價的固定動作取回；搬完核對檔案雜湊。不搬 `/etc/aiql/secrets`。
5. **作業系統更新**：開 unattended-upgrades 但關掉自動重啟服務（needrestart 設成只列出），重開機排在週末（11/26 曾被自動更新重啟行情服務）。
6. **文件與決定書**：新決定書取代 `2026-10-27-aws-paper-host.md` 的主機位置；`paper-host.md` 改寫「AWS EC2 主機」「共用研究機」兩節為「家用主機」；切換完成、AWS 刪除後同一變更刪掉 `deploy/aws-host/`、`deploy/aws-research/`、`deploy/aws-access/`、`deploy/research-host/` 與 `host-command.yml` 的 AWS 部分（取代即刪除）。

## Owner 要做的事（只有 Owner 能做）

1. 確認這台筆電平日（含夜盤到隔天 05:00）都能插電放在家裡開著。
2. 在 PowerShell（系統管理員）執行 Agent 給的指令，裝一個名稱固定為 `aiql-paper` 的 WSL2 Ubuntu 24.04（不設為預設），並照步驟改電源與更新設定（約 30 分鐘）。這個 distribution 裡要 root 的步驟由 Owner 自己執行：開發用的 Agent 被 guard 擋在外面，只經 GitHub runner 送固定指令（2026-12-03 安全檢查）。
3. 執行一行安裝指令（Agent 準備，內容在 Repo、先給 Owner 看）：裝 Docker、建帳號與目錄、註冊 GitHub runner（註冊 token 由 Owner 在 Settings → Actions → Runners 複製，在提示時輸入；Agent 不經手）。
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

- Agent：程式與文件約 1～2 個工作串；筆電安裝與切換各一個週末。
- Owner：裝 WSL＋改設定＋貼安裝指令約 1 小時；放秘密與 `validate-shioaji` 約 15 分鐘。
- 日曆：約 1 週（不用等寄送）。

## 未知

- 筆電會不會被帶出門、闔上或關機；家用網路與停電頻率（`UNKNOWN`，用 UPS 緩衝；真的停掉那天 bot 會記資料沒到、不進場，不會下錯單）。
- 家用 IP 會變動時永豐是否接受（`not_observed`，Owner 的 `validate-shioaji` 判定）。
- 新機器上 Docker 建 amd64 映像的時間（預期比研究機模擬 arm64 快很多，`not_observed`）。
