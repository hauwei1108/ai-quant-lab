# Skills

Skill 是 Agent 可觸發的工作 SOP，不是程式碼。總控入口是：

`run-investment-team/SKILL.md`

它負責選擇Workflow、切換Agent角色、操作CLI並回報必要人工決策。正常交接使用簡短訊息或domain artifact。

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
| `qualify-operational-release` | Operational QA Agent |
| `platform-plan-execution` | Platform Planner／Implementation Agent |
| `backend-agent` | BE-Agent（平台後端 DEV＋SA） |
| `validate-runtime-cycle` | Governance Agent／Review Agent |
| `triage-operational-incident` | Governance Agent／Execution安全交接 |
