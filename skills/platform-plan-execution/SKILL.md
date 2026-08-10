---
name: platform-plan-execution
description: 依 Development、Milestone Verification、Operational Release 三階段執行 AI Quant Lab 平台變更，讓驗證成本與實際副作用成比例。
---

# 平台規劃與執行

1. 讀取 `rules/platform-development-verification-stages.md`與本次直接相關 Contract。
2. 新架構、Runtime、部署、資料庫、外部 Contract或不可逆 Migration先取得人類決定。
3. 已批准範圍內的 Module 內部實作由 Agent 自主完成，不重做架構決策。
4. Development只需明確 write set、禁止範圍、目標測試與簡短回報。
5. 多 Agent並行時 write set不得重疊，共享 Contract由單一 Agent修改；父 Agent重新讀取 diff並驗證。
6. Milestone集中執行完整相關測試、Review與Git同步。
7. 只有可能產生交易副作用或正式部署時，才執行Operational Release與獨立QA。

不建立 Parent Report schema、Handoff SHA binding、fanout batch、commit／remote equality或另一套編排狀態機。Agent回報不能取代父 Agent對實際 diff與測試的驗證。
