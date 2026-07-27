# Live 就緒判定 Workflow

## 目的

讓 Validation Agent 與 Portfolio Agent 在每個完整 Experimental Paper 週期後，依實際證據判斷是否已足以向人類提出第一次 Live 批准。沒有固定等待月份或交易筆數；也不得只因短期獲利而通過。

## 執行

1. 讀取活動 Mandate、Paper Context、全部策略狀態、Portfolio Policy及 Experimental Paper Protocol。
2. 驗證所有 Market、Signal、Portfolio、Risk、Authorization、Broker Event、Snapshot、Reconciliation、Report 與 Alert 證據雜湊。
3. 依 `workspace/templates/live-evidence-sufficiency.yaml` 為每個策略及投資組合分別建立schema 3 Assessment，使用`target.type/id/version`明確綁定目標，並分別評估：
   - 策略優勢與 Regime 適配。
   - Paper 成交品質。
   - 已實現與未實現風險行為。
   - 對帳與營運可靠性。
   - 通知與事故處理。
   - 20 萬元帳戶、最新保證金及成本適配。
4. 任一完整性、正式／Paper 隔離、未平倉、對帳或重大異常未解除時，結論只能是 `insufficient_evidence`。
5. 證據仍少但沒有失敗時，結論為 `continue_paper`，明確列出最能降低不確定性的下一個觀察。
6. 六個證據領域均足夠且沒有阻塞時，Agent 建立待驗證 Assessment，並執行：
   `report live-readiness --assessment <assessment.yaml> --context <versioned-paper-context.yaml>`。
   `--context`必須與Assessment的`paper_context.path/sha256`完全一致。使用者或Automation明確指定且通過雜湊驗證的版本化Context優先於全域Selector；Report Tool不得為單次日盤或夜盤驗證切換`active-task.yaml`或`current-task.yaml`，並必須輸出實際Context來源。
7. 策略Assessment只有在Report Tool驗證目標唯一性、Context成員的Library／State／Config／Qualification引用、Protocol成員資格、六個證據領域與全部SHA-256後，才可輸出`recommend_first_live`。
8. 投資組合Assessment只有在Report Tool再驗證全部Context策略成員、Portfolio Policy固定規則、最大入選數、最大總口數、最大計畫風險及Alignment CLI後，才可輸出`recommend_first_live`。Schema 2推斷式Portfolio Assessment最高只能`continue_paper`。
9. 舊式未在Assessment綁定SHA-256的證據，結論最高只能是`continue_paper`。成員重複、目標不唯一或任一引用、Policy、Protocol不一致時一律`insufficient_evidence`並拒絕驗證。
10. Validation Agent與Portfolio Agent只能將`target.type: strategy`的verified結果交給`strategy recommend-live --id <strategy> --version <version> --assessment <verified-result.json>`建立`live_eligible`建議狀態。Portfolio verified結果不得直接修改任何策略生命週期。
11. `recommend_first_live`及`live_eligible`都只是一項建議。第一次 Live、實際入金與 Live Context 必須由人類明確批准；目前 Broker CLI 也沒有正式下單能力。

## 快速但不跳級

- Paper 的目的就是取得歷史回測沒有的真實時間順序與營運證據。
- 可以在少量但資訊充分的交易後提出 Live；不能預先保證需要幾筆。
- 沒有交易的日子仍可驗證資料、現金決策、風控、通知與對帳，但不能冒充成交品質證據。
- 252 個交易日與 20 筆往返保留為長期研究基準，不再是 Experimental Paper 或第一次 Live 的硬門檻。
