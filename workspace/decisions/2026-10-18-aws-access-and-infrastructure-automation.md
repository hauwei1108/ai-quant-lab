# AWS 存取與全自動基礎設施變更

本決定取代 `workspace/decisions/2026-08-24-bounded-codex-development-aws-access.md`。舊檔在同一變更中刪除，歷史保留在 Git。

## Owner 決定（2026-10-18）

- Owner 表示「我不想要短期sso」。被問到半自動或全自動時，Owner 選擇「我要全自動」，並對先前的決策文件表示「那個我不喜歡」。
- 對開發用長期 Access Key，Owner 決定「保留，繼續用在本機唯讀查詢和快速開發」。
- 在 harness 決定 3 中，Owner 選擇讓互動式 Agent 只能使用開發用 profile，並廢除「Owner 憑證交付例外」。

## 開發用憑證

IAM User `ai-quant-lab-codex-development` 及其唯一一把長期 Access Key 繼續有效，改稱「開發用憑證」。IAM 名稱不更改；Claude Code 與 Codex 都可以使用。

- Key 只存在目前 Windows 使用者的 Credential Manager／DPAPI，由 AWS CLI profile `ai-quant-lab-codex-development` 的 `credential_process` 在程序記憶體中取用。不得進入 AWS shared credentials 明文檔、環境變數、命令列、Repository、聊天、log、SQLite、截圖、QA Evidence、記憶或 Runtime。
- **權限放大（Owner 2026-10-18 決定 3 改選 B）：** Owner 表示「我想的是權限開很大 因為現階段還只是PAPER」，並選擇讓開發用憑證「幾乎什麼都能做，只留 4 條底線」。
- 權限模型因此從白名單改成「預設允許、明確拒絕」：
  - 同一份 `deploy/aws/codex-development-access.yaml` 同時作為 grant 與 permissions boundary；
  - 一般 AWS 服務的讀寫都允許；
  - 4 條底線以 explicit deny 強制執行，任何 allow 都不能推翻。
- **4 條底線：**
  1. **秘密：** 不得讀取 Secrets Manager 秘密值、SSM Parameter 值（含解密），不得直接執行 KMS decrypt（加密 EBS 由 EC2 服務代為呼叫是唯一的技術例外，細節見 `rules/security.md`）。也不得取得能讀到秘密的主機控制，即 SSM SendCommand／StartSession 與 EC2 Instance Connect／Serial Console。
  2. **永久入口與提權：** 不得建立、修改或刪除 IAM 身分、Policy、Role、Password、Access Key 或 Instance Profile。不得 `iam:PassRole`、AssumeRole、取得 Federation Token，也不得操作 Organizations、Account 或帳單設定。
  3. **Live：** 不得建立、啟動或修改 Live Runtime 資源，也不得觸發 Live 升級路徑。
  4. **不可回復的刪除：** 不得刪除主 Stack，不得修改 Stack Policy／Termination Protection。不得終止 Paper／Live 主機，不得刪除其磁碟、快照或保存 SQLite 營運紀錄的位置。不得讓 S3／ECR 可被外部存取。
- Owner 已知悉並接受：Key 外洩或 Agent 判斷錯誤時，對方能做的事遠多於舊白名單，例如開機器、改一般設定、產生費用；但碰不到秘密、留不了後門、碰不到 Live，也刪不掉營運紀錄。
- 新權限需要更新 IAM，開發用憑證不能改自己的權限，所以套用時由 Owner 在 AWS Console 執行一次。在套用之前，舊白名單繼續有效。
- 輪替採先建立新 Key、驗證、切換，再刪除舊 Key，同時最多一把有效。新 Key 不得經過 GitHub。輪替與撤銷是 Owner 的手動工作（AWS Console）。沿用舊決定的偵測控制：定期以唯讀的 IAM access-last-used 核對最後使用時間、Region 與服務，不符預期就視為疑似外洩。

## 互動式 Agent 可用的 AWS 身分

互動式開發 Agent 只能使用 `--profile ai-quant-lab-codex-development`。`.claude/hooks/guard.py` 擋下以下動作：

- 使用 `ai-quant-lab`（SSO AdministratorAccess）或 `default` profile；
- 未指定 profile 的 `aws` 指令；
- 設定 `AWS_PROFILE`、`AWS_ACCESS_KEY_ID` 或 `AWS_SECRET_ACCESS_KEY`。

AWS MCP 連接器的工具，包含執行程式的 `run_script` 與 `call_aws`，依 Owner 決定 3（改選 B）開放使用，不由守門 hook 拒絕。Owner 連接此連接器時，只能授權開發用憑證所代表的 IAM 身分，或權限不超過它的身分，否則等於繞過 4 條底線。

## 不再使用短期 SSO（2026-10-30 部分取代）

Agent 的工作流程不再要求 Owner 每次完成 AWS SSO 或手機裝置授權。`ai-quant-lab` profile 仍留在 Owner 的電腦上，供 Owner 自行使用，Agent 不使用。2026-10-30 起 AWS MCP 連接器改以 IAM Identity Center 的受限權限集登入（最長 90 天重新登入一次），見 `workspace/decisions/2026-10-30-identity-center-agent-login.md`。

## 全自動基礎設施變更（待實作）

高權限的 CloudFormation 變更改由 GitHub Actions 以 OIDC 短期身分執行：

- 建立 change set、解析內容後直接執行，包含 IAM、刪除或替換資源、Stack 保護設定的變更，**不需要人工 Approve**。
- Owner 已知悉並接受：Agent 判斷錯誤或 GitHub 帳號遭盜用時，IAM 可能在沒有第二道確認的情況下被修改。
- 保留的硬性限制：
  - 只能從 `main` 執行，OIDC trust 綁定 Repository、分支與 environment；
  - 只能操作 ai-quant-lab 的 Stack；
  - OIDC Role 不得讀取秘密值，不得操作 Organizations／Account，不得取得 Paper、Live 或 Broker 控制。

這個 workflow 尚未實作。在它落地以前，開發用憑證邊界以外的基礎設施變更沒有可用路徑，一律 fail closed。建立 OIDC Role 本身需要一次 Owner 手動操作（AWS Console）。

## Owner 憑證交付例外：廢除

Agent 不再從正式 Secret Store 或登入流程取出密碼、MFA 備援碼、API Key、Access Key、券商憑證或其他 Capability Token，交付到對話或 Email。Owner 需要秘密時自行在 AWS Console 或對應服務查看。Runtime 的秘密注入邊界不變，以 `rules/security.md` 為準。

## 不變的部分

- Runtime Release 仍然是明確 dispatch、GitHub OIDC 短期身分與 exact digest；一般 push 不會發布。
- 本決定不授予 Paper、Live、Risk、Broker 或 Execution 權限：`transaction_authority=false`、`live_effect=none`。
