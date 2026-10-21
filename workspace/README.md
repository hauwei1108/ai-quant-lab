# Agent 共享工作空間

這裡只保存仍生效或目前任務需要的共享檔案，不保存已退役 Release、QA、Paper、研究或 Runtime 歷史。

- `broker/kill-switch.json`：`broker kill-switch` 寫入的本地狀態紀錄，只有該命令讀它；Paper 的緊急停止是 `cloud-operations.yml` 的 `agent-paper-deactivate`／`agent-paper-safe-close`。
- `decisions/`：仍具架構或安全效力的重大決定。
- `templates/`：只保留仍被活動流程（CLI 契約、測試或 `.claude/skills`）引用的工作產物格式；沒有引用的範本直接刪除。
- `data/`、`logs/`：Tool 可重建的本機資料與日誌；內容不提交 Git。

本檔不記錄目前的 Paper 狀態；活動 Release、Context、排程與 Live 狀態一律以 `paper-status` skill 查到的結果為準。沒有活動 Context 時，Research 以外的投資判斷、Paper 與 Live 一律 fail closed；不得從 Git 歷史恢復權限。

Go Runtime 的 Paper、Risk、Broker、Reconciliation 與 Review 營運紀錄以 SQLite 為主資料源，不在 Repository 建立逐事件鏡像。備份、QA 或 Qualification 匯出必須有明確批次目的，目的完成後移除目前工作樹中的匯出物。
