# Skills

Skill 是 Agent 可觸發的工作 SOP，不是程式碼。總控入口是：

`run-investment-team/SKILL.md`

它負責選擇 Workflow、切換 Agent 角色、操作 CLI、產生交接並回報人工決策。

| Skill | 主要角色 |
|---|---|
| `assess-market` | Market Agent |
| `research-strategy` | Research Agent |
| `backtest-strategy` | Backtest Agent |
| `validate-strategy` | Validation Agent |
| `manage-portfolio` | Portfolio Agent |
| `execute-orders` | Execution Agent |
| `review-operations` | Review Agent |
| `run-investment-team` | 工作流程總控 |
| `manage-operational-release` | Governance Agent／Platform Tool Owner |
| `validate-runtime-cycle` | Governance Agent／Review Agent |
| `triage-operational-incident` | Governance Agent／Execution安全交接 |
