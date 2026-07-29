---
decision_id: automation-operational-reliability-hardening-20260729
created_at: 2026-07-29T15:10:29+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_and_automation_safety_hardening
impact_scan_status: completed
unresolved_items: 0
---

# 日夜盤營運可靠性強化

## 建議

在不擴大 Paper、Live、Risk 或 Broker 權限的前提下，先完成下列營運可靠性修復，
通過離線 E2E 與 Audit 後再讓未來交易時段累積真實 Canary：

1. 以版本化 Automation 契約定義主排程、一次重試觸發、啟動／終態截止時間。
2. 重試只可取得「執行尚未開始之 Workflow」的一次不可變 Claim；已有 Start
   Ledger、超過啟動截止或狀態不明時不得重跑。
3. Execution／Broker 逾時不得盲目重送；必須先依既有
   `execution-status`／`execution-reconcile`確認唯一 `client_order_id`。
4. 對活動日盤與夜盤 Context 啟用 Risk Automation Gate 硬閘門；Risk Tool
   必須驗證同週期、同排程、同契約且 `new_risk_permitted=true` 的不可變 Gate。
5. 建立日盤與夜盤離線加速 E2E，覆蓋 cash、成功 Paper 開平倉與 fail-closed。
6. 修正 Run 摘要中的策略命名漂移，唯一正式 ID 仍由 Context、Signal、Proposal
   與 Strategy Registry 決定。
7. Codex Automation 正式 Tool Handler 不可用時，僅能以受控 TOML 備援同步
   既有 Automation；設定狀態不得冒充實際 Runtime 已驗證。

## 證據

- 2026-07-28 日盤因策略 Config 日期視窗停止。
- 2026-07-28 夜盤缺少 14:15 盤前 Artifact，只完成失敗關閉檢討。
- 2026-07-29 日盤盤前遲到且 Proposal 缺少持倉期間資格。
- 2026-07-29 14:15 夜盤盤前在 14:25 截止後仍缺 Run／Ledger；15:00
  進場依安全決定暫停。
- 2026-07-29T15:05:00+08:00 再次確認 Repository 仍無 Automation
  Run Ledger；九個正式 Automation Tool `view` 均回傳
  `No handler registered`。

## 風險與替代方案

- 增加一次重試觸發會增加短路執行次數與少量 Token；使用不可變 Claim、
  Start Ledger 與狀態短路限制成本及重複執行。
- 同一 Scheduler 的第二觸發不能抵抗整個 Scheduler 停擺，因此仍須由
  Run Ledger、下游狀態閘門及 Email 告警失敗關閉。
- Risk Gate 會在控制面無法驗證時拒絕新風險；這是安全要求，不得以本機
  `status=ACTIVE` 取代 Runtime 證據。
- 不採用 Windows Task Scheduler 或未治理的背景服務，避免形成 Broker／Risk
  之外的新執行出口。

## 生效後影響

- 新版 Automation 驗證契約與版本化 Automation Risk Gate Binding Policy。
- 日夜盤 Context 內容與 SHA-256 不變；Risk Tool 透過獨立 Binding Policy
  綁定 Context，避免為營運控制面修改不可變投資 Context。
- Report CLI、Risk CLI、Workflow、Tools Registry、既有 Automation Prompt
  與 RRULE。
- 離線 E2E、單元測試、Audit、決策影響固定點與版本控制同步。
- Live 保持關閉，Paper 資金、口數與損失限額完全不變。

## 決策影響掃描

- 掃描紀錄：`workspace/decisions/2026-07-29-automation-operational-reliability-hardening-impact-scan.yaml`
- 已同步：契約、Binding Policy、Report、Risk、Portfolio、Workflow、Registry、
  Automation、測試、Run、Handoff與報告。
- 不需修改及理由：策略規則、Investment Mandate、資金、費率、Broker 權限及 Live Gate 均不變。
- 受影響雜湊與Automation：日盤四個及夜盤五個關鍵 Automation。
- 測試與Audit：關鍵路徑90項、九個Tool全套271項通過；Repository Audit
  1,632項檢查、阻斷失敗0，另保留4項既有非阻斷歷史缺口。
- 第二次掃描結果：2026-07-29T16:03:50+08:00完成；新發現項目0。
- 未處理項目：0。

## 生效限制

- 本次只代表內部實作與離線發佈閘門完成，不代表真實 Scheduler 已可靠。
- Codex Automation Tool Handler 仍回傳 `No handler registered`；本機設定已驗證，
  Runtime仍為`unknown`，不得用來通過新風險控制面檢查。
- 只有未來三個完整市場週期均取得`operational_ready`，才可宣稱營運時效已驗證。
- 夜盤入口恢復只作用於未來週期，不補跑2026-07-29已錯過的15:00／15:03。

## 人類決定

使用者於本 Session 指示「把該做的都做，用 /goal 模式」，批准在上述安全邊界內
完成營運可靠性修復；未批准 Live、正式委託、提高曝險或放寬 Risk。
