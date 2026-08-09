# 規則層

規則層定義整個 AI 投資團隊不可違反的邊界，優先順序高於 Agent、Skill 與 Workflow。

閱讀順序：

1. `core-principles.md`
2. `decision-change-control.md`
3. `human-decision-and-implementation-choice.md`
4. `platform-development-verification-stages.md`
5. `architecture-and-operational-release-gates.md`
6. `authority.md`
7. `security.md`
8. `tool-boundaries.md`
9. `memory-governance.md`
10. `session-checkpoint.md`
11. `version-control.md`
12. `operational-release-freeze.md`
13. `runtime-cycle-integrity.md`
14. `transaction-safety-and-async-governance.md`
15. `strategy-lifecycle.md`
16. `active-validation-policy.yaml` 指向的版本化 Validation Policy
17. `workspace/context/active-investment-mandate.yaml` 指向的版本化 Investment Mandate
18. `active-model-routing-policy.yaml` 指向的版本化 Model Routing Policy
19. `active-ai-cost-policy.yaml` 指向的版本化 AI Cost Policy
20. `active-automation-risk-gate-bindings.yaml` 指向的版本化 Automation Risk Gate Binding Policy
21. 本次明確 Context；未指定時為 `workspace/context/active-task.yaml` 指向的版本化預設 Context

`session-scope-integrity.md` 與其 Session 覆蓋 Gate 也屬於每次投資、研究、Qualification、Automation 與完成結論前的必讀規則；已確認 Scope 的 required Session 不得被單一 Task Context 縮減。
營運Release、Runtime Cycle、Automation Claim或Incident任務另必須讀取
`operational-release-freeze.md`、`runtime-cycle-integrity.md`及
`transaction-safety-and-async-governance.md`。

任務中的使用者指示可以調整市場、模式、策略與風險參數，但不得默默取消稽核、Risk Tool 或 Broker Tool 邊界。

衝突時依序採用：

1. 安全與不可覆寫規則
2. 使用者本次任務
3. 使用者或 Automation 本次明確指定且通過驗證的版本化 Context
4. 未明確指定時，`workspace/context/active-task.yaml` 選取的預設 Context及與其完全相同的 `workspace/context/current-task.yaml`
5. Workflow
6. Agent 與 Skill 的預設做法

歷史 Policy、Context、Decision 與 Protocol 保留原路徑供稽核，不代表仍然生效。不得因檔名未含版本就假設它是活動版本。
研究、Shadow 與 Paper 可以各自使用明確 Context 同時運行；Context 權限只作用於該次任務，不得跨 Workflow 借用。
