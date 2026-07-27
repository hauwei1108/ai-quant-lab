---
handoff_id: review-to-research-tx-directional-carry
task_id: research-tx-directional-carry-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T18:45:00+08:00
from_agent: Review Agent
to_agent: Research Agent
status: accepted
requires_human_approval: false
authorization: workspace/decisions/2026-07-24-next-strategy-research-mandate.md
---

# 期限結構研究的下一個獨立假設

Calendar Spread 極值收斂已明確失敗，不得再以參數微調延續。

Research Mandate A 尚有一個不同問題未驗證：近次月曲線所代表的 carry 狀態，是否能預測「下一期 near 期貨的方向報酬」，而不是預測兩腿價差收斂。

Research Agent 可建立新的策略 ID 與事前固定 Candidate，但必須：

- 與 `tx-term-structure-carry` 分離生命週期及 Validation。
- 延用版本化 Product Spec、到期安全與持有腿缺價零容忍。
- 不將 0.2.0 中損失較少的參數移植成事後最佳化。
- 先定義方向、訊號、成本、Regime、換月及失敗門檻，再擴充 Backtest CLI。
- 若此第二個獨立期限結構假設也失敗，停止 A 的歷史策略搜尋並交由人類決定是否改選盤中資料或維持現金。
