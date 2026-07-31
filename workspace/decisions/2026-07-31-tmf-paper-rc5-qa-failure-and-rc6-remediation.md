---
decision_id: tmf-paper-rc5-qa-failure-and-rc6-remediation-20260731
created_at: 2026-07-31T11:40:32+08:00
owner: AI Hedge Fund Manager
status: approved_in_progress
decision_type: operational_qa_failure_remediation
impact_scan_status: in_progress
unresolved_items: 7
---

# RC5 QA 失敗與 RC6 修復

## 決定

依基金經理人「照你說的做」及「好的請繼續」的授權，接受獨立 Operational QA 對
`tmf-paper-rc-20260731-5` 的失敗判定，不放寬驗收標準，也不把 RC5 送入 Canary。

- RC5 已退役並保留全部不可變 QA 證據。
- 新 Release 為 `tmf-paper-rc-20260731-6`，使用 Contract 1.9。
- 建置者必須在 Release 凍結前完成逐情境 Replay 與 Operational Preflight，並把其
  Manifest、Result 與每一份 Trace 綁進同一 RC6 Release。
- 獨立 QA 必須先凍結測試計畫，再重新執行相同情境；建置者的 Preflight Trace
  只能是 Release Input，不能冒充獨立 QA Evidence。
- 修正無 Cycle 時 Watchdog 無法偵測啟動失敗的缺口；不因此取得 Market、Portfolio、
  Risk、Broker、Paper 下單或 Live 權限。
- 當 SQLite／Report／Outbox 故障導致正常通知路徑不可用時，正式 Automation
  可使用已批准的 Gmail Connector 寄出緊急告警；後續必須在控制面恢復後補登
  去敏 Receipt。告警失敗不得容許增加風險。

## 安全邊界

- 日盤盤前、夜盤盤前與夜盤進場三個新增風險入口持續暫停。
- 不補跑已錯過的市場時窗，不建立或回填 Cycle、委託、部位或成交。
- 不呼叫 Risk 或 Broker，不接觸 Simulation、CA 或正式帳務。
- QA 結果為 `failed`、`unknown` 或 Evidence 不完整時一律維持 Fail Closed。
- 只有同一 Frozen RC6 的獨立 QA `canary_entry: passed`，且所有 Runtime Gate
  通過後，才可恢復未來週期的 Paper Canary 入口。

