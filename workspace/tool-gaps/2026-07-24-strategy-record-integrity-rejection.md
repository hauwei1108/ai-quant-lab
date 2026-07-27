---
tool_gap_id: strategy-record-integrity-rejection-20260724
created_at: 2026-07-24T18:19:00+08:00
reported_by: Validation Agent
task_id: backtest-validate-term-structure-carry-2026-07-24
status: resolved
severity: blocking
resolved_at: 2026-07-24T18:22:00+08:00
---

# Strategy CLI 無法記錄 Idea 階段的完整性拒絕

## 事件

- Failed Backtest Run：`bt-86d88d6c275719372f3e`
- Validation：`val-d2851724c33340fa1a29`
- Decision：`rejected`
- Gate：`integrity`
- 原因：`held_leg_price_missing`

`strategy record-validation --dry-run` 回傳 `validation_stage_invalid`，因策略尚未成為 `backtested`。

## 所需治理

當且僅當 Validation Artifact：

- `decision = rejected`
- `short_circuit_reason = integrity_failure`
- 策略 ID／版本完全一致
- 證據包含同版本 failed Backtest Run

Strategy CLI 應允許在 `idea` stage 記錄拒絕，stage 保持 `idea`，並明確標記不可供 Portfolio 使用。不得把 failed Run transition 成 `backtested`，也不得升級生命週期。

## 解決結果

- Strategy CLI 會驗證 integrity check、Validation 與 failed Run 的策略／版本、位置及 SHA-256。
- 只有 `rejected + integrity_failure + failed Run 無績效` 可在 `idea` 記錄。
- 記錄後 stage 保持 `idea`，`integrity_rejected_before_backtested=true`，Portfolio eligibility 為 false。
- 一般 rejected、needs_revision 與 validated_candidate 仍必須先完成 backtested。
- Strategy 測試 6/6 通過。
