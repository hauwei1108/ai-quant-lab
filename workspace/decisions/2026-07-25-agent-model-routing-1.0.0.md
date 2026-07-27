---
decision_id: agent-model-routing-1.0.0-20260725
created_at: 2026-07-25T11:18:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: agent_model_routing
impact_scan_status: completed
unresolved_items: 0
---

# AI投資團隊模型路由1.0.0

## 建議

高風險判斷使用`gpt-5.6-sol`，確定性CLI編排與固定Protocol使用`gpt-5.6-terra`。複合Automation不能在單次執行中切換模型，因此採該流程最高風險角色的模型。

## 證據

- Model Routing Policy：`rules/model-routing-policy-1.0.0.yaml`
- Policy SHA-256：`e1761d3e0af8469f174f54d4a7e026b7fb54efec7b995f7f3d403f0a6c850d6b`
- Impact Scan：`workspace/decision-impact-scans/agent-model-routing-1.0.0-20260725.yaml`

## 風險與替代方案

- `sol`與`xhigh`會增加執行成本與時間，但配置在Portfolio、Validation、Research及Review等高價值判斷。
- Execution與Backtest仍由`terra`編排，確定性與安全由CLI、Risk Tool及Authorization保證。
- 指定模型不可用時，不得無聲降級資金決策；新風險流程停止並回報。

## 批准後影響

- 盤前：`gpt-5.6-sol/high`。
- 夜間自主研究：`gpt-5.6-sol/high`。
- 盤後Validation與Review：`gpt-5.6-sol/xhigh`。
- 兩個Shadow：`gpt-5.6-terra/medium`。
- 不改變任何資金、風險、策略、Broker或Live權限。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/agent-model-routing-1.0.0-20260725.yaml`
- 需要同步：Rules、AGENTS、Skill、Agent定義及五個Automation路由核對。
- 不需修改：Context、Mandate、Risk Policy、Protocol、Strategy、Evidence SHA-256及排程時間。
- 測試與Audit：167/167通過；Audit 1,010項、0項新失敗。
- 第二次掃描結果：未發現新影響。
- 未處理項目：0。

## 人類決定

使用者已明確要求先完成Agent模型分配，立即生效。
