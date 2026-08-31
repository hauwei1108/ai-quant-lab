---
decision_schema_version: 1
decision_id: zero-position-stale-paper-context-recovery-20260831
created_at: 2026-08-31T09:36:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_source: 使用者在私人 Owner Thread 批准補上永久安全復原功能，並要求修復完成後重新開啟固定策略 Paper
decision_type: paper_recovery_control
authority_effect: risk_reducing_recovery_only
investment_decision: false
risk_approval: false
execution_authorization: false
paper_expansion_permitted: false
live_effect: none
---

# Zero-position stale Paper Context recovery

## Human decision

Owner 批准新增一個受限的正式 Recovery 動作，處理 Paper session 失敗後殘留的 Simulation Broker Context。該動作只能在四個固定 Paper timers 都是 `disabled`／`inactive`、活動 Runtime Context 已移除，且 Broker 即時 Snapshot 明確驗證 `current_total_contracts=0`、`position_count=0` 時移除殘留 Broker／Market Context。

無法驗證零部位、Context 不是既有 TMF Simulation 格式、Host Broker 不健康或任一 timer 未安全暫停時，一律保留 Context 並失敗關閉。這個動作不得送委託、取消委託、啟用排程、清除 Recovery Gate、改變策略／Risk／Broker 行為或觸及 Live。

殘留 Context 清除後，仍須經既有 `agent-paper-recovery-status` 再次確認零部位，完成 exact-image 發布、同 Runtime 無委託演練及活動 Context 驗證後，才依現行固定單一策略 Experimental Paper 邊界重新啟用四個 timers。
