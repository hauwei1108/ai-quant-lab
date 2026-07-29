---
decision_id: ai-cost-supersession-contract-20260729
created_at: 2026-07-29T14:35:29+08:00
owner: Platform Agent
status: approved
decision_type: tool_contract_repair
impact_scan_status: completed
unresolved_items: 0
---

# AI Cost Report 更正／取代契約

新增受限的 Report CLI 更正／取代契約，僅處理已錯誤分類為 no_exposure、但經不可變修正版 Observation 證實應為 failed_gate 的 AI Cost 拒絕報告。原始 Report、Observation 與通知不覆寫、不刪除、不重送。

只有原始與修正版均為同一 cycle、workflow、automation、route、Policy、Proxy Usage、權限聲明與 Provider Usage，且唯一營運分類差異是 no_exposure → failed_gate 時，才可建立雜湊綁定的 supersession Artifact。Audit 只在此 Artifact 與兩份原始證據全部驗證通過時，將原先的錯誤成本拒絕保留為歷史但不再阻斷；其他成本超限一律仍為阻斷。

## 安全邊界

- 不變更任何歷史 AI Cost Report、Observation、Policy、Automation、Context、Risk、Broker、Paper 或 Live 權限。
- 不會降低成本限制，也不會把真正的成本違規標示為已通過。
- 此修正只回復正確的稽核鏈，沒有投資、Risk 或執行權限。

## 影響掃描

掃描紀錄：workspace/decisions/2026-07-29-ai-cost-supersession-contract-impact-scan.yaml。
在測試、Audit、Tool Gap Resolution、固定點重掃與版本同步完成前，不得視為完整生效。
