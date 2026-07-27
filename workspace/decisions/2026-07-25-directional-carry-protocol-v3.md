---
decision_id: directional-carry-protocol-v3-2026-07-25
created_at: 2026-07-25T01:59:27+08:00
owner: Validation Agent
status: recorded
decision_type: prospective_protocol_integrity_revision
---

# TX Directional Carry 前瞻協議 v3

## 結論

在第一個凍結日後完整交易日尚未出現前，將前瞻協議升級至 v3。所有原有完成條件、評估門檻、成本、開始日、提前停止規則與決策效果不變。

## 原因

本次平台工作需要讓相同官方到期規則可服務 TMF，並修正 Schema v4 Engine Alias 判斷及商品／點值交叉驗證。這些變更不是依 TX 前瞻結果挑選；目前可用資料仍截至 2026-07-24，凍結後完整交易日數仍為零。

## 證據

- Backtest Engine：1.13.0。
- Backtest Golden Tests：47／47 通過。
- TX Product Spec 只補記既有每點 200 元，凍結 Config 仍為每點 200 元。
- 新協議：`workspace/observations/protocols/tx-directional-carry-0.1.0-prospective-evaluation-v3.yaml`。

## 風險與限制

- Runtime 變更即使不改投資邏輯，也會改變不可變 Run ID，因此舊協議不得繼續冒充現行 Runtime。
- v1、v2 與既有回測證據全部保留，不覆寫。
- 本決定不批准重新驗證、Paper、Risk Tool、Broker Tool 或交易。
