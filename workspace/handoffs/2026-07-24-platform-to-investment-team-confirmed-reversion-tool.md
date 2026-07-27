---
handoff_id: platform-to-investment-team-confirmed-reversion-tool-20260724
created_at: 2026-07-24T00:34:27+08:00
from: Platform Tool Developer
to: Validation Agent and Backtest Agent
status: ready
---

# Confirmed Reversion Backtest Tool 交接

## 結論

Backtest Engine 1.5.0 已具備 `tx-sideway-confirmed-reversion` 0.1.0 所需狀態能力。Tool Gap 已解除，但策略仍為 `idea`，沒有正式績效或 Validation 結論。

## 固定輸入

- Candidate：`workspace/candidates/tx-sideway-confirmed-reversion-0.1.0.yaml`
- Strategy Library SHA-256：`af5eabec70c68e029957cdd3abd665fb6e821056c60660cb79070daac903dc8d`
- Regime Specification：`tx-daily-two-dimensional` 1.0.0
- Validation Policy：`strategy-validation-policy` 2.0.0

## Tool 證據

- `backtest health` 回報 Engine 1.5.0 與 `armed_state_aware: true`。
- armed 與確認進場至少跨一期；退出、重新 armed 與反手不能在同一期合併。
- state log 保存 armed、確認、取消與退出事件。
- Config 超出凍結參數空間或違反參數限制時拒絕執行。
- Candidate 的資料重用政策會進入 Artifact 與警告。

## 投資團隊下一步

Validation Agent 應先在看結果前固定 Plan 與證據 Config，再交給 Backtest Agent 正式執行。平台開發階段沒有產生任何策略績效。
