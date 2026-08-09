---
decision_schema_version: 1
decision_id: parent-child-development-fast-path-20260809
created_at: 2026-08-09T14:05:48+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_development_workflow
impact_scan_status: completed
unresolved_items: 0
decision_source: 使用者本 Thread 明確同意後續調整父子任務開發節奏
authority_effect: none
automation_effect: none
paper_effect: none
live_effect: none
---

# 父子任務採單輪 Development Fast Path

## Fact

- Directional Carry 小批次前後使用多輪開發、Review 與修正 Agent，協調成本高於程式實作。
- 完整 Go tests 約 69 至 74 秒，Repository Audit 約 27 至 35 秒；它們適合集中在 Milestone，不適合每個 Development 小步驟重跑。
- 一次非權威診斷將 1,087 個未追蹤 Runtime／治理 Artifact 暫時移出後，Audit 出現 16 個 blocking failures；還原後 Audit 回復 2,752 checks、0 failures。這項診斷沒有保存逐檔 manifest，不作為正式 Release Evidence；保留義務仍來自既有 Artifact Policy 與最終 Audit Contract。

## Human Decision

使用者批准：

1. Terra 一次完成共享 Seam／Runtime 的主要 Go 實作與目標測試。
2. Luna 只承接獨立 Oracle／Golden、有界模組或里程碑最終 Review，不做多輪來回。
3. 父 Thread 每個 Development Batch 只做一次 fan-in；一般修正只退回原子任務一次。
4. 小型批次最多兩個開發子任務；完整 tests、雙軸 Review、Audit、治理定稿與 Git 同步集中到 Milestone 一次執行。
5. 可重建 Disposable cache 可刪除；Audit 仍依賴的歷史 Evidence 保留，日常 Development 不展開掃描。

## Alternatives

- 每個小功能都使用 Luna、Terra、多輪 Review 與完整 Gate：拒絕，因協調成本過高。
- 完全不使用子任務：不採用；大型且 write set 可分離的工作仍可安全平行。
- 永久刪除全部未追蹤 Evidence：不採用；實際 audit probe 已證明會破壞完整性。

## 邊界

不改變 Model Routing Policy、Go Runtime 架構、Automation、Paper、Live、Risk、Broker 或投資權限；Operational Release Gate 不因 Fast Path 縮減。
