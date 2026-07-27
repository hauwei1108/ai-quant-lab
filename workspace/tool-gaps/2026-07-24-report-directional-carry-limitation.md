---
tool_gap_id: report-directional-carry-limitation-20260724
created_at: 2026-07-24T18:53:00+08:00
reported_by: Review Agent
task_id: backtest-validate-directional-carry-0.1.0-2026-07-24
status: resolved
severity: reporting
---

# Validation Report 誤用主力契約限制文字

首次產生 `tx-directional-carry 0.1.0` 報告時，Report CLI 使用通用文字「每日最大成交量契約換月可能包含不可交易跳動」，但本策略 P&L 實際使用事前明確 near 契約。

## 處置

- 原始不可變報告保留，不覆寫。
- Report CLI 已依 Backtest Artifact 的 `data_method` 分流限制文字。
- Directional Carry 後續報告會明示使用明確 near settlement、沒有每日主力替換，但結算價仍不保證可成交。
- 已增加回歸測試，Report 測試 7 項全部通過。
- Review Addendum 明確更正本次報告的限制敘述。
