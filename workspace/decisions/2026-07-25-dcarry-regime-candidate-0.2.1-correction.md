---
decision_id: dcarry-regime-candidate-0.2.1-correction-20260725
decided_at: 2026-07-25T08:25:00+08:00
owner: AI Hedge Fund Manager
status: recorded
scope: research_integrity
---

# Directional Carry 0.2.1 候選定義修正

## 決定

- 保留已登錄的 `tx-directional-carry 0.2.0`，不得覆寫或刪除。
- `0.2.0` 尚未產生任何績效，僅因 Backtest CLI 角色限制而在執行前被拒絕。
- 建立 `0.2.1`，只補回原始 `0.1.0` 已有、但 `0.2.0` 漏列的七項 `parameter_constraints`。
- Regime 假設、參數、成本、資料期間、研究指紋與家族試驗編號均不改變，因此不計為新的績效試驗。
- `0.2.0` 不再用於後續回測、Validation、Paper 或交易。

## 治理理由

修正發生在任何新績效結果出現之前，且沒有調整會改變策略行為的參數。以新版本保留修正軌跡，比直接修改已登錄的不可變 Strategy Library 更符合可稽核性。
