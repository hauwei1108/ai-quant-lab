# 機密規則

交易 Runtime 唯一允許由執行環境提供的秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

隔離的 AWS Agent Paper decision container 有一個額外例外：

- 專用 `OPENAI_API_KEY` 只可存在 AWS Secrets Manager `/ai-quant-lab/paper-decision/OPENAI_API_KEY`。Host 只可透過 stdin 將它交給固定版本的官方 `codex-responses-api-proxy` companion container；官方 Codex CLI container 本身不得取得 key。
- Proxy 與 Codex container 都不得掛載 Broker socket、Shioaji／FinMind secrets、SQLite、AWS credentials 或 Live capability；兩者只共用當次 container network namespace。EC2 Metadata hop limit 必須維持 1，Codex shell 子程序必須排除 `OPENAI_API_KEY`、`AWS_*`、`SHIOAJI_*` 與 `FINMIND_TOKEN`。
- 交易 Runtime、GitHub Actions、其他 Action 與一般 Agent 不得取得此 key。key 不得放在 Docker command line、Repository、log 或 Paper 決策輸出。

其他狀態不得放入環境變數。

禁止：

- 建立或讀取 `.env`
- 在聊天、報告、交接、日誌或 Git 中保存秘密
- 回顯秘密是否符合特定前綴或長度
- 讓 Agent 直接取得或傳遞券商憑證
- 把專用 OpenAI key 與交易／研究／開發用途共用

CLI 可以判斷秘密是否存在，但只能回傳「可用／不可用」。
