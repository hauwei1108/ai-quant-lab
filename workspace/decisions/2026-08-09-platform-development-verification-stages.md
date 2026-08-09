---
decision_schema_version: 1
decision_id: platform-development-verification-stages-20260809
created_at: 2026-08-09T13:10:00+08:00
owner: AI Hedge Fund Manager
status: approved_pending_propagation
decision_type: platform_development_completion_standard
impact_scan_status: in_progress
unresolved_items: 0
decision_source: 使用者明確要求開發完成後統一驗證，並要求調整流程與清除殘留檔案
authority_effect: none
automation_effect: none
paper_effect: none
live_effect: none
---

# 平台開發採三階段驗證

## Fact

- 近期 Go Phase 1c 的完整測試約需 70 至 82 秒，其中 `tests/orchestration` 約 60 秒；Repository Audit 約需 30 至 34 秒並執行 2,752 項檢查。
- Repository 有 1,087 個未追蹤檔、約 10.7 MB，主要位於歷史 Automation、QA 與 Release Preflight Evidence；檔案數會增加工作樹盤點與上下文成本，但不是測試耗時的主因。
- 現行流程把 Handoff、Parent Report、完整測試、Audit、雙軸 Review 與 Decision Impact fixed point 套用到每個小階段，造成重複成本。

## Human Decision

使用者批准將平台開發調整為：

1. `development` 只做受影響範圍的編譯、單元／契約測試與格式檢查。
2. `milestone_verification` 在一組功能完成後集中執行完整測試、Audit、Review、影響重掃與 Git 同步。
3. `operational_release` 才執行 Preflight、正式 Runtime、Operational QA、Session E2E、Risk、Broker 與 Live Gate。
4. 清除已證明為 Disposable 的殘留檔；歷史不可變 Evidence 不因效能理由被刪除。

## Recommendation

以 `rules/platform-development-verification-stages.md` 作為單一階段定義，其他 Agent、Skill 與 Workflow 只引用，不複製完整 Gate。日常開發以 tracked diff 與明確 Module 為掃描範圍，舊 Evidence 只在里程碑、營運發布或直接受影響時展開。

## 邊界

本 Decision 不改變 Go Runtime 架構、Model 路由、投資 Agent 權限、活動 Context、Automation、Paper、Live、Risk 或 Broker 狀態，也不允許刪除 Runtime Evidence、Memory Index、Control-plane Receipt、Risk Decision、通知 Receipt 或 Preflight Trace。

## 生效證據

- 規則：`rules/platform-development-verification-stages.md`
- 最終影響重掃：`workspace/decision-impact-scans/platform-development-verification-stages-20260809-final.yaml`
- 實作與清理報告：`reports/architecture/2026-08-09-platform-development-verification-and-cleanup.md`
