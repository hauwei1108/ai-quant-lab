---
decision_id: directional-carry-prospective-protocol-v2-20260724
created_at: 2026-07-24T20:23:30+08:00
status: implemented
owner: Validation Agent
requires_human_approval: false
---

# 前瞻 Protocol 補綁 Runtime

## 決定

保留原 Protocol v1 不變，建立 v2 Wrapper，完整繼承所有原門檻與決策效果，並額外凍結 Backtest Engine `1.12.0` 的實作及 44 個 Golden Tests 雜湊。

## 原因

原 v1 已凍結策略、Config 與評估門檻，但未凍結執行策略數學的 Runtime。若 Runtime 日後改動，即使策略與 Config 雜湊不變，也可能使前瞻證據不再同質。

## 污染檢查

- 尚未取得 2026-07-24 之後的新完整交易日。
- 本次變更只加入 Runtime 證據綁定，不修改策略規則、參數、成本、門檻、觀察起點或升級條件。
- 原 v1 永久保留，v2 以雜湊引用，不追溯覆寫。

## 後續

任一 Runtime 或 Golden Test 雜湊改變時，Shadow Observation 必須停止；只有建立新版本且證明不是依 post-start 結果選擇修改後才能繼續。
