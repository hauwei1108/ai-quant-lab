---
decision_id: tmf-paper-rc7-failure-and-rc8-remediation-20260731
created_at: 2026-07-31T12:45:30+08:00
owner: AI Hedge Fund Manager
status: approved_in_progress
decision_type: operational_qa_evidence_contract_remediation
impact_scan_status: in_progress
unresolved_items: 5
---

# 封存 RC7 並以修正後證據契約建立 RC8

## 決定

RC7 的獨立 Replay 30/30、完整回歸 94/94 與 Audit 均通過，但 Required QA 發現兩項
阻塞缺陷，因此 RC7 維持 Frozen 且不得進 Canary：

- `ops evidence export`只輸出 pending Event，新的 QA Evidence Root 無法取得完整事件鏈。
- Ops Preflight 重跑會因動態時間寫入相同 canonical path 而衝突；Report 重跑只回傳
  Plan 前 canonical Result，兩者都缺少可證明 Plan 後執行的獨立回執。

RC8 必須：

- 支援`ops evidence export --complete-chain`，將全部 Event 重放至新的 Evidence Root。
- Ops 與 Report Preflight 保留 canonical Result 冪等，且每次執行另建不可變 Execution Receipt。
- 使用 Contract 2.1、全新 Automation Definition、Scenario、Builder Trace、Preflight、
  Release Manifest、事前 QA Plan 與 post-Plan Evidence；不得沿用 RC7 通過結果。

## 安全邊界

- 新風險入口繼續暫停；Windows Watchdog 繼續 Disabled。
- 不補跑錯過週期，不呼叫 Market 投資分析、Portfolio、Risk、Broker、Simulation、CA 或 Live。
- RC8 只有在獨立 QA 的全部 Required Pre-Canary 情境通過後，才可進 Canary。

