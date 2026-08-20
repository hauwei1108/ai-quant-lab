# 機密規則

唯一允許由執行環境提供的秘密：

- `FINMIND_TOKEN`
- `SHIOAJI_API_KEY`
- `SHIOAJI_SECRET_KEY`

GitHub Actions 的唯一額外例外：

- `OPENAI_API_KEY` 只可作為 GitHub Actions Secret 傳入固定版本的官方 `openai/codex-action`。不得傳入 AWS、交易 Runtime、其他 Action 或 Agent 可直接讀取的命令環境。

其他狀態不得放入環境變數。

禁止：

- 建立或讀取 `.env`
- 在聊天、報告、交接、日誌或 Git 中保存秘密
- 回顯秘密是否符合特定前綴或長度
- 讓 Agent 直接取得或傳遞券商憑證

CLI 可以判斷秘密是否存在，但只能回傳「可用／不可用」。
