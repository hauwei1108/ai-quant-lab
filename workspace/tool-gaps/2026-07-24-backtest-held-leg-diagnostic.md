---
tool_gap_id: backtest-held-leg-diagnostic-20260724
created_at: 2026-07-24T18:14:00+08:00
reported_by: Backtest Agent
task_id: backtest-validate-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:15:00+08:00
---

# Backtest 完整性錯誤缺少定位證據

## 事件

事前 Plan 完成後，首次正式基準回測：

```text
backtest run --strategy tx-term-structure-carry --version 0.1.0 --data TX --config workspace/validation/configs-term-structure/tx-carry-2012-2026.yaml
```

回傳 `held_leg_price_missing`，未產生績效或 Run Artifact。

## 問題

錯誤契約沒有回傳：

- 訊號日期與下一評價日期。
- 持有的 near／next 契約。
- 缺少哪一腿。
- 當日與下一日的可用契約。

Backtest Agent 因此無法判定是資料完整性失敗、非預期換月，或引擎狀態錯誤，也不得直接讀原始資料繞過 CLI。

## 必要修正

Backtest CLI 的 `CliError` 與 `held_leg_price_missing` 必須回傳不含秘密的結構化 `details`，並以固定測試驗證。不得使用 close、新月份、補值或未來資料讓回測通過。

## 解決結果

- `CliError` 現在保留結構化 `details`。
- `held_leg_price_missing` 會回傳評價日期、near／next 契約、缺失腿及當日可用結算價契約。
- Backtest 測試 32/32 通過。
- 未改變 Candidate、Config、Plan、選約、結算價、補值或完整性停止規則。
