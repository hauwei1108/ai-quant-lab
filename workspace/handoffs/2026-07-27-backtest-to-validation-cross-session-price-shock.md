---
handoff_id: backtest-to-validation-cross-session-price-shock-20260727
task_id: research-tmf-cross-session-candidate-2026-07-27
created_at: 2026-07-27T23:48:04+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: exploratory_evidence_ready
requires_human_approval: false
---

# TMF價格衝擊跨Session回測交接

## 證據

- Strategy Register Run：`19fc52acf0dc4e299edacbbaecb99715`。
- Backtest Run：`bt-9ecaccc124f367615728`；CLI Run：`ac61a9f27e3343e188b34e8606119b2b`。
- Strategy Transition Run：`4acb4972b6ac42d68d856167c56f1105`；生命週期只到`backtested`。

## 結論

完整性、整體報酬、Sharpe、回撤與活動量均通過，但相較05:00平倉的跨Session增量損益為`-3,637`點，未通過事前要求大於0的核心門檻。最大閉市逆向變動`1,855`點，最大跳空停損滑價`1,160`點。

依凍結Plan短路，未執行Cost8、Cost12、Shock90、Reference63與Stop250。

## 接收者下一步

保存`exploratory_rejected_no_incremental_edge`判定；不得呼叫正式Validation、Risk或Broker，也不得建立Experimental Paper資格。
