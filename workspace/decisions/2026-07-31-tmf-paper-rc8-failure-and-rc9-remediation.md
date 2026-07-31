---
decision_id: tmf-paper-rc8-failure-and-rc9-remediation-20260731
created_at: 2026-07-31T14:05:08+08:00
owner: AI Hedge Fund Manager
status: approved_in_progress
decision_type: operational_qa_runtime_and_evidence_remediation
impact_scan_status: in_progress
unresolved_items: 7
---

# RC8 拒絕 Canary，建立 RC9 修正證據與故障驗收

## 決定

RC8 的正式 Operational QA Decision 為 `unknown`，依 `failed_closed` 政策拒絕
Canary。部分日盤、夜盤、跨午夜、Retry、Watchdog 與 Gmail Fallback 情境雖已
通過，仍不得拼裝成放行。

RC8 維持 Frozen；不得修改、補造、回填或重跑後覆寫其 Frozen Input 與失敗
Evidence。新風險 Automation、RC8 Canary 與 Windows Watchdog 繼續暫停。

建立全新 RC9，修正下列阻塞項：

1. QA Automation 必須在執行前納入 Tool Registry，並由正式控制面封存設定、
   Project、Host、工作目錄與 Run／Thread 關聯。
2. 正式控制面無法揭露 provider 的 actual model／reasoning 時，只能使用不可變
   Automation 設定與正式 Run 關聯證明執行路由；可觀測性限制必須明載，不得補造
   actual 欄位。
3. 相同 Schedule Attempt 採單一勝者 Exclusive Lease；第二個相同 Trigger 必須
   安全拒絕且不建立第二條流程，不再要求回傳原 Claim Token。
4. 新增只作用於隔離 QA Runtime 的原生 Ops／Report 故障探針，涵蓋 SQLite
   readonly、Report／Audit unavailable，並證明安全 Terminal 不被改寫。
5. QA Evidence 只能由正式 CLI 直接建立 UTF-8 不可變 Artifact；禁止用
   PowerShell `Tee-Object`、shell redirect 或聊天文字作為合格 Evidence。
6. Claim Token 與其他 capability material 只能存在程序記憶體；Repository、
   Log、Report、Outbox、Handoff 與可提交 Evidence 只能保存雜湊或去敏狀態。
7. RC9 的完整測試計畫必須在執行前凍結；Required Scenario 任一
   `failed`／`unknown` 即整體拒絕。

RC8 封存掃描另發現 Builder 的 `exact-ops-cli-lifecycle` Trace 也含原始 Claim
Token。該檔與 105 個 UTF-16 Receipt 一樣列為 `non_qualifying`，只保留本地失敗
痕跡且不得提交；RC8 Manifest 只保留其歷史雜湊引用，不得把該檔重新物化到遠端。

## RC8 正式結論

- Decision：
  `workspace/qa/decisions/operational-qa-decision-d14e6347a8dc075b1896.json`
- Result：`unknown`
- Terminal policy：`failed_closed`
- Canary／Operational Ready／New Risk：全部 `false`
- RC8 QA Automation：維持 `PAUSED`
- 105 個 UTF-16 Receipt：只保留為本地失敗痕跡；不得提交、刪除、改寫或揭露
  其中可能存在的 capability token。
- 1 個 Builder lifecycle Trace：已確認含 capability token；同樣不得提交、刪除、
  改寫或揭露。

## 安全邊界

- 不改資金、Risk 限額、Broker 權限、Paper 商品或 Live 政策。
- 不呼叫 Market、Strategy、Portfolio、Risk、Broker、Simulation、CA 或 Live。
- 不補跑錯過的市場週期；所有 RC9 測試均使用隔離、零交易、不可計入 Canary 的
  Rehearsal Runtime。
- 只有 RC9 全部事前、離線、正式 Automation Runtime 與 Audit 都通過，才可啟用
  RC9 Canary；Live 仍保持關閉。
