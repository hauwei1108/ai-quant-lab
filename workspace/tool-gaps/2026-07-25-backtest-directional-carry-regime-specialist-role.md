---
tool_gap_id: backtest-directional-carry-regime-specialist-role-20260725
created_at: 2026-07-25T08:10:29+08:00
reported_by: Backtest Agent
status: resolved
severity: blocking
---

# Directional Carry Engine 拒絕 Regime Specialist 角色

## 已完成

- Research Agent 已在查看本 Candidate 新回測前選定唯一正式 Candidate。
- `tx-directional-carry 0.2.0` 使用 Schema v4、明確 `engine_id: tx-directional-carry`、`strategy_role: regime_specialist`。
- Alpha、參數、成本、到期與流動性規則沿用0.1.0，只改事前聲明的適用 Regime。
- Strategy CLI 已成功登錄為 `idea`。

## 缺少能力

Backtest CLI 在進入 Engine 前以 `strategy_role_invalid` 拒絕，訊息為「Term-Structure Carry 必須維持事前固定的 return_seeking 角色」。

Schema v4 已允許不同 Strategy ID／版本引用既有 Engine，但 Directional Carry 的角色檢查仍把 Engine 與原0.1.0的 `return_seeking` 角色綁死，無法執行受治理的 `regime_specialist` 版本。

## 影響

Candidate 不得回測、轉為 `backtested`、Validation、Paper 或交易。不得手動刪除角色或改用臨時程式繞過。

## 解決條件

另立平台任務：

- CLI 契約明確允許 Directional Carry Engine 的 Schema v4 Candidate 使用 `return_seeking` 或 `regime_specialist`。
- Regime Specialist 仍須有非空適用 Regime、現金退路與禁止／未匹配零曝險。
- 不得允許 `hedge` 角色冒充 standalone return strategy。
- 加入測試證明角色放寬不改0.1.0既有結果，且新Candidate的Regime Filter確實生效。

## 解決紀錄

- Backtest Engine `1.15.0` 已允許 `tx-directional-carry` 使用 `return_seeking` 或 `regime_specialist`，仍拒絕 `hedge`。
- `return_seeking` 仍必須涵蓋全部確定 Regime；`regime_specialist` 必須聲明非空子集合、雙向部位、uncertain 禁令與現金退路。
- Golden Tests 50／50 通過，包含 Specialist 子集合過濾及 hedge 拒絕。
- 原 `0.2.0` 在任何績效出現前另發現漏列 Engine 參數限制；保留原檔並以 `0.2.1` 補正，不改假設、參數或家族試驗編號。
- `tx-directional-carry 0.2.1` 已由 Strategy CLI 登錄，Backtest Run `bt-4aaf18016a19b26ed379` 成功，禁用 Regime 曝險為零。
- 本 Tool Gap 已解除；策略仍維持 `idea`，不得因此升級、Paper 或交易。
