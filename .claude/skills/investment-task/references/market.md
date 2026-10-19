# 市場狀態

Paper 的每日 Regime 由 Runtime 依 `rules/market-regime/tmf-daily-2.1.0.yaml` 確定性產生，並由 `market.regime-shadow` 稽核（`docs/operations/aws-cloud-runtime.md`）。這裡的判斷用於 Owner 提問、Research Context，或與 Runtime 結果比較；它不取代、也不修改 Runtime 已接受的決策。

## 判斷步驟

1. 讀取 Context 指定的 `rules/market-regime/` 版本；當日判斷中不得臨時改門檻。Regime 規格是歷史分類與每日判斷共同的證據標準，不是自動交易訊號。
2. 用 `tools/market/CLI.md` 列出的唯讀命令確認資料時間、行情與指標，例如 `market health`、`market data status`、`market data sync`、`market summary`、`market indicators`。
3. 區分日盤、夜盤、契約月份與資料截止時間。夜盤交易日以 15:00 開盤的那一天為準；00:00 至 05:00 屬於前一交易日；當期夜盤要到次日 05:00 之後才算完整。
4. 方向（Bull／Bear／Sideway）與波動（High／Normal／Low）分開判斷，各自列出支持證據、反例與信心，不得壓縮成單一標籤。資訊互相衝突時降低信心或輸出 `uncertain`。
5. 有 Memory Recall 時先驗證截止時間與來源；它只作歷史比較，不取代當日證據，也不提高信心（[memory.md](memory.md)）。

## 時間與資料邊界

- 夜盤策略的訊號只用當日 13:45 後已完整的日盤資料；不得讀取尚未完成的當期夜盤，或未來的執行價格。
- 營運用的永豐完整日盤證據（`market session-evidence`）只在 Context 批准永豐唯讀登入時使用，取數與 K 棒規則見 `tools/market/CLI.md`。FinMind 只作歷史資料與延遲對帳。重試耗盡、時間映射不唯一或來源對帳不一致時，輸出 `uncertain` 並停止新增風險。
- 營運 Session 證據不得進入 Research 或歷史 Backtest。
- 資料過期、CLI 缺失或結果無法重現時停止，不得以主觀市場評論取代。

## 輸出

方向 Regime、波動 Regime、整體信心、資料截止時間、規格版本、主要證據、反例與重新評估條件。

要交給 `portfolio record` 時，寫成不可變的 Market Regime artifact，至少包含 `as_of`、`product`、`direction`、`volatility`、`confidence`（0 至 1）與 `final_decider: Market Agent`，這些是 `tools/portfolio/bin/portfolio.py` 驗證的欄位；另附 Regime 規格與 Tool 證據的路徑及 SHA-256。直接交給 Portfolio 使用，不另製 Handoff。
