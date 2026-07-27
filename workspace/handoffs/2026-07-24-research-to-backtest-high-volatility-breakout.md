---
handoff_id: research-to-backtest-tx-high-volatility-breakout-0.1.0
task_id: prospective-shadow-and-high-vol-breakout-research-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T00:50:00+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: blocked_by_tool_gap
requires_human_approval: true
---

# 交接主旨

交付 `tx-high-volatility-breakout 0.1.0` Idea，等待 Backtest CLI 支援並由人類批准後再設計正式回測。

## 使用的資料與 Tool

- `market data status --product TX`
  - Run ID：`a7d8176591db4af0a75066a1dbada4e1`
  - 資料期間：2010-01-04 至 2026-07-23
- Candidate：`workspace/candidates/tx-high-volatility-breakout-0.1.0.yaml`
- Strategy CLI 登錄 Run ID：`b43348f84a2d42e1a1bb3f39c257175f`
- Strategy Library SHA-256：`cb9ec16aec2396334869a6e31a6bef8990d0154c1ecca3ab0c9f33ec8627ca66`
- 研究報告：`reports/research/2026-07-24-tx-high-volatility-breakout-idea.md`

## 結論與證據

策略只涵蓋 Bull×High 做多及 Bear×High 做空，使用前期 Donchian 突破進場、退出通道與 ATR 追蹤停損離場。假設、規則、參數空間、成本及失效條件已事前固定。

## 風險與假設

- High Volatility 樣本可能稀少，不能將低交易數解讀為通過。
- 歷史資料已有專案層級研究暴露，必須揭露資料重用。
- Backtest Tool 目前不支援此策略，不得以臨時程式繞過 CLI。

## 未完成事項

- Backtest CLI 契約與引擎能力尚未建立。
- 尚未建立 Backtest Plan、Config 或 Run。

## 接收者下一步

收到人類批准後，先由平台模式補齊 Tool Gap；回到投資團隊後，Backtest Agent 才能事前建立測試設計並執行。
