---
tool_gap_id: report-failed-validation-20260724
created_at: 2026-07-24T18:22:00+08:00
reported_by: Review Agent
task_id: backtest-validate-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:24:00+08:00
---

# Report CLI 無法輸出完整性短路拒絕

`report validation --validation val-d2851724c33340fa1a29 --cycle 2026-07-24` 回傳 `baseline_missing`。

Validation 已合法以 failed Run 短路為 `rejected`，沒有績效、Walk Forward、參數或成本結果。Report CLI 必須：

- 接受 `short_circuit_reason=integrity_failure`。
- 以 failed baseline Run 為證據。
- 明確寫出完整性錯誤與未執行群組。
- 不顯示或推測不存在的報酬、Sharpe、Drawdown。
- 保持一般成功 Backtest Validation 報告行為不變。

## 解決結果

- Report CLI 接受並驗證 `failed_baseline_run`。
- 報告會列出錯誤、日期、契約、缺失腿與未執行群組。
- 報告明示績效不存在且不得推測。
- 一般 Validation 報告行為維持不變。
- Report 測試 6/6 通過。
