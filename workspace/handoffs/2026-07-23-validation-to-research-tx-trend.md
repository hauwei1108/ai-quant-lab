---
handoff_id: validation-to-research-tx-trend-20260723
task_id: tx-trend-validation-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:11:02+08:00
from_agent: Validation Agent
to_agent: Research Agent
status: needs_revision
requires_human_approval: false
---

# TX Trend Following 驗證退回

## 結論與證據

Validation Decision：`needs_revision`。

- 2025H2 與 2026 OOS 的報酬、Sharpe、最大回撤皆通過。
- 三組參數在 2026 OOS 皆為正。
- 單邊成本提高至 8 點後仍為正。
- 兩個時間窗各只有 1 次訊號切換，低於事前最低 3 次。

## 風險與假設

目前高績效可能只是少數長趨勢的結果，樣本不足以證明策略可重複。

## 未完成事項

不得升級為 `validated_candidate`，不得進入 Paper。

## 接收者下一步

累積更長歷史資料，或提出不改變核心假設、但能增加獨立事件樣本的新版 Idea；任何新版必須重新登錄版本並完整重跑。
