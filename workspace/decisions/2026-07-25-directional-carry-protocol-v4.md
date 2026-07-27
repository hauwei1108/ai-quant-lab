---
decision_id: directional-carry-protocol-v4-2026-07-25
created_at: 2026-07-25T02:19:00+08:00
owner: Validation Agent
status: recorded
decision_type: prospective_protocol_integrity_revision
---

# TX Directional Carry 前瞻協議 v4

## 結論

在第一個凍結日後完整交易日尚未出現前，建立 v4 並立即取代 v3。v4 不變更任何投資假設或前瞻門檻，只固定 Readiness Execution Profile 支援及恢復既有 TX Product Spec 雜湊。

## 證據

- 最新資料仍截至 2026-07-24，凍結後完整交易日數仍為零。
- Backtest Engine 1.14.0，Golden Tests 48／48 通過。
- TX Product Spec SHA-256 恢復為既有歷史 Run 使用的 `2742cf...f563`。
- 新增帳戶 Readiness 閘門只影響是否可進 Paper，不改策略歷史點數或前瞻觀察判定。

## 權限

本決定不批准重新驗證、Paper、Risk Proposal、Broker Execution 或實盤。
