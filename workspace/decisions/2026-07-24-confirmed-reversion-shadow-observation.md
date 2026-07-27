---
decision_id: confirmed-reversion-prospective-shadow-2026-07-24
task_id: prospective-shadow-and-high-vol-breakout-research-2026-07-24
decided_at: 2026-07-24T00:52:00+08:00
status: active
owner: AI Hedge Fund Manager
---

# 決策

凍結 `tx-sideway-confirmed-reversion 0.1.0`，自 2026-07-24 起累積前瞻 Shadow Observation；原 `needs_revision` Validation 保持不可變。

## 理由

歷史 Validation 顯示整體優勢、成本韌性與參數穩定性通過，但固定 Walk Forward 時間窗的交易活動不足。等待未來資料不會改變舊時間窗，因此使用獨立前瞻觀察衡量策略凍結後是否持續產生可用訊號，而不是回頭調整歷史規則。

## 邊界

- Shadow 是研究證據，不是 Paper 或交易。
- 自動排程不得升級生命週期。
- 達重驗證門檻後仍須人類批准新的 Validation Plan。
- 任一策略或 Config 變更都必須建立新版本，不能沿用本 Observation。
