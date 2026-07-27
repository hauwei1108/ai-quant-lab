---
handoff_id: governance-to-operations-cost-aware-ai-20260727
task_id: platform-governance-cost-aware-ai
cycle_date: 2026-07-27
created_at: 2026-07-27T17:18:08+08:00
from_agent: Governance Review Agent
to_agent: Investment Operations Agents
status: ready
requires_human_approval: false
---

# Cost-Aware AI治理交接

## 結論

Cost-Aware Governance Lite已完成實作及驗證。七個Recurring Automation自下一輪起，在核心工作完成後建立AI Cost Observation並呼叫`report ai-cost`。

## 使用方式

- 先驗證`rules/active-ai-cost-policy.yaml`與`rules/active-model-routing-policy.yaml`。
- 使用`workspace/templates/ai-cost-observation.yaml`。
- Provider Usage無可驗證證據時，狀態必須是`unavailable`，Token、金額與幣別全部為`null`。
- 記錄CLI、外部能力、無計畫重試、研究Idea／Candidate／Backtest及Email代理數。
- Cost Observation只作治理，不是投資決定、Risk批准或Execution Authorization。

## 不變邊界

- 不變更TMF雙策略Paper、資金、風險上限、排程、模型或推理強度。
- Risk、Portfolio、Validation、Review及Live Evidence不得為成本降級。
- Cost Observation失敗不得阻止停損、取消委託、降低部位或Kill Switch。

## 未完成事項

- Codex尚未向Repository CLI提供實際Token與帳單Evidence。
- 在取得至少5筆可信Provider Usage前，不設定金額預算，只使用可驗證代理指標。

## 驗證

- 207項Tool測試通過。
- 451個YAML與315個JSON可解析。
- Repository Audit 1,138項檢查，阻擋失敗0；4項既有Legacy Gap維持非阻擋。
