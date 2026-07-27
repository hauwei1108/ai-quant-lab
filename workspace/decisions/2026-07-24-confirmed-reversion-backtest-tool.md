---
decision_id: confirmed-reversion-backtest-tool-20260724
created_at: 2026-07-24T00:28:32+08:00
owner: AI Hedge Fund Manager
status: adopted
decision_type: platform_tool_expansion
---

# 待決策：擴充 Confirmed Reversion Backtest Tool

## 建議

批准獨立平台開發任務，為 Backtest CLI 增加 `tx-sideway-confirmed-reversion` 的 armed state、Regime 持續性與反轉確認能力。

## 證據

- 0.2.0 的失效不是單一參數問題：Sharpe、跨窗與成本韌性均不足。
- Review Agent 提出的新方向改變進場結構，不採用事後最佳 Lookback 30。
- Candidate 0.1.0 已登錄為 `idea`，Library SHA-256 為 `af5eabec70c68e029957cdd3abd665fb6e821056c60660cb79070daac903dc8d`。
- Engine 1.4.0 尚無 armed state 與確認穿越能力。
- Tool Gap：`backtest-confirmed-reversion-state-machine-20260724`。

## 風險與替代方案

- 新 Tool 實作錯誤可能污染狀態、確認時點或成本計算，必須先建立單元測試與無未來資訊測試。
- 新策略由既有歷史結果啟發，後續 Validation 必須揭露資料重用與多重測試風險。
- 替代方案是停止此 Idea，等待新的未見資料；不得用既有 Engine 近似。

## 批准後影響

只增加研究與驗證能力，不增加 Risk、Broker、Paper 或 Live 權限，也不代表策略有效。

## 人類決定

2026-07-24 使用者明確同意擴充 Backtest CLI，加入 Confirmed Reversion 狀態機。批准不包含正式策略回測、Validation、Risk、Broker、Paper 或 Live。
