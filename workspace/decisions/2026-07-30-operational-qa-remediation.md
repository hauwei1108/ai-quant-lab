---
decision_id: operational-qa-remediation-20260730
created_at: 2026-07-30T08:44:51+08:00
analysis_as_of: 2026-07-30T09:03:00+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_operational_qa_remediation
impact_scan_status: completed
unresolved_items: 0
---

# 日夜盤營運QA非架構修復

## 授權與範圍

基金經理人於2026-07-30要求執行既定改進計畫，只有需要改變既有重大治理邊界時才停止請示。
本決定只處理不改變市場、商品、日夜盤、資金、Risk、Broker、Paper／Live權限、排程時間或
策略生命週期的缺口：

1. Report Tool加入Operational Preflight不可變更正鏈；原Result、修正版與來源證據全部保留。
2. 將已在既有Commit修復的Report測試Fixture隔離與Terminal參數契約，以雜湊綁定Resolution正式結案。
3. 新增直接載入目前TMF正式Automation契約與Tools Registry的日／夜盤完整週期E2E，覆蓋全部10個排程、
   三個連續Canary週期、固定排程缺失、04:55遲到及控制面unknown阻擋新風險。
4. Gmail Connector輸入在送出前遭Schema拒絕時，只允許確認無Receipt後依正式Schema更正一次；
   Connector接受、狀態不明或第二次失敗後禁止盲目重寄。

## 不在本決定內

下列項目會改變完成定義、治理阻擋或排程，必須另由基金經理人決定：

- 歷史AI Cost硬違規在完成修復後是否仍永久阻擋全部未來Repository Release。
- `control_plane_unknown`、`completed_with_major_anomaly`及Risk拒絕等Outcome哪些可計入營運Readiness。
- 是否把交易安全關鍵路徑與非同步Repository／Memory／AI Cost治理工作拆成不同終態。
- 是否將夜盤強制歸零改為04:45準備、04:50主要執行、04:55安全看門。

## 安全效果

- 本決定不呼叫Broker、不建立Paper或Simulation委託、不登入正式帳務。
- 不變更任何Automation的時間、狀態、Prompt或模型。
- 不重寄2026-07-30尚無Receipt的歷史夜盤Outbox。
- Live、資金、Risk上限與策略資格均無變化。

## 驗證

- Report Tool測試：63項通過。
- 正式Automation契約E2E：4項通過。
- Portfolio→Risk→Paper Broker日夜盤E2E：7項通過。
- 全部Tool測試：299項通過。
- Repository Audit：Preflight舊雜湊阻擋已由唯一更正鏈解除；只保留既有AI Cost
  `unplanned_retries_exceeded`一項重大治理待決。
