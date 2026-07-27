---
name: execute-orders
description: 讓 Execution Agent 對已通過 Risk Tool 的明確委託使用 broker CLI 執行 Paper、Simulation 或經人類明確授權的交易，並處理冪等、成交、拒單、取消與對帳。當 Portfolio handoff 已核准且需要實際執行或查詢券商狀態時使用。
---

# 執行委託

1. 讀取 `rules/authority.md`、`agents/execution/AGENT.md`、任務 Context 與已核准 handoff。
2. 先由 Risk Tool 將 Proposal、Context、Snapshot 與核准 Decision 封裝成短效 Execution Authorization。
3. 使用 Broker CLI 查詢模式、帳戶能力、Kill Switch、現有部位與委託，不輸出帳號或秘密。
4. 正式環境 Kill Switch 為啟用、狀態遺失或無法驗證時立即停止；Paper／Simulation 不得切換到正式環境。
5. 先執行 `execution-submit --dry-run`，核對 Authorization、方向、開平倉、口數與唯一委託識別碼。
6. 只有任務 Context 明確允許、Risk Tool 已核准且 Authorization 未過期時才可執行。
7. 使用 `execution-status` 追蹤狀態；需要取消時先 dry-run，再使用 `execution-cancel`。
8. 完成後執行 `execution-reconcile`；正式帳務另使用 `broker reconcile`。
9. 日內 Paper 依Context授權的Session執行：
   - 日盤在完整日盤證據可用後，依序執行`paper-settle`、`paper-monitor-stops`、`paper-close-eod`、`paper-snapshot`、`risk monitor`與`execution-reconcile`。
   - 夜盤以新鮮、時段正確且明確契約的唯讀Quote結算與監控；04:55起先執行`paper-monitor-stops`，再執行`paper-close-session`。05:00後用完整夜盤Summary建立`paper-snapshot`並確認零部位。
   - 共用日夜盤帳戶使用`paper-aggregate-snapshots`把兩個Task的已驗證Snapshot交給Risk；非目前Context仍有部位時命令必須拒絕。
10. 正常執行不寄Email。異常必須先以Report CLI建立去識別Outbox；只有活動Context標記Gmail為`connected_and_verified`、Outbox為`pending_connector_delivery`且尚無同Alert回執時才可寄給本人，成功後立即執行`report alert-receipt`。Connector失敗時只保留Codex與Outbox，不得聲稱Email已送達。
11. 將結果交給 Review Agent。

禁止直接使用 Shioaji SDK。任何歧義、Risk 拒絕、帳務不一致或重複委託風險都必須停止。
