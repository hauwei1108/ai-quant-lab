# Tool 與 CLI 邊界

1. Agent 只能透過已登錄的 CLI 使用外部投資、資料、風控、券商與報告能力。唯一通知例外是人類批准且已驗證的OAuth Connector；它只能傳送Report CLI已建立的去識別Outbox，成功後必須由Report CLI保存不可變送達回執。
2. CLI 只做資料、計算、驗證、風控、券商操作與報告輸出。
3. CLI 不得自行發明或變更策略、方向規則、口數或資金政策；可以確定性執行已批准且凍結的策略與安全規則，不要求 Agent 重複批准機械計算。
4. Agent 不得因 CLI 缺失而直接呼叫 API、SDK、資料庫或臨時腳本。
5. 每個 CLI 必須定義輸入、輸出、Exit Code、錯誤與副作用。
6. 變更狀態的命令必須支援 `--dry-run` 或等價預覽。
7. Broker CLI 必須支援冪等、取消、查詢、對帳與 Kill Switch。
8. 通知Connector不得接收正常作業內容、投資訊號、帳號、Email地址、秘密或未經Report CLI驗證的自由文字；唯一例外是 `rules/security.md` 定義的 Owner 憑證交付，可由正式控制面寄到預先登記且可驗證的唯一 Owner Email。Connector輸入若在送出前被正式Schema拒絕，只可在再次確認同Alert沒有Receipt後更正一次。Connector已接受、結果不明或更正仍失敗時不得盲目重寄，必須保留Outbox且不得宣稱送達。
9. 交易安全關鍵路徑的取消、停損、降低部位、強制歸零與對帳，不得等待Memory、Repository Audit、AI Cost、Research或Live Review；交易或當次必要證據失敗可阻止下一次新風險或發佈，AI Cost超標只通知且全Repository維護狀態不阻止工作，任何非同步結果都不得回寫不可變交易終態。
10. Paper控制面狀態轉移必須先由正式Codex Automation Tool設定精確ID與狀態，再由Report CLI重讀設定並封存Confirmation；本機TOML狀態或Agent文字不得單獨取得新風險權限，該Confirmation不得用於Live。
11. Operational QA只能透過`ops`、`report`及正式Automation控制面取得或產生受限測試證據；不得直接SQL、呼叫第三方API、Risk或Broker。QA判定不得替代Tool Gate，也不得授予Paper擴張或Live權限。
