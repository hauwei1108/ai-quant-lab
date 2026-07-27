---
decision_id: two-dimensional-market-regime-20260723
task_id: tx-regime-aware-research-2026-07-23
created_at: 2026-07-23T23:33:10+08:00
owner: AI Hedge Fund Manager
status: adopted_for_research
---

# 採用二維 Market Regime

## 決策

台灣期貨日頻 Market Regime 分成兩個獨立維度：

- 方向：`Bull／Bear／Sideway／uncertain`
- 波動：`High／Normal／Low／uncertain`

歷史研究使用 `tx-daily-two-dimensional` 1.0.0 產生可重現標記；每日投資作業仍由 Market Agent 根據 Market CLI 證據作最終判斷。

## 理由

單一標籤無法同時表達趨勢方向與風險環境。策略適用性必須同時符合兩個維度，才能交由 Portfolio Agent 評估。

## 治理邊界

- Regime Specification 不產生每日交易決策。
- Market Agent 不選策略。
- Portfolio Agent 只選擇與當前 Regime 相符且已驗證的策略。
- 沒有合格策略、信心不足或資料不確定時持有現金。
- 修改 Regime 規格或策略適用條件必須建立新版本並完整重驗。

## 證據

- 規格：`rules/market-regime/tx-daily-1.0.0.yaml`
- 新策略假設：`tx-trend-following` 0.2.0
- 舊版 0.1.0 的拒絕紀錄保持有效且不變。
