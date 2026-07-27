---
handoff_id: research-to-backtest-tmf-multi-strategy-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:06:35+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: ready_for_registration_and_exploratory_backtest
requires_human_approval: false
---

# TMF多策略研究交接

## 週期與範圍

- Context：`autonomous-strategy-research`
- 商品：TMF
- 模式：研究，禁止Portfolio、Risk、Broker與交易

## 正式候選

1. `tmf-sideway-confirmed-reversion 0.1.0`
2. `tmf-high-volatility-breakout 0.1.0`

## 資料與CLI

- TMF完整資料：2024-07-29至2026-07-24。
- 使用既有`tx-sideway-confirmed-reversion`與`tx-high-volatility-breakout` Engine。
- Candidate必須先由`strategy register`登錄，才可依固定Config呼叫`backtest run`。

## 結論與信心

兩者在Regime覆蓋上互補目前Carry；Confirmed Reversion經濟先驗較強，Breakout因TX正式拒絕而信心較低，只適合作嚴格否證。

## 風險與未完成事項

- 歷史資料重用，所有結果只能探索。
- 兩個Engine均為跨日持有，與目前EOD-flat Paper Context不相容。
- Strategy Runtime尚未支援這兩個Engine的Paper Signal。
- 不得依回測結果改寫候選排名、角色、Regime、參數空間或成本。
