---
tool_gap_id: backtest-confirmed-reversion-state-machine-20260724
task_id: tx-sideway-review-and-new-hypothesis-2026-07-24
created_at: 2026-07-24T00:28:32+08:00
reported_by: Backtest Agent
status: resolved
severity: blocking
resolved_at: 2026-07-24T00:34:27+08:00
resolved_by: Platform Tool Developer
---

# Backtest CLI 缺少 Confirmed Reversion 狀態機

## 已確認能力

`backtest health` 顯示 Engine 1.4.0 目前支援：

- `tx-trend-following`
- `tx-sideway-mean-reversion`
- 歷史二維 Regime 標記
- 開倉後的持有與退出狀態

## 缺少能力

`tx-sideway-confirmed-reversion` 0.1.0 額外需要：

- 連續適用 Regime 日數計數
- 無部位時的 `armed_long`／`armed_short` 狀態
- armed state 至少跨一期後的 z-score 穿越確認
- armed state 到期、Regime 失效、停損邊界與跨均值取消
- 進場、退出及重新 armed 不得同期間合併
- armed 次數、確認進場率、取消原因與完整往返證據
- Candidate `parameter_constraints` 驗證

## 影響

Candidate 可以維持 `idea`，但不得回測、升級、交給 Portfolio、Paper 或 Live。

## 正確處理

停止 Backtest。不得將現有 Mean Reversion Engine 當成等價能力，也不得用臨時程式產生績效。

## 解決條件

另開平台開發任務，先凍結 Confirmed Reversion CLI 契約，再實作狀態機、取消原因、完整交易證據及無未來資訊測試。Tool 驗證完成後重新交回 Backtest Agent，平台開發階段不得執行正式績效回測。

## 解決證據

- Backtest Engine 1.5.0 已支援 `tx-sideway-confirmed-reversion`。
- 已實作 Regime 持續計數、armed long／short、跨期確認、到期與取消原因。
- 已驗證 Candidate 凍結參數空間及數值限制。
- Artifact 保存 state log、armed／確認／取消統計、完整往返與資料重用警告。
- 自動測試覆蓋 Regime 持續、禁止同期 armed-entry、取消優先序、禁止退出同期 re-arm／反手、雙向交易與零禁止 Regime 曝險。
- Tool 驗證不等同策略通過；正式績效仍未執行。
