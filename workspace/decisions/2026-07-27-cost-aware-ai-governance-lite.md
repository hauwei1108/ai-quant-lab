---
decision_id: cost-aware-ai-governance-lite-20260727
created_at: 2026-07-27T16:45:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: ai_operating_cost_governance
impact_scan_status: completed
unresolved_items: 0
---

# Cost-Aware AI治理第一版

## 決定

在不改變Experimental Paper投資、風控、執行及Live邊界下，建立Cost-Aware Governance Lite：

- 品質與安全優先於成本。
- 既有CLI與狀態短路優先。
- 使用活動Model Routing Policy指定的最便宜合格路由，不為成本無聲降級高風險角色。
- 自主研究維持最多15個Idea Brief及2個正式Candidate，禁止為填滿配額而研究。
- 每個失敗命令最多一次無計畫重試。
- 零曝險時外部能力呼叫必須為零。
- 每個Recurring Automation保存AI成本Observation並以Report CLI驗證。
- Codex未提供實際Token／帳單證據時，只能記為`unknown`，不得估算成實際值。

## 證據

- 現行Model Routing Policy已有角色分層，但沒有集中式成本政策、用量Observation或成本報告。
- 盤中狀態驅動監控已證明`no_exposure`可停止重複外部呼叫。
- 自主研究已有15個Idea及2個Candidate硬上限，可直接納入統一成本治理。
- 目前Repository及Codex Automation Tool沒有提供可由Report CLI驗證的Provider Token／帳單Evidence。

## 風險與替代方案

- 風險：把成本優化錯誤套用到Portfolio、Validation或Risk，可能降低決策品質。
- 控制：活動Model Routing Policy仍是路由權威，高風險角色禁止為成本降級。
- 風險：沒有Provider Usage時捏造估算金額。
- 控制：校準期所有實際Token與金額必須為null。
- 替代方案：維持目前分散的節流規則；但無法集中稽核，也不利未來Backtest Factory。

## 批准後影響

- 新增版本化AI成本政策、活動Selector、治理Workflow及Observation模板。
- 擴充Report CLI與Audit，產生不可變成本治理報告。
- 建立Model Routing Policy 1.2，正式登錄既有兩個盤中Automation路由但不變更其模型。
- 同步AGENTS、Rules、Research Workflow、Tool Registry及Recurring Automation Prompt。
- 不修改Paper Context、策略資格、資金、風險上限、排程時間或Automation模型。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/cost-aware-ai-governance-lite-20260727-initial.yaml`
- 完成重掃：`workspace/decision-impact-scans/cost-aware-ai-governance-lite-20260727-final.yaml`
- 需要同步：Policy、Selector、AGENTS、Workflow、Report CLI、測試、Registry及Automation Prompt。
- 不需修改及理由：投資Mandate、Paper Context、Strategy State、Risk Policy與Broker Policy均不改變。
- 受影響雜湊與Automation：7個Recurring Automation Prompt及所有受影響Repository檔案已重新計算。
- 測試與Audit：8個Tool共207項測試通過；Repository Audit共1138項檢查，阻斷失敗0。
- 第二次掃描結果：完成；補齊盤中Model Route、YAML時間戳與測試Root隔離問題。
- 未處理項目：0。
