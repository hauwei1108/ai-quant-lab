---
tool_gap_id: backtest-sideway-mean-reversion-20260723
task_id: tx-regime-strategy-library-research-2026-07-23
created_at: 2026-07-23T23:44:00+08:00
reported_by: Backtest Agent
status: resolved
severity: blocking
resolved_at: 2026-07-24T00:04:40+08:00
resolved_by: Platform Tool Developer
---

# Backtest CLI 缺少 Sideway Mean Reversion 能力

## 已確認能力

缺口建立時 `backtest health` 顯示 Engine 尚未支援：

- `tx-trend-following`
- 歷史二維 Regime 標記
- 趨勢策略的參數、成本與 Validation

## 缺少能力

尚未支援 `tx-sideway-mean-reversion` 0.2.0 所需的：

- rolling mean、rolling standard deviation 與 z-score
- 有狀態的進場、均值退出、停損、最長持有期間
- 同一策略的多單與空單獨立統計
- 完整往返交易數、勝率、平均持有天數與退出原因
- Mean Reversion 專用 Validation Config 與證據檢查

## 影響

Candidate 可以登錄為 `idea`，但不得回測、升級、交給 Portfolio、Paper 或 Live。

## 正確處理

停止 Backtest 步驟。不得用 Notebook、臨時 Python、直接匯入模組或改用第三方 API 假裝完成。

## 解決條件

另開平台開發任務，先更新 Backtest CLI 契約與測試，再實作可替換、可稽核的 Mean Reversion Engine。完成 Tool 驗證後，重新從 Backtest Agent 接手，不修改已封存的 Candidate 與 Validation Plan。

## 解決證據

- Backtest Engine 1.4.0 已支援 `tx-sideway-mean-reversion`。
- 已實作 rolling mean、樣本標準差、z-score、有狀態進出場、完整往返交易與退出原因。
- 已限制 Config 只能使用 Candidate 事前凍結的參數空間。
- 已建立 Policy 2.0 所需的基準、Walk Forward、參數穩定性與成本壓力 Config。
- 單元測試已覆蓋無未來資訊、禁止同期間反手、持有上限、雙向往返與零禁止 Regime 曝險。
- Tool 驗證不等同策略通過；正式績效仍等待 Backtest Agent 執行。
