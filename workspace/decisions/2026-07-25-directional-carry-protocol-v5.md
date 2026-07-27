---
decision_id: directional-carry-protocol-v5-2026-07-25
created_at: 2026-07-25T08:30:00+08:00
owner: Validation Agent
status: recorded
decision_type: prospective_protocol_integrity_revision
---

# TX Directional Carry 前瞻協議 v5

## 結論

在第一個凍結日後完整交易日尚未出現前，以 v5 取代 v4。只更新 Backtest Runtime 與 Golden Test 雜湊，不變更 0.1.0 的投資假設、門檻、成本、開始日或決策效果。

## 證據

- 最新資料仍截至 2026-07-24，凍結日後完整交易日數仍為零。
- Backtest Engine 1.15.0，Golden Tests 50／50 通過。
- Engine 修改只讓 Schema v4 Directional Carry 可使用受限制的 `regime_specialist`；0.1.0 的 `return_seeking` 規則仍需涵蓋所有確定 Regime。

## 權限

本決定不批准重新驗證、Paper、Risk Proposal、Broker Execution 或實盤。
