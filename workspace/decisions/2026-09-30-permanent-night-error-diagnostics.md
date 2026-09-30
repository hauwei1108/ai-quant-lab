---
decision_schema_version: 1
decision_id: permanent-night-error-diagnostics-20260930
created_at: 2026-09-30T18:45:00+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: bounded_paper_diagnostic_contract_and_release
decision_source: Owner 在私人 Thread 要求保留具體夜盤失敗原因，選擇永久 SQLite，歸檔留待後續工作
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# 夜盤錯誤永久診斷

Owner 選擇把未來夜盤失敗的具體、去敏原因永久保留於 AWS SQLite；本次不建立 Archive。
2026-09-30 15:00 的既有失敗只留下 `night_session_evidence_failed`，原始 Market 錯誤碼已
在 Host 去敏階段遺失，不能依新格式補造歷史原因。

沿用 Go Runtime 既有 `operation-log.sqlite3`、append-only 觸發器和正式
`agent-paper-timeline` 查詢，不新增資料庫或資料表。Host 只把固定階段、白名單錯誤碼、
工具退出碼、回應類型及有界 K 棒覆蓋摘要放入短暫去敏佇列；Go Runtime 的專用診斷入口
以固定事件 ID 寫入 SQLite，重試同一內容冪等，衝突拒絕。原始 Tool 回應、stderr、
帳戶與秘密不得進入佇列、SQLite、CloudWatch 或通知。CloudWatch 90 天診斷保留作輔助，
SQLite 不自動刪除，歸檔由 Owner 後續決定。

受影響鏈：Market／Signal 失敗 → Host 去敏 → 短暫重試佇列 → Go SQLite append-only →
正式時間線查詢。診斷寫入不得阻擋原本的拒絕進場、失敗安全程序、對帳或後續風險降低；
佇列飽和須在去敏 CloudWatch 事件明示。策略、Session、Risk、Broker、Execution、
資金上限與 Live 權限不變。

發布只使用 exact Runtime image、正式 Host control bundle／CloudFormation change set、
既有 Paper Release 與回滾控制。先驗證去敏、永久寫入、重試、逾時暫存恢復、佇列飽和、
零委託與 Paper／Live 隔離，再切換；計畫性暫停時同任務恢復原 Paper 完整計時器及
獨立覆盤計時器。真實未來錯誤是否發生仍待實際交易時段觀察，不補造失敗或委託。
