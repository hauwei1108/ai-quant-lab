---
tool_gap_id: backtest-prior-day-carry-intraday-engine-20260725
created_at: 2026-07-25T08:27:00+08:00
reported_by: Research Agent
task_id: waiting-period-completion-goal-2026-07-25
status: resolved
severity: blocking_research
---

# 缺少前一日訊號、次日日內平倉 Backtest Engine

## 缺少能力

目前已登錄 Engine 的方向 Carry 以日盤結算形成訊號並持有至後續日盤，無法嚴格執行「只使用前一個完整日盤資訊、下一交易日日盤開盤進場、同日日盤收盤強制平倉」。

## 所需 CLI 契約

- 新的已登錄 `engine_id: tx-prior-day-carry-intraday`，只做確定性回測與Signal預覽，不做投資判斷。
- 訊號日 `t` 只使用TMF在 `t` 日盤結算以前的相鄰月份期限結構、Regime、流動性與到期日曆。
- 執行日 `t+1` 必須是同商品下一個可驗證完整日盤；使用訊號日明確指定、執行日仍未到期的 near 契約。
- 多單日內P&L為 `close - open`，空單為 `open - close`，開倉與平倉各扣一個 outright side成本。
- 每個執行日結束部位固定為零；`overnight_exposure_observations` 必須為零。
- 缺少執行日 open／close、持有契約、日曆或完整日盤時 fail-closed，不得以主力契約、settlement、補值或未來資料替代。
- Artifact 必須保存訊號日、執行日、明確契約、open、close、方向、兩側成本、Regime、期限結構門檻及隔夜零曝險證據。
- Config 必須限制於Candidate事前凍結的曲線分位、Regime、流動性、到期安全與成本範圍。

## 邊界

本研究步驟停止於Tool Gap，沒有Candidate、Backtest、Validation、Risk、Broker或委託。平台任務完成並通過Golden Tests後，Research Agent必須在新的正式選擇紀錄中建立Schema v4 Candidate。

## 解決紀錄

- Backtest Engine `1.16.0` 已登錄 `tx-prior-day-carry-intraday`。
- Artifact 保存前一日訊號、次日日盤open／close、明確契約、兩側成本、Regime與收盤歸零證據。
- 缺少執行契約open／close時建立無績效完整性失敗，不替換契約或補值。
- Backtest Golden Tests 52／52、Strategy Tests 13／13通過。
- 本Tool Gap解除不代表策略合格；Research Agent仍須先凍結正式Candidate，歷史結果只能作探索。
