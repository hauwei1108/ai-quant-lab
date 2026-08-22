---
name: validate-strategy
description: 讓 Validation Agent 依 Validation Policy 與策略角色，獨立使用 validation CLI 驗證整體樣本外優勢、Walk Forward、過度擬合、參數穩定性、Sharpe、Drawdown、成本與 Regime 適用性。當 Backtest Agent 完成交接或需要決定 Candidate 是否進入 Paper 評估時使用。
---

# 驗證策略

1. 讀取 `agents/validation/AGENT.md`、`rules/research-sample-recency.md`、`rules/active-validation-policy.yaml` 指向的活動 Policy、回測證據與事前 Plan。
2. 確認策略角色為 `return_seeking`、`regime_specialist` 或 `hedge`；角色不得在看結果後更改。
3. 讀取研究選擇前的 Memory Recall 與 Trial Governance，檢查先前結果接觸、家族試驗及知識截止時間；Memory 不是績效 Evidence。
4. 使用 `tools/backtest/CLI.md` 的 validate 命令，不修改策略或 Plan 來追求通過。
5. 先檢查資料、版本、未來資訊與禁止 Regime 曝險；完整性失敗即 `rejected`。
6. 對 Return-seeking 與 Regime Specialist 檢查整體樣本外報酬、Sharpe 與回撤；不要求每個時間窗都獲利。
7. 確認近期 OOS 窗口與最後未看樣本符合 Recency 規則；若同家族近期資料已被看過，只能依 Lineage 降級為探索或要求前瞻證據。
8. 以正報酬窗口比例、連續失敗窗口、參數鄰域及現實成本判斷韌性；不足時輸出 `needs_revision`。
9. 極端成本壓力若 Plan 指定為 informational，只記錄風險，不單獨否決。
10. Hedge 缺少 Portfolio 邊際風險證據時停止並建立 Tool Gap。
11. 保存 `rejected`、`needs_revision` 或 `validated_candidate` 與全部證據。
12. Mandate 2.0 下，若策略為 `backtested` 或 `validated_candidate`，可與 Portfolio Agent 使用完整 Qualification 及 `strategy activate-experimental` 進入 `experimental_paper`；`rejected` 或 `needs_revision` 不得進入。
13. 每個完整 Experimental Paper 週期後，依六個 Live Evidence 領域更新就緒判定；只能提出建議，不能啟用 Live。

Validation Agent 不得單獨批准 Paper，也不得批准或啟用 Live。
不得以活動 Policy 追溯改寫舊 Validation Decision。
