---
decision_id: mean-reversion-backtest-tool-20260723
created_at: 2026-07-23T23:46:00+08:00
owner: AI Hedge Fund Manager
status: adopted
decision_type: platform_tool_expansion
---

# 待決策：擴充 Mean Reversion Backtest Tool

## 建議

另開平台開發任務，為 Backtest CLI 增加 `tx-sideway-mean-reversion` 引擎與 Validation 證據，不修改已封存的 Candidate 0.1.0。

## 證據

- Strategy 0.1.0 已在回測前被 Policy 2.0 版本取代；正式待測版本為 Schema v3 的 0.2.0。
- 0.2.0 Strategy Library SHA-256：`403b29598e30374d73c2208f60cef7b7bcfad15682629c22ff73357f9bf861f0`。
- Validation Plan 已在看結果前固定。
- `backtest health` 顯示 Engine 1.2.0 只支援 `tx-trend-following`。
- Tool Gap：`backtest-sideway-mean-reversion-20260723`。

## 風險與替代方案

- 實作錯誤可能造成狀態、持有期間或成本計算污染，必須先有單元測試與無未來資訊測試。
- 替代方案是停止此 Idea 並保持所有 Regime 為現金；不得使用臨時腳本。

## 批准後影響

只增加研究與驗證能力，不增加 Broker、Risk、Paper 或 Live 權限。

## 人類決定

2026-07-23 使用者批准繼續平台 Tool 擴充。批准範圍只包含 Backtest CLI、測試、設定與交接；不包含執行正式策略驗證、Risk、Broker、Paper 或 Live。
