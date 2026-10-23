# 機密規則

## 交易 Runtime

交易 Runtime 唯一允許由執行環境提供的秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

其他狀態不得放入環境變數。

## 主機秘密檔

Paper 主機（Owner 的 Linux 機器）上的秘密只來自 root 專用目錄 `SECRETS_DIR`（`/etc/aiql/host-control.conf` 指定，預設 `/etc/aiql/secrets`；目錄 0700、檔 0400），由 Owner 親自放置：`FINMIND_TOKEN`、`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY`、`OPENAI_API_KEY`、`DASHBOARD_GOOGLE_OAUTH`。

- `aiql-agent-paper refresh-secrets`（開機時由 `aiql-boot-secrets.service` 執行，Owner 改檔後手動再執行）把 Shioaji 金鑰與 FinMind token 複製到 tmpfs `/run/aiql-secrets`，owner 是各自的讀者（Shioaji 金鑰 `aiql-broker`、FinMind token Runtime 使用者）；結果只回報每個檔 `present`／`missing`／`invalid`，不回顯值。Shioaji 金鑰的來源檔被刪除時同時撤掉 tmpfs 的舊副本（與重開機相同），所以撤換金鑰後一次 refresh 就生效；來源檔存在但不合格（symlink、空白、超過 4 KiB、讀取途中被換掉）時保留舊副本繼續服務並回 `invalid`，由 Owner 修檔。FinMind token 的副本不由 refresh 撤掉：執行中的 Paper 容器以 bind mount 掛著它，少了掛載來源容器就起不來；要移除就先停容器再刪 tmpfs 檔，或重開機。Host Broker gateway 從 tmpfs 讀 Shioaji 金鑰；Paper 容器只 bind mount `FINMIND_TOKEN`。
- `OPENAI_API_KEY` 與 `DASHBOARD_GOOGLE_OAUTH` 由 root 的啟動程序在用到時讀檔，只經 stdin 交給對應容器，不落地、不進 argv，也不進 journal。
- 檔案缺少時對應能力 fail closed：沒有 Shioaji 金鑰則 Broker 不可用（`refresh-secrets` 回 `secrets_unavailable`，Paper 容器不建立）、沒有 FinMind token 則新建的 Paper 容器不掛載它、只能 cash（已掛載它的既有容器重開機後起不來，補檔並 `refresh-secrets` 後再重啟）、沒有 OpenAI key 則決策退回 fallback 選擇器、沒有 OAuth 檔則 Dashboard 不啟動。沒有任何服務會自行取得或產生秘密。
- 互動式開發 Agent 不得讀取、列印或複製這個目錄與 tmpfs 的內容；外洩只能由 Owner 撤銷重發。

## Agent Paper 決策容器的 OpenAI key

隔離的 Agent Paper decision container 有一個額外例外：

- 專用 `OPENAI_API_KEY` 只可存在主機秘密目錄的 root 專用檔 `OPENAI_API_KEY`。Host 只可透過 stdin 將它交給固定版本的官方 `codex-responses-api-proxy` companion container；官方 Codex CLI container 本身不得取得 key。
- Proxy 與 Codex container 都不得掛載 Broker socket、Shioaji／FinMind secrets、SQLite、主機秘密目錄或 Live capability；兩者只共用當次 container network namespace。Codex shell 子程序必須排除 `OPENAI_API_KEY`、`AWS_*`、`SHIOAJI_*` 與 `FINMIND_TOKEN`（`internal/paperday/worker.go` 的 exclude 清單）。
- 交易 Runtime、GitHub Actions、其他 Action 與其他任何 Agent（包括互動式開發 Agent）都不得取得此 key。key 不得放在 Docker command line、Repository、log 或 Paper 決策輸出，也不得與交易、研究或開發用途共用。

## 開發用憑證

`workspace/decisions/2026-10-18-aws-access-and-infrastructure-automation.md` 批准 IAM User `ai-quant-lab-codex-development` 持有唯一一把長期 AWS Access Key，稱為「開發用憑證」。IAM 名稱不更改，Claude Code 與 Codex 都可以使用。

- Key 只存在目前 Windows 使用者的 Credential Manager／DPAPI，由 AWS CLI profile `ai-quant-lab-codex-development` 的 `credential_process` 在程序記憶體中取用。
- Key 不得進入 AWS shared credentials 明文檔、環境變數、命令列、Git、Repository、聊天、程式碼、log、報告、交接、SQLite、截圖、QA Evidence、記憶、Runtime、GitHub Actions 或決策容器。
- 權限模型是「預設允許、明確拒絕」：同一份 `deploy/aws/codex-development-access.yaml` 同時作為 grant 與 permissions boundary，一般 AWS 服務的讀寫都允許；不得另附其他 policy、group、permissions boundary 或 Console Password。
- 4 條底線以 explicit deny 強制，任何 allow 都不能推翻：
  1. 秘密：不得讀取 Secrets Manager 秘密值、SSM Parameter 值（含解密），也不得直接執行 KMS Decrypt、GenerateDataKey、ReEncrypt 或 CreateGrant；唯一的技術例外是加密 EBS 由 EC2 服務代為呼叫（`kms:ViaService` 為 `ec2.<region>.amazonaws.com`）。也不得取得能讀到秘密的主機控制，包括 SSM SendCommand／StartSession 與 EC2 Instance Connect／Serial Console。
  2. 永久入口與提權：不得建立、修改或刪除 IAM 身分、Policy、Role、Password、Access Key 或 Instance Profile；不得 `iam:PassRole`、AssumeRole、取得 Federation Token，也不得操作 Organizations、Account 或帳單設定。
  3. Live：不得建立、啟動或修改 Live Runtime 資源，也不得觸發 Live 升級路徑。
  4. 不可回復的刪除：不得刪除主 Stack、修改 Stack Policy 或 Termination Protection；不得終止 Paper／Live 主機，不得刪除其磁碟、快照或保存 SQLite 營運紀錄的位置；不得讓 S3／ECR 可被外部存取。
- 開發用憑證不能修改自己的權限。新的權限模型由 Owner 在 AWS Console 套用一次；套用之前，舊的白名單權限繼續有效。
- 輪替與撤銷由 Owner 在 AWS Console 手動進行：先建立新 Key、驗證、切換，再刪除舊 Key，同時最多一把有效；新 Key 不得經過 GitHub。DPAPI 寫入或 profile 驗證失敗時，立即停用並刪除該 Key；疑似外洩、Windows 使用者遺失、底線驗證失敗或不再需要時立即撤銷。
- 定期以唯讀的 `aws --profile ai-quant-lab-codex-development iam list-access-keys` 取得 Key ID，再以 `iam get-access-key-last-used` 核對最後使用時間、Region 與服務；不符預期就視為疑似外洩，交 Owner 依上一條的撤銷條件處理。

開發用憑證只授予 AWS 開發能力，不授予投資、Paper、Live、Risk、Broker 或 Execution 權限，也不改變交易 Runtime 的 Secret 注入與隔離設計。

## 互動式開發 Agent 的 AWS 身分

- 互動式開發 Agent 只能使用 `--profile ai-quant-lab-codex-development`。
- `.claude/hooks/guard.py` 擋下：`ai-quant-lab`（SSO AdministratorAccess）或 `default` profile、未指定 profile 的 `aws` 指令，以及設定 `AWS_PROFILE`、`AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。
- AWS MCP 連接器的工具（包括執行程式的工具）依 Owner 決定開放使用。Owner 連接這個連接器時，只能授權開發用憑證所代表的 IAM 身分，或權限不超過它的身分，否則等於繞過 4 條底線。
- Agent 的工作流程不要求 Owner 完成 AWS SSO 或裝置授權。`ai-quant-lab` profile 只供 Owner 自行使用。
- 主 Stack `ai-quant-lab` 的變更只走 GitHub Actions OIDC workflow `.github/workflows/infrastructure-change-set.yml`（`workspace/decisions/2026-10-19-infrastructure-change-set.md`）。開發用憑證對主 Stack 只能讀。其他超出開發用憑證權限的基礎設施變更沒有可用路徑，一律 fail closed。
- 這個 workflow 的 CloudFormation 執行身分同樣以 explicit deny 擋下：秘密值與直接控制主機、永久身分與提權、Live，以及對外公開。
- 從 `main` 部署到主機的程式（Host bundle、association 指令）仍以 root 執行、讀得到主機上的秘密。這一點靠 `main` 的審查守住，見該決策的「殘餘風險」。

## Owner 憑證交付例外：已廢除

Agent 不從正式 Secret Store 或登入流程取出密碼、MFA 備援碼、API Key、Access Key、券商憑證、OAuth／SSO device code 或其他 Capability Token，交付到對話或 Email。Owner 需要秘密時，自行在 AWS Console 或對應服務查看。

## 開發機上的交易金鑰

依 harness 決定 2，`SHIOAJI_API_KEY`、`SHIOAJI_SECRET_KEY` 與 `FINMIND_TOKEN` 存在 Owner 的 Windows 使用者環境變數。互動式開發 Agent 不得讀出、列印或傾印這些值；guard 會擋下環境變數傾印與秘密讀取。這些值只能透過 `tools/REGISTRY.yaml` 登錄的 CLI、而且是 guard 允許的指令間接使用（例如 `broker` 的查詢、快照與降低風險指令，以及 `market` 的資料同步；由 CLI 自己從環境變數讀取並登入）；不得用 SDK、臨時腳本或其他程式直接讀取或使用這些值登入券商或資料服務。

## 禁止

- 建立或讀取 `.env`。
- 在聊天中輸出秘密。
- 在報告、交接、log、Git、SQLite、截圖、QA Evidence、記憶或其他永久 Artifact 中保存秘密。
- 回顯秘密是否符合特定前綴或長度。
- 讓 Agent 直接取得或傳遞券商憑證。
- 把專用 OpenAI key 與交易、研究或開發用途共用。

CLI 可以判斷秘密是否存在，但只能回傳「可用／不可用」。

秘密、憑證、Capability Token、個人帳號或未去識別的通知內容一旦進入任何非秘密通道，就視為可能外洩，只能由 Owner 撤銷並重新產生。
