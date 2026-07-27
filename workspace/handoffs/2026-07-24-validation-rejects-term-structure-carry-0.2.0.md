---
handoff_id: validation-rejects-tx-term-structure-carry-0.2.0
task_id: backtest-validate-term-structure-carry-0.2.0-2026-07-24
cycle_date: 2026-07-24
created_at: 2026-07-24T18:44:00+08:00
from_agent: Validation Agent
to_agent: Review Agent
status: completed
requires_human_approval: false
---

# 0.2.0 Validation 交接

`tx-term-structure-carry 0.2.0` 決策為 `rejected`。

- Validation：`val-dc3234945353a7bdd998`
- 基準 Run：`bt-0b11d7e76beb78f4deb2`
- 完整期間報酬 -9.37%、Sharpe -1.74。
- 四個 Walk Forward 窗口與 12 個單因子變體全部為負。
- 到期不安全、單腿、缺價、禁止 Regime 與 uncertain Regime 曝險全部為零。
- Strategy 狀態已正式記錄為 `backtested + rejected`，不可投入 Portfolio。

完整性控制通過但經濟假設失敗，不建議對同一機制繼續調參。
