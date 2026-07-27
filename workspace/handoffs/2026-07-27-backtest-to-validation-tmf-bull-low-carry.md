---
handoff_id: backtest-to-validation-tmf-bull-low-carry-20260727
task_id: autonomous-strategy-research
cycle_date: 2026-07-27
created_at: 2026-07-27T12:46:11+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: exploratory_baseline_failed
requires_human_approval: false
---

# TMF Bull Low Carry回測交接

## 結果

- Baseline Run：`bt-c58efc47ae9869281988`。
- 50筆適用Regime觀察、28筆完整往返。
- 總報酬約-9.15%、Sharpe -1.955、最大回撤約-10.37%。
- 28筆全部為空單，沒有多單，勝率35.71%。
- 禁止、uncertain、隔夜、到期不安全及收盤後部位曝險均為0。

## 短路

依事前Plan，Baseline整體優勢與方向完整性失敗後，停止單邊8／12點成本及5／95、15／85參數變體。這是預先聲明的停止規則，不是結果後刪除不利測試。

## Validation邊界

歷史資料已重用，不呼叫正式`backtest validate`。Validation Agent只能建立探索拒絕與生命週期限制，不得調參或批准Paper。

