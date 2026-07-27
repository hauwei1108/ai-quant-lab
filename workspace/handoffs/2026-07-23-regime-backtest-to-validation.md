---
handoff_id: regime-backtest-to-validation-20260723
task_id: tx-regime-aware-research-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:38:00+08:00
from_agent: Backtest Agent
to_agent: Validation Agent
status: completed
requires_human_approval: false
---

# Regime-aware Backtest 交接

## 結論與信心

Backtest Engine 1.2.0 已完成 `tx-trend-following` 0.2.0 的九組事前測試。結果可重現，資料與 Regime Specification 雜湊均已保存。

## Tool 與主要證據

- 完整期間基準：`bt-f0ae0fd79e15d260f419`
- 2011–2014：`bt-bda742763ecae3e62cac`
- 2015–2018：`bt-3033c4c0d881ffe3f527`
- 2019–2022：`bt-840c53e4f12acfdffdd4`
- 2023–2026：`bt-38e274a88787b992aa5c`
- 參數穩定性：`bt-22bbfbcf4ff282b02422`、`bt-f0ae0fd79e15d260f419`、`bt-1e0e8c4295dc0012f48f`
- 成本壓力：`bt-f0ae0fd79e15d260f419`、`bt-cc7d2df072ebab42d52f`、`bt-658523da7cbc8620c943`

## 初步事實

- 完整期間總報酬 -7.81%、Sharpe 0.03、最大回撤 -47.46%。
- 2011–2022 三個時間窗皆為負；2023–2026 為 +59.88%。
- 三組參數的完整期間總報酬皆為負。
- 禁止與 uncertain Regime 的非零曝險皆為 0。
- 完整期間現金比例為 68.53%。

## 風險與限制

- Regime 閘門增加了進出狀態切換，完整期間訊號切換為 261 次。
- 最大成交量契約換月仍可能含不可交易跳動。
- 價格正規化報酬不等於實際帳戶資金報酬。

## 接收者下一步

嚴格使用 `tx-trend-following-0.2.0-regime-aware` Validation Plan，不得修改門檻或規格。
