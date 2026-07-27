---
decision_id: decision-change-control-iron-rule-20260725
created_at: 2026-07-25T10:45:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: governance_iron_rule
impact_scan_status: completed
unresolved_items: 0
---

# 所有決定必須重新掃描影響面

## 建議

每一次人類或Agent做出決定、更新Decision或改變任何治理與營運內容時，必須重新掃描需同步的規則、Context、Agent、Skill、Workflow、策略、CLI、模板、Automation、測試、Audit及Live安全閘門。完成同步後再次掃描，直到未處理項目為零。

## 證據

- 本次使用者明確要求新增此鐵律。
- 先前治理檢討曾發現Context、Agent文件、Workflow及Automation不同步，證明單點更新不足。
- 掃描紀錄：`workspace/decision-impact-scans/decision-change-control-iron-rule-20260725.yaml`
- 掃描SHA-256：`8308d00f6e93359825a78e1eb3a02c358a83db752bef44b108aec41c60bce874`

## 風險與替代方案

- 代價是每個例行決定增加一筆簡短掃描紀錄。
- 若例行決定沒有治理影響，可以記錄空更新清單，但不能完全省略。
- 緊急停損、取消、降低部位及Kill Switch可先執行；恢復風險前必須補掃。

## 批准後影響

- Decision未完成影響掃描時，最高只能是`approved_pending_propagation`。
- `status: approved`必須同時具有`impact_scan_status: completed`及`unresolved_items: 0`。
- 不改變20萬元資本、風險上限、Paper策略、Broker權限或Live關閉狀態。

## 決策影響掃描

- 掃描紀錄：`workspace/decision-impact-scans/decision-change-control-iron-rule-20260725.yaml`
- 需要同步：核心規則、AGENTS、Skill、Workflow與決策模板。
- 不需修改及理由：Mandate、Risk Policy、Strategy、Context、Protocol及Automation版本未改變。
- 受影響雜湊與Automation：沒有硬編碼引用本次修改檔案，不需更新排程雜湊。
- 測試與Audit：167/167通過；Repository Audit 1,010項檢查、0項新失敗。
- 第二次掃描結果：除Workflow補充外，另發現舊Research Context雜湊被直接修改；已還原舊檔、建立版本化Context 1.1.0並再次Audit通過。
- 未處理項目：0。

## 人類決定

使用者已明確要求加入此鐵律，立即生效。
