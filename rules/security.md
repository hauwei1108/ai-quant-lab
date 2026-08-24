# 機密規則

交易 Runtime 唯一允許由執行環境提供的秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

隔離的 AWS Agent Paper decision container 有一個額外例外：

- 專用 `OPENAI_API_KEY` 只可存在 AWS Secrets Manager `/ai-quant-lab/paper-decision/OPENAI_API_KEY`。Host 只可透過 stdin 將它交給固定版本的官方 `codex-responses-api-proxy` companion container；官方 Codex CLI container 本身不得取得 key。
- Proxy 與 Codex container 都不得掛載 Broker socket、Shioaji／FinMind secrets、SQLite、AWS credentials 或 Live capability；兩者只共用當次 container network namespace。EC2 Metadata hop limit 必須維持 1，Codex shell 子程序必須排除 `OPENAI_API_KEY`、`AWS_*`、`SHIOAJI_*` 與 `FINMIND_TOKEN`。
- 交易 Runtime、GitHub Actions、其他 Action 與一般 Agent 不得取得此 key。key 不得放在 Docker command line、Repository、log 或 Paper 決策輸出。

## Codex 開發憑證例外

`workspace/decisions/2026-08-24-bounded-codex-development-aws-access.md` 批准唯一專用 IAM User `ai-quant-lab-codex-development` 持有一把長期 AWS Access Key，讓 Codex 的一般 AI Quant Lab 雲端開發不需每次互動式 SSO。此例外的完整邊界如下：

- Key 只可存於目前 Windows 使用者的 Credential Manager／DPAPI，並由 AWS CLI profile `ai-quant-lab-codex-development` 的 `credential_process` 在程序記憶體中讀取。
- Key 不得進入 AWS shared credentials 明文檔、環境變數、命令列、Git、Repository、聊天、程式碼、日誌、報告、交接、SQLite、截圖、QA Evidence、Memory、Runtime、GitHub Actions 或 Codex decision container。
- IAM User 必須同時使用 `deploy/aws/codex-development-access.yaml` 的同一份 managed policy 作為 grant 與 permissions boundary；不得另附其他 policy、group、permission boundary 或 Console Password。
- 明確拒絕 IAM／Access Key 管理、Secret 值、KMS decrypt、AssumeRole、Federation、SSM SendCommand／StartSession、Account／Organizations、Stack Policy／Stack delete、S3／ECR policy exposure，以及 Paper／Live、Broker、Risk、Execution 或任意 Shell。
- DPAPI 寫入或專用 profile 驗證失敗時，建立 Key 的工作必須立即停用並刪除該 Key。輪替期間以外同時最多一把 Active；疑似外洩、Windows 使用者遺失、邊界驗證失敗或不再需要時立即撤銷。

此例外授予有界 AWS 開發能力，不授予投資、Paper、Live、Risk、Broker 或 Execution 權限，也不改變交易 Runtime 的 Secret 注入與隔離設計。

## Owner 憑證交付例外

為讓 Repository Owner 在不位於執行主機旁時完成登入、復原或憑證管理，授權 Operator Agent 在目前任務需要時自主執行下列工作，不需逐筆再次取得批准：

- 從正式 Secret Store 或登入流程取得並交付一次性或長期秘密，包括密碼、MFA 備援碼、API Key、Access Key、券商憑證、OpenAI key、OAuth／SSO device code 與其他 Capability Token。
- 直接交付到目前與 Repository Owner 的私人 Codex Thread。
- 透過正式控制面寄到預先登記且可驗證的唯一 Owner Email；聊天中臨時提供或無法由正式控制面驗證的地址不得使用。

此例外只允許 Owner 取回憑證，不授予 Paper、Live、Risk、Broker、Execution、AWS 或其他外部能力，也不改變 Runtime 的 Secret 注入與隔離設計。秘密只可在交付所需期間短暫存在於程序記憶體或 stdin；不得放入命令列參數、環境變數、Git、Repository、程式碼、日誌、報告、交接、SQLite、截圖、QA Evidence、Memory、暫存匯出或其他永久 Artifact。交付失敗或收件身分無法驗證時必須停止，不得改寄其他地址或通道。

其他狀態不得放入環境變數。

禁止：

- 建立或讀取 `.env`
- 除 Owner 憑證交付例外外，在聊天中輸出秘密
- 在報告、交接、日誌、Git 或其他永久 Artifact 中保存秘密
- 回顯秘密是否符合特定前綴或長度
- 除 Owner 憑證交付例外外，讓 Agent 直接取得或傳遞券商憑證
- 把專用 OpenAI key 與交易／研究／開發用途共用

CLI 可以判斷秘密是否存在，但只能回傳「可用／不可用」。
