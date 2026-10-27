---
decision_schema_version: 1
decision_id: storage-single-owner-20261027
date: 2026-10-27
owner: Repository Owner
status: approved_for_implementation
decision_source: On 2026-10-27 the Owner asked whether storage could follow Freqtrade, chose option B (Dashboard reads through a Runtime API) on the decision card for D1, answered "要" to D2, and approved the plan-change proposal workspace/plans/2026-10-27-storage-single-owner.md by merging PR #148.
authority_effect: no_change_to_paper_or_live_authority
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# Runtime 儲存：一個資料庫一個主人

## Owner 決定（2026-10-27）

1. `runtime.sqlite3` 與 `operation-log.sqlite3` 只由主人容器（Paper：`aiql-operational`）開啟。主人以外的程式只經主人產生的快照或主人提供的讀取 API 取得資料。
2. D1 選 B：Dashboard 改走讀取 API。讀取模型在 Paper 容器內執行，以 Unix socket 提供現有 GET-only 路由；不開 TCP 埠、不新增 inbound。Dashboard 容器只保留 OAuth、頁面、CSP 與轉送，不再掛載任何 Runtime 資料庫。
3. D2 選「做」：既有正式資料庫的 schema 只由 Go Runtime 遷移；Python `ops.py` 只能為全新資料庫建立 schema，遇到落後的既有資料庫 fail closed。

## 實作細節（Agent 依方案決定）

- 讀取 API 是 `serve` 的子程序 `quant-cloud-runtime read-api`：自設 `oom_score_adj` 1000（記憶體不足時第一個被回收，不連帶交易程序）、`GOMEMLIMIT=192MiB`、`GOMAXPROCS=1`，環境變數只帶必要路徑，不繼承 Shioaji／FinMind 秘密；結束時由 `serve` 退避重啟，不影響 `serve`。
- Paper 容器記憶體上限由 512m 調為 768m（原交易用量加讀取 API）；Dashboard 容器由 256m 調為 128m（`GOMEMLIMIT=96MiB`）。
- Development 研究摘要仍只掛在 Dashboard 容器，由它補進策略頁回應；Paper 容器不讀 Development 研究資料。
- 移除只為舊 Dashboard 直接讀檔存在的部分：runner 的 `-shm` 前置探測、`configuration-mounts` 指令、`AIQL_DASHBOARD_CONFIGURATION`、Dashboard image 內的 `strategies`／`rules/calendars`、`ops db migrate`。

## 不包含

- 合併兩個資料庫、把寫入收進單一常駐程序、改 schema 或事件鏈、改 Risk／Broker／Execution 行為、Live 權限。

## 發布與回退

- 需要一次 Paper Release（image 與 Host 控制包）後，再一次 Dashboard Release。順序相反時 Dashboard runner 找不到 `<paper>/read-api` 會以 path_missing 停住並每 30 秒重試，不影響 Paper。
- repair 讀帳本改用 `paper-portfolio ledger`，只有含本變更的 image 才有。repair 的原 image 或目標 image 早於本變更時，repair 在任何修改前或回滾時以 `repair_ledger_invalid` 停住（保留 pending 與 Recovery Gate，Paper 維持暫停），不會繞回直接讀檔；所以本變更的 Paper Release 本身不要走 repair 路徑。
- 回退：Dashboard 退回前一版即恢復直接讀檔（Paper 的 runtime 目錄未變）；Paper 退回前一版只是不再提供讀取 API。
