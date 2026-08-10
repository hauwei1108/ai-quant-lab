---
name: execute-orders
description: 讓Execution Agent對已通過Risk Tool的明確委託使用broker CLI執行Paper、Simulation或經人類明確授權的交易，並處理冪等、成交、拒單、取消與對帳。當Portfolio Decision與Risk Authorization已核准且需要實際執行或查詢券商狀態時使用。
---

# 執行委託

1. 讀取`rules/authority.md`、`agents/execution/AGENT.md`、任務Context、已封存Portfolio Decision與Risk Authorization；不要求例行Repository Handoff。
2. 先由 Risk Tool 將 Proposal、Context、Snapshot 與核准 Decision 封裝成短效 Execution Authorization。
3. 使用 Broker CLI 查詢模式、帳戶能力、Kill Switch、現有部位與委託，不輸出帳號或秘密。
4. 正式環境 Kill Switch 為啟用、狀態遺失或無法驗證時立即停止；Paper／Simulation 不得切換到正式環境。
5. 先執行 `execution-submit --dry-run`，核對 Authorization、方向、開平倉、口數與唯一委託識別碼。
6. 只有任務 Context 明確允許、Risk Tool 已核准且 Authorization 未過期時才可執行。
7. 使用 `execution-status` 追蹤狀態；需要取消時先 dry-run，再使用 `execution-cancel`。
8. 完成後執行 `execution-reconcile`；正式帳務另使用 `broker reconcile`。
9. 日內 Paper 依Context授權的Session執行：
   - 日盤在完整日盤證據可用後，依序執行`paper-settle`、`paper-monitor-stops`、`paper-close-eod`、`paper-snapshot`、`risk monitor`與`execution-reconcile`。
   - 夜盤以新鮮、時段正確且明確契約的唯讀Quote結算與監控；04:45停止新風險、用正式Tool
     暫停一般Monitor並交由分層歸零接管，再檢查Event Chain；04:50先執行
     `paper-monitor-stops`再執行`paper-close-session`，04:55由獨立安全Automation重驗並
     必要時降低曝險，05:00由另一獨立Automation以最終Snapshot與Reconcile確認零submitted
     及零部位。
   - 共用日夜盤帳戶使用`paper-aggregate-snapshots`把兩個Task的已驗證Snapshot交給Risk；非目前Context仍有部位時命令必須拒絕。
10. 正常執行不寄Email。異常必須先以Go `report alert`建立去識別SQLite Alert；只有活動Context已放行正式Go Gmail Delivery Adapter、Alert處於可投遞狀態且尚無同Alert投遞結果時才可寄給`fund_manager`別名。`report alert-receipt --alert-id`只能查詢Runtime自動寫入的狀態，不能人工建立回執。Adapter明確失敗或結果不明時只保留SQLite Alert；結果不明不得重送，只有明確失敗才可重試，不得聲稱Email已送達。
11. 將結果交給 Review Agent。

取消、停損、降低部位、強制歸零及Execution Reconcile是不得被Memory、Repository Audit、
AI Cost、Research、通知或Live Review阻止的交易安全關鍵路徑。

禁止直接使用 Shioaji SDK。任何歧義、Risk 拒絕、帳務不一致或重複委託風險都必須停止。
