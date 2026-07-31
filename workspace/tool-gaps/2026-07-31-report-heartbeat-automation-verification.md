---
tool_gap_id: report-heartbeat-automation-verification-20260731
created_at: 2026-07-31T15:31:18.392534+08:00
reported_by: Governance Release Manager Agent
task_id: operational-qa-github-issue-lifecycle-20260731
status: unresolved
severity: non_blocking_for_rc9_runtime_blocking_for_future_heartbeat_audit
---

# Report CLI 無法驗證 Heartbeat Automation

## 已確認現象

正式 Automation 控制面已成功更新 `ai-quant-lab-rc9-qa` Heartbeat，且本機 Automation 定義顯示
狀態、排程與新 QA Issue 流程均已生效；但以下 Report CLI 命令均回傳
`automation_config_invalid`／`Automation ID或kind不符`：

- `report automation-config-inspect`
- `report automation-control-plane-confirm`

## 影響

- 不影響已凍結 RC9 正式 QA Runtime Automation，RC9 `ops release verify` 仍無漂移。
- 不影響降低風險或維持 Canary／Live 關閉。
- 使 Heartbeat 類型 Automation 無法透過既有 Report CLI 建立與 cron Automation相同的正式驗證證據。

## 必要能力

- Report CLI 明確支援 `kind=heartbeat`，或提供獨立的 Heartbeat 設定／控制面驗證命令。
- 驗證 ID、狀態、目標 Thread、排程與 Prompt 指紋，但不得把 Prompt 中的秘密或不可公開內容輸出到 GitHub Issue。
- 新能力需建立測試、Preflight、新 Release與獨立 Operational QA；不得回填 Frozen RC9。

## 當前處置

以正式控制面更新結果與唯讀本機定義確認設定，記錄本 Tool Gap；下一個 Release修復。
本缺口為 P2，不單獨阻擋 RC9 Runtime QA，但在未修復前不得宣稱 Heartbeat 已取得
Report CLI 層的 `configuration_verified`。
