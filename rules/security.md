# 機密規則

## 交易 Runtime

交易 Runtime 唯一允許由執行環境提供的秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

其他狀態不得放入環境變數。

## 主機秘密檔

Paper 主機（Owner 的 Linux 機器）上的秘密只來自 root 專用目錄 `SECRETS_DIR`（`/etc/aiql/host-control.conf` 指定，預設 `/etc/aiql/secrets`；目錄 0700、檔 0400），由 Owner 親自放置：`FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`；另有 Dashboard 的 Cloudflare Access 設定 `DASHBOARD_CLOUDFLARE_ACCESS`（team 網域、application AUD、Owner email，不是秘密，但同樣只放這裡）。`OPENAI_API_KEY` 已隨單日試跑與 Codex 退役（`workspace/decisions/2026-10-29-retire-single-day-trial-and-codex.md`），沒有服務再讀它；新 Release 上線後 Owner 可刪檔並在 OpenAI 撤銷。

- `aiql-agent-paper refresh-secrets`（開機時由 `aiql-boot-secrets.service` 執行，Owner 改檔後手動再執行）把 Shioaji 金鑰與 FinMind token 複製到 tmpfs `/run/aiql-secrets`，owner 是各自的讀者（Shioaji 金鑰 `aiql-broker`、FinMind token Runtime 使用者）；結果只回報每個檔 `present`／`missing`／`invalid`，不回顯值。Shioaji 金鑰的來源檔被刪除時同時撤掉 tmpfs 的舊副本（與重開機相同），所以撤換金鑰後一次 refresh 就生效；來源檔存在但不合格（symlink、空白、超過 4 KiB、讀取途中被換掉）時保留舊副本繼續服務並回 `invalid`，由 Owner 修檔。FinMind token 的副本不由 refresh 撤掉：執行中的 Paper 容器以 bind mount 掛著它，少了掛載來源容器就起不來；要移除就先停容器再刪 tmpfs 檔，或重開機。Host Broker gateway 從 tmpfs 讀 Shioaji 金鑰；Paper 容器只 bind mount `FINMIND_TOKEN`。bot 資料工作抓公開資料的一次性容器（`aiql-market-data-sync`，`workspace/decisions/2026-11-17-bot-data-sync.md`）是這個檔的第二個讀者：同樣只唯讀 bind mount tmpfs 的 `FINMIND_TOKEN`（主機有這個檔才掛），沒有任何 Shioaji 金鑰，也沒有 gateway 或行情服務的 socket；控制程式只看檔在不在，不開它，行情工具的輸出不存檔。策略 bot 的唯讀行情服務（`aiql-bot-market.service`）以同一個主機帳號 `aiql-broker` 從 tmpfs 讀同兩個 Shioaji 金鑰檔，只放進登入行情的那一個行程的環境變數，服務自己不把它寫進檔案或 log（永豐 SDK 自己的 log 在 `/run/aiql-market-log`，不掛進任何容器）；bot 容器不掛載任何秘密（`workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md`）。
- `DASHBOARD_CLOUDFLARE_ACCESS` 由 root 的啟動程序在用到時讀檔，只經 stdin 交給 Dashboard 容器，不進 argv，也不進 journal。Dashboard 不持有任何登入秘密：登入由 Cloudflare Access 完成，Dashboard 只用 Access 公開的憑證驗證每個請求的 JWT（`workspace/decisions/2026-10-30-dashboard-cloudflare-access.md`）。
- LINE 通知的 `LINE_CHANNEL_TOKEN` 與 `LINE_OWNER_ID`（`workspace/decisions/2026-11-13-line-notification.md`）同樣由 Owner 親自放在這個目錄。它們不經 `refresh-secrets`、不複製到 tmpfs、不進任何容器、子程序、argv 或 journal：root 的控制程式 `aiql-agent-paper line-notify` 每分鐘檢查時讀檔（所以刪檔後一分鐘內停發），值只留在那一次檢查的記憶體裡，只用在對 LINE 發送網址的那一個請求，不寫進它的狀態檔。指令只回報每個檔 `present`／`missing`／`invalid`。`line-notify` 不進 Agent 的主機指令單。缺檔或不合格時不發任何訊息，其他能力不受影響。
- 檔案缺少時對應能力 fail closed：沒有 Shioaji 金鑰則 Broker 不可用（`refresh-secrets` 回 `secrets_unavailable`，Paper 容器不建立）、沒有 FinMind token 則新建的 Paper 容器不掛載它、只能 cash（已掛載它的既有容器重開機後起不來，補檔並 `refresh-secrets` 後再重啟）、沒有 `DASHBOARD_CLOUDFLARE_ACCESS` 則 Dashboard 不啟動。沒有任何服務會自行取得或產生秘密。
- 互動式開發 Agent 不得讀取、列印或複製這個目錄與 tmpfs 的內容；外洩只能由 Owner 撤銷重發。

## Agent Paper 決策容器

決策容器以 `--network none` 執行，不掛載 Broker socket、Shioaji／FinMind secrets、SQLite、主機秘密目錄或 Live capability，也不取得任何 API key。

## AWS

Paper 主機、共用研究機與 AWS 連接器的使用範圍由 `workspace/decisions/2026-10-27-aws-paper-host.md`、`2026-10-28-agent-host-commands.md`、`2026-10-29-agent-host-deploy.md`、`2026-10-30-research-host.md` 與 `2026-10-30-identity-center-agent-login.md` 決定。

- Agent 對 AWS 的唯一身分是 AWS MCP 連接器登入的 IAM Identity Center 權限集 `AIQuantLabAgent`，其授權與 permissions boundary 都是 `deploy/aws-access/codex-development-access.yaml` 的四條底線；下主機指令前先核對 GetCallerIdentity 的角色名稱，不含 `AIQuantLabAgent`（例如 root 或 AdministratorAccess）就不下指令。主機的唯一入口是各主機的固定動作 SSM Document；Session Manager、EC2 Instance Connect、修改 Document、IAM 寫入與讀取秘密值一律被 boundary 拒絕。
- 開發用憑證 `ai-quant-lab-codex-development`（IAM 使用者與其唯一 Access Key）只供 Owner 本機 CLI。`.claude/hooks/guard.py` 仍擋下 `ai-quant-lab`（SSO AdministratorAccess）或 `default` profile、未指定 profile 的 AWS CLI 指令，以及設定 `AWS_PROFILE`、`AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。
- 任何 AWS Access Key、SSO／OAuth token 或憑證都不得進入 Repository、聊天、log、Runtime 或主機秘密目錄。
- 從 `main` 安裝到 Paper 主機的程式（Host 控制包、Runtime 映像）以 root 執行、讀得到主機上的秘密。這一點靠 `main` 的審查與 Owner 安裝前的核對守住。

## Owner 憑證交付例外：已廢除

Agent 不從正式 Secret Store 或登入流程取出密碼、MFA 備援碼、API Key、Access Key、券商憑證、OAuth／SSO device code 或其他 Capability Token，交付到對話或 Email。Owner 需要秘密時，自行在對應服務或 Paper 主機的秘密目錄查看。

## 開發機上的交易金鑰

依 harness 決定 2，`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY` 與 `FINMIND_TOKEN` 存在 Owner 的 Windows 使用者環境變數。互動式開發 Agent 不得讀出、列印或傾印這些值；guard 會擋下環境變數傾印與秘密讀取。這些值只能透過 `tools/REGISTRY.yaml` 登錄的 CLI、而且是 guard 允許的指令間接使用（例如 `broker` 的查詢、快照與降低風險指令，以及 `market` 的資料同步；由 CLI 自己從環境變數讀取並登入）；不得用 SDK、臨時腳本或其他程式直接讀取或使用這些值登入券商或資料服務。

## 禁止

- 建立或讀取 `.env`。
- 在聊天中輸出秘密。
- 在報告、交接、log、Git、SQLite、截圖、QA Evidence、記憶或其他永久 Artifact 中保存秘密。
- 回顯秘密是否符合特定前綴或長度。
- 讓 Agent 直接取得或傳遞券商憑證。

CLI 可以判斷秘密是否存在，但只能回傳「可用／不可用」。

秘密、憑證、Capability Token、個人帳號或未去識別的通知內容一旦進入任何非秘密通道，就視為可能外洩，只能由 Owner 撤銷並重新產生。
