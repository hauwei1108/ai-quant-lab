# Tool 與 CLI 邊界

1. Agent 只能透過已登錄的 CLI 使用外部投資、資料、風控、券商與報告能力。唯一通知例外是人類批准且已驗證的OAuth Connector；它只能傳送Report CLI已建立的去識別Outbox，成功後必須由Report CLI保存不可變送達回執。
2. CLI 只做資料、計算、驗證、風控、券商操作與報告輸出。
3. CLI 不得自行選策略、決定方向、口數或資金。
4. Agent 不得因 CLI 缺失而直接呼叫 API、SDK、資料庫或臨時腳本。
5. 每個 CLI 必須定義輸入、輸出、Exit Code、錯誤與副作用。
6. 變更狀態的命令必須支援 `--dry-run` 或等價預覽。
7. Broker CLI 必須支援冪等、取消、查詢、對帳與 Kill Switch。
8. 通知Connector不得接收正常作業內容、投資訊號、帳號、Email地址、秘密或未經Report CLI驗證的自由文字；Connector失敗時保留Outbox，不得繞過或宣稱送達。
