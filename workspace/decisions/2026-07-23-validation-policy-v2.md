---
decision_id: validation-policy-v2-20260723
created_at: 2026-07-23T23:56:00+08:00
owner: AI Hedge Fund Manager
status: adopted
decision_type: validation_governance
---

# 採用 Validation Policy 2.0

## 決策

新策略自本決策起使用 `strategy-validation-policy` 2.0.0。策略不再被要求每年或每個 Walk Forward 時間窗都獲利。

## 判定架構

1. 完整性或權限違規：`rejected`。
2. Return-seeking／Regime Specialist 缺少正向整體樣本外優勢：`rejected`。
3. 部分時間窗、參數鄰域或現實成本韌性不足：`needs_revision`。
4. 極端成本壓力可事前指定為 informational，不單獨否決。
5. Hedge 必須證明 Portfolio 邊際風險改善；目前 CLI 未支援時不得升級。

## 預設研究門檻

- 整體樣本外報酬大於 0。
- 整體 Sharpe 至少 0.30。
- 整體價格正規化最大回撤不低於 -35%。
- 至少 50% Walk Forward 窗口為正。
- 最多連續兩個負報酬窗口。
- 至少 66% 鄰近參數為正。
- 單邊 4 點現實成本後維持正報酬。
- 單邊 8 點極端成本預設只作壓力資訊。

## 不追溯原則

`tx-trend-following` 0.1.0 與 0.2.0 的舊 Validation Decision 不重判、不覆寫。新政策只適用於尚未執行正式 Backtest 的 Plan。

## 後續限制

以上為 Research Candidate 篩選，不代表 Paper 或 Live 資格。進入 Paper 前仍須補上帳戶權益／保證金模型、Deflated 或 Probabilistic Sharpe，以及 Portfolio 邊際貢獻。
