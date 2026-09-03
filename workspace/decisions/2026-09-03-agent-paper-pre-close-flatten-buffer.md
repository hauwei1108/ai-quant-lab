---
decision_schema_version: 1
decision_id: agent-paper-pre-close-flatten-buffer-20260903
created_at: 2026-09-03T14:20:00+08:00
owner: AI Hedge Fund Manager
status: approved
impact_scan_status: completed
unresolved_items: 0
decision_type: recurring_experimental_paper_close_schedule_and_bounded_recovery_correction
decision_source: 使用者確認採用 A，將正常平倉改為 13:43、獨立安全歸零改為 13:44
amends: aws-codex-agent-paper-schedule-20260824
authority_effect: reduce_existing_fixed_daily_simulation_exposure_before_day_close
investment_decision: unchanged_fixed_strategy_or_cash
risk_approval: existing_one_contract_twd_4000_only
execution_authorization: simulation_only
paper_expansion_permitted: false
live_effect: none
---

# Agent Paper pre-close flatten buffer

## Human decision

2026-09-03 的日常 Experimental Paper 在 13:45 才開始執行正常平倉。Risk 與 Broker 處理完成時日盤已收盤，模擬平倉單成為下一交易時段的預約單，13:46 無法證明零部位。

Owner 選擇把固定策略日常 Paper 的正常平倉提前至 13:43，並把獨立安全歸零與對帳提前至 13:44。兩次處理都必須在 TAIFEX 日盤 13:45 收盤前開始；不得再把市場收盤時間當成開始送單時間。

Owner 另選擇在 2026-09-04 執行一次延後 recovery Paper：舊模擬預約單於日盤開盤成為終態並驗證零部位後，08:50 執行 Agent 決策、09:10 啟動 session、09:11 取得恢復日 opening observation、09:12 最早進場。該日交易只驗證排程、決策、Risk、Broker、Order、Fill、持有與 EOD，不得列入策略正式績效；完成後移除臨時時間並恢復正常日常 Paper。

## Boundary

- 僅修改既有 TMF 日盤、固定 `tmf-foreign-options-agreement-only@0.1.0` 的日常 Experimental Paper 收盤時間。
- Simulation only；Live 保持關閉。
- 最多一口、最大計畫損失 TWD 4,000、停損、Risk 與策略判斷均不變。
- 原平倉單只有在券商已驗證取消後，安全程序才可使用同週期唯一的 `recovery-exit` 冪等鍵再平倉一次；原單仍等待、已成交或狀態不明時不得建立補救單，也不得建立第二個 recovery key。
- 一口 Simulation 預約單的一般取消若仍未成為終態，可用永豐官方減量介面將唯一剩餘口數減掉一次；操作後仍須外部刷新確認 cancelled、filled 或 rejected，否則不得進入補救平倉。
- Simulation Recovery Gate 只阻止 Paper 啟動、新風險與排程，不阻止修復程式發布。發布時必須先證明四個日常 timers disabled／inactive、所有 Paper services idle、Live stopped，且發布成功或回滾後 Gate 都保持存在；零部位與對帳完成前仍不得啟用 Paper。
- Paper container／Host Broker 的健康告警只反映服務是否真的健康；Recovery Gate 或模擬排程安全暫停不是容器故障，不得單獨把 `PaperContainerHealthy` 設為 0。Live 停止告警與交易 Gate 不變。
- 不修改 Qualification Trial、夜盤、商品、策略選擇或交易權限。
- 發布後只有在確認既有委託終態、零部位、外部對帳及 Recovery Gate 完成後，才可恢復四個日常 Paper timers。
