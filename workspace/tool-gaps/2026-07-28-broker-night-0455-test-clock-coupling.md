---
gap_id: broker-night-0455-test-clock-coupling-20260728
created_at: 2026-07-28T07:23:52+08:00
reported_by: Platform Agent
workflow: platform_regression_suite
step: eight_tool_regression
status: open
---

# Broker 夜盤 04:55 測試時鐘耦合

## 現象

8-Tool 全套測試執行 244 項時，`test_tmf_night_force_flat_accepts_fresh_0455_quote` 單獨失敗。測試在 2026-07-28 07:23 執行時動態建立委託，卻固定使用 `2026-07-28T04:55:00+08:00` 行情，因此 Broker 正確以 `paper_market_precedes_order` 拒絕「早於委託」的行情。

## 影響

- 與本次 Risk Monitor、Report Live Readiness 兩項修復無關。
- Broker 正式行為是失敗關閉，沒有放寬時間順序。
- 不影響已通過的 Risk 27 項與 Report 34 項聚焦測試。
- 在此測試夾具改用固定時鐘或與委託一致的固定時間前，不宣稱 8-Tool 全套零失敗。

## 建議修復

另以 Broker 平台測試任務固定委託建立時間與夜盤交易日，保留 `paper_market_precedes_order` 的正式拒絕契約，不得為讓測試通過而放寬 Broker 時序檢查。
