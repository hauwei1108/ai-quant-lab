---
handoff_id: research-to-backtest-tmf-bull-low-carry-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:44:19+08:00
from_agent: Research Agent
to_agent: Backtest Agent
status: ready_for_registration_and_exploratory_backtest
requires_human_approval: false
---

# TMF Bull Low Carry研究交接

## 候選

- Strategy：`tmf-bull-low-prior-day-carry-intraday 0.1.0`
- Engine：`tx-prior-day-carry-intraday`
- Regime：只允許`Bull × Low`
- 角色：`regime_specialist`

## 研究理由

現行TMF Carry明確禁止Low波動；本候選只補足Bull Low。使用同一個已驗證的前一日訊號、次日open-to-close、明確近月契約及收盤歸零規則，不新增隔夜風險。

## 固定設計

- Baseline：126日參考、10／90分位、單邊4點。
- 現實成本：單邊8點。
- 參數鄰域：5／95及15／85。
- 極端成本：單邊12點，只作資訊。
- 先檢查Baseline；失敗即依Plan短路。

## 邊界

同家族及TMF歷史已被查看；結果只能探索，不得宣稱獨立OOS或直接取得Paper資格。Backtest Agent不得修改Regime、參數空間、門檻或角色。

