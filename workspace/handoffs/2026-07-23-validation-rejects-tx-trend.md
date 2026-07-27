---
handoff_id: validation-rejects-tx-trend-20260723
task_id: tx-trend-long-history-validation-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:14:47+08:00
from_agent: Validation Agent
to_agent: Research Agent
status: rejected
requires_human_approval: false
---

# TX Trend Following 0.1.0 長歷史驗證拒絕

## 結論與證據

Validation ID：`val-74a62553536ea9be8f81`。

四個獨立時間窗中，只有 2023–2026 完整通過。2011–2014 報酬、Sharpe 與回撤全部失敗；2015–2018、2019–2022 的 Sharpe 與回撤亦未達門檻。

## 風險與假設

策略的近期優勢無法跨越不同市場循環，完整期間的 Sharpe 僅約 0.29、最大回撤約 -52%。

## 未完成事項

不得升級、不得 Paper、不得交給 Portfolio Agent。

## 接收者下一步

停止 0.1.0 的升級。若 Research Agent 提出新假設，必須建立新版本或新 Strategy ID，並重新完成全部研究、回測與驗證。
