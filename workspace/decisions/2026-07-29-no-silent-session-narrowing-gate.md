---
decision_id: no-silent-session-narrowing-gate-20260729
created_at: 2026-07-29T21:42:00+08:00
analysis_as_of: 2026-07-29T21:42:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: governance_scope_integrity_gate
impact_scan_status: completed
unresolved_items: 0
---

# 禁止靜默縮減 Session 範圍 Gate

## 決定

使用者已確認 TMF Paper 營運範圍包含日盤、夜盤與跨午夜；任何單一日盤或夜盤
Context 都只是在該時段執行工作，**不是整個平台範圍的替代品**。

自此，Agent 不得因為資料、Context、既有 CLI、研究慣例或任務文字先提到日盤，就把
夜盤、跨午夜或其他 Operating Scope 要求的 Session 視為不需要。所有會宣稱「完整」、
「覆蓋率足夠」、「可排程」、「E2E」或「可進入下一生命週期」的工作，都必須先通過
Session 覆蓋 Gate。

## Gate 的可稽核定義

1. 先讀取已確認的 Operating Scope，列出其中 `required` 的所有 Session；單一 Task
   Context 的 `sessions` 只能定義本次工作窗口，不能縮減這份清單。
2. 每個 Task、Decision、Research Candidate、Qualification、Preflight 與 Automation
   變更都必須有 Session 覆蓋矩陣。每個 required Session 只能標記為：
   `directly_covered`、`explicitly_not_applicable_with_route` 或 `blocked`。
3. `explicitly_not_applicable_with_route` 只可用於單一策略或單一工作不會在該 Session
   交易的情況，且必須指出由哪個策略／Workflow／後續 Gate 承擔該 required Session；它
   不能把 Platform Scope 中的 Session 變成 excluded。
4. 策略的 Regime／資料 Coverage 必須計算「訊號 Session × 實際執行 Session × 明確契約
   × 所需價格欄位」的交集。日盤 Regime 觀察不能單獨證明夜盤或跨 Session 執行可行。
5. 缺乏可驗證的 Session 資料、CLI 或 Workflow 時，正確結論是 `blocked` 與 Tool Gap；
   不得把該 Session 從門檻、報告、測試矩陣或排程中移除。
6. 任一 required Session 未被矩陣處理時，工作只能稱為 `partial`；不得登錄 Candidate、
   通過 Qualification、宣稱完整／E2E、啟用或擴大 Automation，也不得以日盤結果替代。

## 邊界

- 本決定不要求每一個策略同時交易日盤與夜盤；它要求 Platform Scope 的每個必要 Session
  都被明確處理，且夜盤策略取得夜盤本身的資料與執行證據。
- 不改變 TMF、日夜盤、Paper、資金、Risk、Broker、Live 權限、模型路由或排程時刻。
- 既有不可變研究、回測、Decision 與 Runtime Evidence 不回寫；新 Gate 只約束後續工作。

## 決策影響掃描

- 初次掃描：[2026-07-29-no-silent-session-narrowing-gate-initial.yaml](../decision-impact-scans/2026-07-29-no-silent-session-narrowing-gate-initial.yaml)。
- 最終固定點重掃：[2026-07-29-no-silent-session-narrowing-gate-final.yaml](../decision-impact-scans/2026-07-29-no-silent-session-narrowing-gate-final.yaml)。

## 已同步的防呆

- 新增不可覆寫規則、Session 覆蓋 Gate、Decision Impact Scan Template 與 Architecture Scope
  的強制連結。
- Research Agent、Skill 與兩個研究 Workflow 現在必須先列出訊號、執行、持倉與歸零的
  Session；單一日盤／夜盤 Context 不能再替代平台 Scope。
- 現行 `backtest coverage` 與 `strategy register` 對夜盤、跨 Session Engine 會明確拒絕
  `research_coverage_session_intersection_unsupported`。在真正的交集 Coverage CLI 完成前，
  它們不能再用日盤 Regime 計數把夜盤策略送進 Candidate 或完整回測。
