# Agent 共享工作空間

這裡只保存仍生效或目前任務需要的共享檔案，不保存已退役 Release、QA、Paper、研究或 Runtime 歷史。

- `broker/kill-switch.json`：不可繞過的持久 Kill Switch。
- `decisions/`：仍具架構或安全效力的重大決定。
- `templates/`：仍被活動流程使用的工作產物格式。
- `data/`、`logs/`：Tool 可重建的本機資料與日誌；內容不提交 Git。

目前沒有活動 Paper Task Context、Paper-qualified 策略、Operational-ready Paper Release 或已啟用 Automation。Agent Paper 的三份排程定義仍是 paused／pending，只描述已批准但尚未正式啟用的流程。沒有活動 Context 時，Research 以外的投資判斷、Paper 與 Live 一律 fail closed；不得從 Git 歷史恢復權限。

Go Runtime 的 Paper、Risk、Broker、Reconciliation 與 Review 營運紀錄以 SQLite 為主資料源，不在 Repository 建立逐事件鏡像。備份、QA 或 Qualification 匯出必須有明確批次目的，目的完成後移除目前工作樹中的匯出物。
