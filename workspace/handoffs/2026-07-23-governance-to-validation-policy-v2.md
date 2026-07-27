---
handoff_id: governance-to-validation-policy-v2-20260723
task_id: validation-policy-v2-2026-07-23
cycle_date: 2026-07-23
created_at: 2026-07-23T23:56:00+08:00
from_agent: AI Hedge Fund Manager
to_agent: Validation Agent
status: adopted
requires_human_approval: false
---

# Validation Policy 2.0 交接

## 使用的資料與 Tool

- 政策：`rules/validation-policy.yaml`
- Backtest CLI Engine 1.3.0
- Strategy CLI Candidate Schema v3
- 自動測試：37 項通過
- Legacy 驗證確認：`val-8348051ca26fcc2770c4` 仍為 `rejected`

## 結論與信心

Policy 2.0 已實作並通過測試。它允許部分時間窗失效，同時保留完整性、整體樣本外優勢、參數與現實成本控制。

政策實作信心高；實際投資門檻仍須在未受污染的新策略證據上持續校準。

## 風險與假設

- Sharpe 與價格正規化回撤仍不是完整帳戶資金模型。
- Deflated Sharpe、Portfolio 邊際貢獻與 Hedge 驗證尚未實作。
- 不得以本政策追溯救回已看過結果的策略。
- `tx-sideway-mean-reversion` 0.1.0 已在政策採用前以 Schema v2 登錄，Library 不可覆寫；它在回測前由 Schema v3 的 0.2.0 取代。0.2.0 的 `regime_specialist` 角色與 Policy 2.0 Plan 已封存。

## 接收者下一步

對尚未回測的 `tx-sideway-mean-reversion` 0.2.0 使用 Policy 2.0。等待 Mean Reversion Backtest Tool Gap 解決後，依封存 Plan 產生正式證據。
