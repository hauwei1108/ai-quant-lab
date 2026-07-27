---
decision_id: risk-policy-1.2-activation-2026-07-25
created_at: 2026-07-25T08:08:06+08:00
owner: Platform Tool Developer
status: recorded
decision_type: risk_policy_tool_activation
---

# Risk Policy 1.2.0 Tool 支援啟用

## 結論

Risk CLI 已完成 Investment Mandate 1.2.0 所需的分層每日損失、回撤狀態與隔夜壓力證據閘門。`rules/risk-policy-1.2.0.yaml` 可由任務 Context 以 ID、版本、路徑及 SHA-256 明確引用。

## 驗證

- Risk CLI 測試22／22通過。
- 真實壓力測試 `stress-b10042a5683eab466984` 正確判定現有 TX Directional Carry 映射 TMF 為 `account_limits_failed`。
- 原始單日損失 -14,780 元雖低於15,000元強制暫停線，但1.25倍後18,475元超過界線。
- 最大回撤37,700元雖低於40,000元硬停線，但超過30,000元降風險線。

## 權限

Tool 支援啟用不等於任何策略、Paper、Live、資金或委託獲得批准。
