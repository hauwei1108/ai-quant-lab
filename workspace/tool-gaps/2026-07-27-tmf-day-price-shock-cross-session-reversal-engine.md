---
tool_gap_id: tmf-day-price-shock-cross-session-reversal-engine-20260727
created_at: 2026-07-27T23:25:30+08:00
reported_by: Research Agent
task_id: research-tmf-cross-session-reversal-2026-07-27
status: identified_not_approved_for_platform_work
severity: optional_research
---

# 缺少TMF日盤價格衝擊跨Session反轉 Engine

## 研究目的

檢驗既有TMF日盤價格衝擊夜盤反轉在05:00歸零後，若持有同一明確契約跨越05:00至08:45不可交易區間，並於下一完整日盤13:45退出，是否能在承擔跳空、成本與保證金風險後提供正的增量優勢。

這是新持有規則，不得修改或冒用目前`tmf-day-price-shock-night-reversal 0.1.0`。目前策略仍須在05:00歸零。

## 已確認的CLI限制

- `strategy health`只列出四個Signal Runtime Engine，沒有跨越05:00持有至下一日盤的Engine。
- `backtest health`的`tx-day-price-shock-night-reversal`只支援同一夜盤。
- `backtest fingerprint --engine tx-day-price-shock-night-reversal`明確宣告`session: 1500_to_0500_force_flat`、`post_session_position: forbidden`。
- TMF日盤與夜盤資料均可由Market CLI驗證，但資料存在不代表Engine、Risk或Broker已支援跨Session。

## 所需CLI契約

- 新的獨立`engine_id`，不得用Config取消既有Engine的05:00歸零鐵律。
- 只用完整日盤及以前資料形成訊號，固定同一明確near契約，自夜盤15:00持有至下一完整日盤13:45。
- 將損益分為夜盤、05:00至08:45閉市跳空、下一日盤三段，並與相同訊號的05:00歸零基準比較增量優勢。
- 05:00至08:45停損不可執行時，採下一可交易價的保守跳空成交；不得假設停損價必然可成交。
- 週末與長假固定不進場；官方交易日曆無法確認下一完整日盤時維持現金。
- 日夜盤或下一日盤契約改變、到期不安全、明確契約缺價時維持現金或建立不可變Failed Run；不得替換、補值或使用連續契約。
- 保存方向別往返、各Regime曝險、閉市跳空、成本、保證金、最大持有時間及所有退出原因。
- `signal` Runtime必須表達跨Session持倉狀態，且Paper Broker、Risk與監控鏈必須能辨識05:00後仍有合法持倉。
- Golden Tests至少涵蓋無未來資訊、明確契約連續性、週末／長假現金、閉市跳空保守成交、缺價硬失敗、禁止Regime零曝險及下一日盤歸零。

## 本輪處置

本輪只保留Idea Brief並停止正式Candidate、Config、Backtest、Validation與Paper。未經使用者明確要求進入平台開發模式，不修改Tool。即使未來Engine完成，因相同家族歷史已被看過，歷史結果也只能標記`prospective_required`，不得冒充獨立OOS。

## 權限效果

此Tool Gap不改變任何策略生命週期、Experimental Paper、Risk、Broker、Automation或Live權限。
