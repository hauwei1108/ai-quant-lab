# 前瞻 Shadow Observation Workflow

## 目的

在不送單、不模擬成交、不變更策略生命週期的前提下，累積策略凍結日之後的前瞻證據。

Shadow Observation 是研究觀察，不是 Paper Trading，也不是正式 Validation。既有 Validation 結果不可覆寫；若未來證據達到重新驗證門檻，必須建立新的 Validation Plan 與新的 Validation ID。

## 權限

- Market Agent：只以 Market CLI 檢查及同步資料。
- Backtest Agent：只以 Backtest CLI 使用事前固定 Config 執行前瞻觀察。
- Validation Agent：僅在觸發重新驗證門檻且人類批准後，建立全新的 Validation Cycle。
- Portfolio Agent、Execution Agent、Risk Tool、Broker Tool：不參與本 Workflow。

## 每日流程

1. 讀取 `workspace/observations/<strategy-id>-<version>.yaml`。
2. 以 `market data status --product TX` 確認最新不可變資料分區。
3. 若資料尚未超過 `prospective_start`，記錄 `waiting_for_new_data`，不得執行空的 Backtest。
4. 若有新的完整交易日資料，使用狀態檔指定的固定 Config 呼叫 `backtest run`。
5. 不得改參數、縮短失敗期間、刪除虧損交易或改變 Regime 規則。
6. 將當日 Run ID、資料截止日、完整往返交易數與主要績效寫入 `workspace/observations/runs/`。
7. 若沒有新資料，記錄 `no_new_complete_session`；週末與休市日不視為 Tool Gap。
8. 若 CLI 缺少能力或回傳非預期錯誤，寫入 `workspace/tool-gaps/` 並停止該步。

## 重新驗證觸發條件

同時滿足下列條件時，只能提出「建立新 Validation Cycle」的待批准事項：

- 自 `prospective_start` 起至少 252 個完整交易日。
- 至少 10 次完整往返交易。
- Strategy Library 檔案 SHA-256 與凍結值完全一致。
- 沒有禁止或 uncertain Regime 曝險。

達門檻不代表策略自動通過；原本 `needs_revision` 永遠保留，且原固定歷史時間窗交易次數不足的事實不會因等待而消失。
