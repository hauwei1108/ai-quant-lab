---
decision_schema_version: 1
decision_id: bounded-portfolio-paper-delivery-20260930
created_at: 2026-09-30T12:48:42+08:00
owner: AI Hedge Fund Manager
status: approved_in_implementation
impact_scan_status: completed
unresolved_items: 0
decision_type: bounded_paper_deployment_control
decision_source: Owner 接受本次開發到 AWS Paper 流程改善建議並要求開始實作
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Portfolio Paper 發布接續與提前檢查

Owner 要求減少已批准 Portfolio Paper 更新中建置、候選準備與安全切版之間的人工串接。
現行 `paper-daily-prepare` 已能在暫停前驗證候選資料、策略接線與原 Paper 隔離；
`paper-daily-migrate` 已負責鎖、零部位與委託檢查、同 Runtime 演練、完整排程恢復及失敗回滾。
兩者維持唯一實作，不建立平行的 Host 發布狀態機。

新增明確觸發的 GitHub workflow，以指定 commit、Release ID 與該 commit 產生的 Host control
bundle SHA 為界，依序呼叫既有 Paper Day Check、正式 Host `status`、ARM64 Runtime build、
`paper-daily-prepare` 與 `paper-daily-migrate`，切版後再次取得唯讀狀態。
Host SHA 不符時在 build 前停止；
沒有活動 Context 時，只有明確指定並由 Host 驗證的既有候選 Release 可當來源。
一般交易時段的切版仍由 Host 維護時窗拒絕；不新增盤中例外。

工作流成功僅證明新 Portfolio Release 已配置且完整交易 timer set 恢復，
`runtime_started` 與 `full_cycle_completed` 仍為 `not_observed`，直到正式觸發與交易結果實測。
獨立的 07:45 Review timer 仍依既有 `paper-review-enable` 規則啟用。
Host control 更新仍走現行可驗證的程式包與 CloudFormation change set；
不讓新 workflow 管理 IAM、Secret、Stack 或 Live，也不因 workflow 本身授予任何新策略、
Risk、Broker、Execution 或 Paper 擴大權限。

受影響鏈：Git source → Paper check → Host SHA preflight → exact ARM64 image →
隔離候選 → Host 原子切版與恢復 → 正式 timer／service → 後續 SQLite 實測。
驗證涵蓋 workflow DAG 與 SSM 回執、候選先於暫停、Host 切版／回滾目標測試、
YAML／CloudFormation 語法、Git diff 與文件一致性。這些離線結果不替代未來 AWS
控制面執行或真實交易日觀察。
