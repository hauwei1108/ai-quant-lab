# 每日組織記憶 Workflow

## 目的

讓每個 Agent 在決策前取得時間安全、來源可驗證的歷史經驗，並在完整週期後把 Review 已核對的結果整理成待驗證教訓；不讓 Memory 取代任何投資或治理決策。

## 盤前召回

1. Memory Agent 讀取本次 Context、活動 Rules 與 `rules/memory-governance.md`。
2. 以決策前時間執行 `memory index --as-of <含時區時間>`。
3. 依本次商品、候選策略、Market／Portfolio任務與可用 Regime 資訊執行 `memory recall`。
4. 將 Recall Artifact 與相關來源交給接收 Agent，明確列出事實、推論、矛盾與未知事項。
5. Market Agent 仍獨立判斷 Regime；Portfolio Agent 仍依當日Signal、策略資格、持倉、資金與Risk邊界決策。

## 盤後保存

1. 等待Broker對帳、Review與當次交易證據驗證完成；未完成週期不得提出跨日教訓，不要求全Repository Audit。
2. 以週期完成時間重新執行 `memory index`，保存當日新 Artifact。
3. Memory Agent 只對重複現象或具有明確證據的問題建立 `proposed` Lesson。
4. 使用 `memory propose` 驗證來源、截止時間及無權限效果後封存。
5. 將策略／Regime問題交給 Validation或Research；營運問題交給Review；治理矛盾交給Governance Review。

## 停止條件

- Index或來源SHA-256不符。
- 來源時間不明或晚於知識截止時間。
- Recall混入未來資料。
- Lesson要求改變Policy、Strategy Lifecycle、Portfolio、Risk、Execution或Broker權限。
- 週期未完成、對帳失敗、Review未核對或當次必要證據驗證失敗。
