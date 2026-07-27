---
handoff_id: research-to-backtest-price-shock-intraday-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T13:28:36+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: ready_for_registration_and_exploratory_backtest
requires_human_approval: false
---

# TMF 價格衝擊日內反轉已完成事前選擇

## 使用的資料與 Tool

- Research Context：`workspace/context/autonomous-research-operations.yaml`
- Memory Index：`memory-index-10d7664b777cc1badd24`
- 主要 Recall：`memory-recall-8d68ad369672034510ab`
- Strategy List Run：`112828f3618b43b3b83542aaa9ffab75`
- Market Status Run：`3cebf082ccc04cc4b710d8aa55a3bc53`
- Market Curve History Run：`de4be733ba664f6cb3084871433e441e`
- Candidate：`workspace/candidates/tmf-prior-day-price-shock-intraday-reversal-0.1.0.yaml`
- Assessment Plan：`workspace/research/cycles/research-20260727-price-shock-intraday/exploratory-assessment-plan.yaml`

## 結論與證據

- 在任何新 Engine 回測前，已選定 `Bull × Normal/High`、126日參考、85%衝擊分位、20日ATR與1.0波幅比。
- 既有Regime證據有160筆適用觀察；Sideway確定波動證據為0，因此沒有選擇Sideway版本。
- 基準失敗時必須停止其餘成本與參數Run，不得用變體救回。

## 風險與假設

- 同一歷史已被研究團隊看過，`evaluation_use=prospective_required`；不得呼叫正式歷史Validation。
- Engine完整性通過不代表策略有優勢。
- 現行Carry Experimental Paper、Risk、Broker與Live均不受影響。

## 未完成事項

- Candidate尚未由Strategy CLI登錄。
- 尚未執行任何新Backtest。

## 接收者下一步

1. 使用`strategy register`登錄Candidate。
2. 先執行Baseline；只有全部基準硬Gate通過才執行cost8與三個單因子變體。
3. 將完整Run及停止理由交給Validation Agent。
