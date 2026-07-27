---
handoff_id: governance-to-model-routed-agents-20260725
task_id: agent-model-routing-1.0.0-20260725
cycle_date: 2026-07-25
created_at: 2026-07-25T11:19:00+08:00
from_agent: Governance Review Agent
to_agent: All Investment Agents
status: completed
requires_human_approval: false
---

# Agent模型路由已生效

## 使用的資料與 Tool

- Active Model Routing Policy 1.0.0。
- Codex Automation設定。
- Decision Impact Scan、全平台測試及Repository Audit。

## 結論與證據

所有Agent已有正式模型與推理強度。現有三個高判斷Automation已切換到`gpt-5.6-sol`；兩個固定Shadow維持`gpt-5.6-terra`。

## 風險與假設

複合Automation仍由單一模型依序扮演多個角色，因此使用該流程最高風險角色的路由。Risk Tool拒絕及Broker權限不受模型影響。

## 未完成事項

- 若未來把每個Agent拆成獨立Automation，必須沿用本Policy並重新執行Impact Scan。

## 接收者下一步

下一次排程直接依活動Model Routing Policy執行；指定高風險模型不可用時停止新風險並回報。
