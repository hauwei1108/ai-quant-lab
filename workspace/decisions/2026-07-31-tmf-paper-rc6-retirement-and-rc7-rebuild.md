---
decision_id: tmf-paper-rc6-retirement-and-rc7-rebuild-20260731
created_at: 2026-07-31T12:07:26+08:00
owner: AI Hedge Fund Manager
status: approved_in_progress
decision_type: operational_qa_test_harness_remediation
impact_scan_status: in_progress
unresolved_items: 6
---

# 退役 RC6 並以修正後測試建立 RC7

## 決定

RC6 建置者 Replay 30/30 與 Offline Preflight 雖通過，但完整測試發現 Report Audit
測試未隔離新加入的 Operational QA Plan／Decision 根目錄，造成三個測試讀取真實
Repository Artifact。進一步也發現 Draft Release 直接退役時，Release Drift 錯誤要求
不存在的 Pre-Freeze QA Plan。

- RC6 與其已建立但未用於執行的 Frozen Plan保留為歷史，Release 已退役。
- Report 測試補齊 QA Plan／Decision 根目錄隔離。
- Ops 只對曾進入 Frozen 的退役 Release 要求 QA Plan；Draft 直接退役可沒有 Plan。
- 完整 Ops、Report 與 Operational Cycle E2E 已重新通過 94/94。
- 新 Release 為 `tmf-paper-rc-20260731-7`，使用 Contract 2.0。
- RC7 的 Replay、Preflight、Release Manifest 與獨立 QA Plan／Evidence 必須重新產生，
  不得沿用 RC6 的通過結論或 Frozen Plan。

## 安全邊界

- 新增風險入口持續暫停；Watchdog 維持 Disabled，直到 RC7 Canary 啟用。
- 不補跑已錯過的日盤或夜盤週期，不建立或回填委託、部位或成交。
- 不呼叫 Risk、Broker、Simulation、CA 或正式帳務。
- 任何測試、Evidence、控制面或告警結果為 `failed`／`unknown` 時維持 Fail Closed。

