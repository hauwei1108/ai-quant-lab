---
tool_gap_id: tmf-breakout-confirmed-reversion-paper-runtime-20260727
created_at: 2026-07-27T12:10:34+08:00
reported_by: Validation Agent
task_id: autonomous-strategy-research
status: identified_not_approved_for_platform_work
severity: blocking_future_paper_only
---

# TMF Breakout與Confirmed Reversion缺少Paper Runtime

## 缺少能力

目前`strategy evaluate`沒有可在Paper Workflow中執行下列Engine的Signal Runtime：

- `tx-high-volatility-breakout`
- `tx-sideway-confirmed-reversion`

現有Engine可由`backtest` CLI產生歷史探索證據，但不能直接等同每日Agent可呼叫的策略訊號。兩個策略又需要跨日狀態，與目前`end_of_day_flat`的TMF Experimental Paper Context不相容。

## 未來所需CLI契約

- `strategy evaluate`必須依版本化Strategy、Config、Market Regime及截至當下的可用資料，輸出可稽核的方向、明確契約、狀態轉移與現金原因。
- Confirmed Reversion必須保存armed、確認、取消、到期與持倉狀態，不得由Agent在對話中自行維護。
- Breakout必須保存通道、ATR停損、Regime退出與最大持有天數。
- 跨日Paper必須使用新的版本化Context、Snapshot、盤中監控、日夜盤邊界及隔夜風險規則。
- 全部輸出仍須經Portfolio與Risk；Strategy Runtime不得呼叫Broker。

## 當前處置

本輪兩個Candidate均未取得Paper資格，因此不進入平台開發，也不修改目前Paper Context或Automation。只有未來新版本先通過研究閘門，才重新評估是否實作此CLI能力。

