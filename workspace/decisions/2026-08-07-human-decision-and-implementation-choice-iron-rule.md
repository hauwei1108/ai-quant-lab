---
decision_id: human-decision-and-implementation-choice-iron-rule-20260807
created_at: 2026-08-07T22:30:35+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: governance_iron_rule
impact_scan_status: completed
unresolved_items: 0
decision_source: 本次對話中使用者明確要求「這類的情形一再發生，幫制定鐵律如何避免」
exact_human_instruction: 這類的情形一再發生，幫制定鐵律如何避免
affected_scope: 平台開發、架構設計、Tool、Workflow、Automation及其治理文件的實作選擇來源
out_of_scope: 本決定不選擇Python、Go或任何資料庫／Runtime，也不直接執行Go遷移
implementation_choices:
  - choice_id: governance-rule-storage
    selected_option: Repository rules、Workflow、Template、AGENTS與Decision同步
    decision_status: human_confirmed
    decision_source: 本次使用者明確要求建立可避免重犯的鐵律
  - choice_id: application-language-and-runtime
    selected_option: not_selected_by_this_decision
    decision_status: pending_human_decision
    decision_source: 本決定刻意不從現況或建議推定
---

# 人類決定與實作選擇鐵律

## 人類決定

使用者要求將反覆發生的「Agent 未經討論自行固定實作方案」問題，制定成可執行的鐵律。規則必須把 Fact、既有契約、Agent Recommendation、Human Decision 與 Implementation Detail 分開，並在任何固定方向的實作前要求 implementation choice inventory、決策來源、明確範圍與 Impact Scan。

本決定不追認任何未留下人類決定來源的 Python、SQLite、Framework、部署或其他歷史實作。既有程式只能作為 Fact；既有外部契約只能約束需維持的行為。使用者先前要求翻成 Go 的方向，仍須在明確 Scope 中界定受影響的 Module、Interface、Seam、Adapter、Runtime、資料庫、遷移策略與驗收範圍；本鐵律不代替該 Scope，也不把 Go 自動擴張到未明示的元件。

## 目的與禁止事項

- 語言、Runtime、資料庫、Framework、部署、Concurrency、資料格式、Module／Interface／Seam／Adapter邊界及遷移策略，只要會固定架構或影響執行、成本、可靠性、權限或回復，就必須有明確人類決定。
- 「目前 Repository 已經這樣做」、「沿用較快」、「使用者沒有反對」與 Agent 個人偏好不得作為決策來源。
- 發現未授權推定時，必須停止受影響方向、保留不可變歷史、建立修正紀錄，並在新 Decision／Scope 完成前維持相關 Release Gate。

## 本次同步結果

- 新增`rules/human-decision-and-implementation-choice.md`。
- 將規則讀取順序與來源要求接入`AGENTS.md`、`rules/decision-change-control.md`及`rules/README.md`。
- 將 implementation choice inventory 接入`workflows/governance/architecture-scope-review.md`與`workspace/templates/architecture-scope.yaml`。
- 將 decision provenance 接入`workflows/governance/decision-impact-scan.md`、`workspace/templates/decision.md`及`workspace/templates/decision-impact-scan.yaml`。
- 不改變市場、商品、日夜盤／跨午夜、Paper／Live、資金、Risk、Broker、Agent權限、既有CLI契約或任何交易狀態。

## 決策影響掃描

- 第一次掃描：`workspace/decision-impact-scans/human-decision-and-implementation-choice-iron-rule-20260807-initial.yaml`
- 同步後重掃：`workspace/decision-impact-scans/human-decision-and-implementation-choice-iron-rule-20260807-rescan.yaml`
- 未覆寫任何歷史 Decision、Scope 或 Evidence。

## 後續邊界

任何 Go 遷移或 Runtime 重選必須另建 Architecture Scope 與 Decision，列出精確元件範圍、候選方案、外部契約、遷移／回滾策略、測試與日夜盤／跨午夜營運影響；在該 Scope 確認前，不得把本規則解讀成已批准開始遷移。
