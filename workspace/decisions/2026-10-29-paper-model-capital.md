---
decision_schema_version: 1
decision_id: paper-model-capital-320k-20261029
date: 2026-10-29
owner: Repository Owner
status: approved_for_implementation_disabled_until_release
decision_source: On 2026-10-29 the Owner chose "調到 32 萬(建議)" on the project-thread card "模擬帳戶本金要不要從 20 萬調到 32 萬?"; the value takes effect with the next Paper Release.
authority_effect: paper_model_capital_only
investment_decision: false
risk_approval: true
execution_authorization: false
live_effect: none
---

# Paper 模擬帳戶本金：20 萬 → 32 萬

## 為什麼

`workspace/decisions/2026-10-29-independent-strategy-contract-cap.md` 讓日盤最多 4 口、總計畫損失 16,000 元，但總損失仍受「已驗證權益 × 5%」截斷。以 20 萬本金計算只有 10,000 元，最多只能同時開 2 口，4 個策略無法各自交易。Owner 選擇提高模擬帳戶本金，保留 5% 規則不變。

## 決定

| 項目 | 原值 | 新值 |
| --- | --- | --- |
| Paper 模擬本金（`paperrisk.TMFCapitalTWD`，Paper Broker 初始權益） | 200,000 | **320,000** |
| 總計畫損失上限 | min(權益 × 5%, 12,000) | min(權益 × 5%, 16,000) = 16,000 |

## 不變

- 5% 權益截斷規則、Risk Policy 1.3 的每日損失門檻（新風險封鎖、強制暫停）與回撤門檻的金額都不變；一天若虧到 16,000 元會在 15,000 元先觸發強制暫停。
- 每個策略 1 口、4,000 元計畫損失、每張委託 1 口。
- 只適用 Paper 模擬帳戶；Live 仍關閉，實際入金只由 Owner 操作。

## 回退

另立 Decision 把本金改回 200,000，Release 一次。
