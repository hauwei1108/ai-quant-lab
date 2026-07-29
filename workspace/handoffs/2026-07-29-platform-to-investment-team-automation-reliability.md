---
handoff_id: platform-to-investment-team-automation-reliability-20260729
created_at: 2026-07-29T16:02:05+08:00
source_agent: Platform Agent_and_Validation Agent
target_agent: Market Agent_and_Portfolio Agent_and_Risk Agent_and_Execution Agent_and_Review Agent
status: offline_release_ready_runtime_canary_pending
decision_id: automation-operational-reliability-hardening-20260729
requires_human_approval: false
---

# 日夜盤營運可靠性修復交接

## 已完成

- 活動 Automation 契約升級為 1.1.0；固定時點加入一次短路重試。
- `report automation-watchdog` 只在缺少 Start Ledger 且仍在原始截止前核發一次不可變 Claim。
- `report automation-config-inspect` 可驗證本機 TOML 與 Registry，但永遠不冒充 Runtime 驗證。
- 日盤與夜盤活動 Context 已由版本化 Binding Policy 綁定 Risk Automation Gate。
- `risk evaluate` 與 `risk authorize-execution` 必須收到同一有效 Gate；缺失、錯週期、錯排程或控制面不明皆不可覆寫地拒絕。
- Portfolio Proposal 已明確保存 `as_of`；日盤同日歸零與夜盤 05:00 歸零資格均由 Context 與唯一策略 ID 證明。
- 日盤、夜盤、cash、共享帳戶彙總及 fail-closed E2E 已通過；全套 271 項 Tool 測試通過。
- 夜盤 15:00 入口的本機設定已恢復 `ACTIVE`，只作用於未來週期，不補跑 2026-07-29。

## 下一個交易週期的固定行為

1. 每個固定排程先執行 Watchdog；非 `run_primary` 或 `retry_authorized` 不得進入 Workflow。
2. 新風險前先建立 Automation Gate，再把同一 Gate 同時交給 Risk Evaluate 與 Authorization。
3. 若盤前終態、控制面、行情、持倉期間資格或任何雜湊無法驗證，Portfolio 維持現金。
4. Broker 狀態不明時先查 `execution-status` 與 `execution-reconcile`，不得盲目重送委託。
5. 日盤盤後與夜盤 05:10 檢討依完整 Ledger 建立 Readiness；缺任何必要排程即為 `operational_not_ready`。

## 尚未被證明的事

- 正式 Codex Automation Tool Handler 目前仍不可用，實際 Runtime 是否載入本機設定是 `unknown`。
- 同一 Scheduler 的第二觸發不能抵抗 Scheduler 整體停擺。
- 仍須由三個完整真實市場週期的 Start、Terminal 與 Readiness 證據證明營運時效。

在上述未知解除前，新風險必須失敗關閉；這不影響取消、停損、降低部位或強制歸零。
