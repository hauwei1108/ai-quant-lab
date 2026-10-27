---
decision_schema_version: 1
decision_id: architecture-review-remediation-20261021
date: 2026-10-21
owner: Repository Owner
status: approved_for_bounded_development_and_release
decision_source: Owner reviewed the 2026-10-21 whole-project architecture review in the Claude Code session, read the layered recommendation list, and said "全都做"; the plan-change proposal with per-batch write sets was then approved in plan mode.
authority_effect: bounded_development_host_control_and_paper_release_of_existing_scope
investment_decision: false
risk_approval: false
execution_authorization: false
live_effect: none
---

# 架構 Review 修正

## 來源與範圍

2026-10-21 的全專案架構 review（Go Runtime、Python Tools、部署／CI、治理資料、Dashboard 五路深讀，交易安全級指控逐條回到原始碼核對）找出四層問題。Owner 看過分層建議後說「全都做」，並核准 plan-change 方案。範圍不變：不改策略、商品、Session、1 口與 TWD 4,000 硬上限、Risk 拒絕不可覆寫、Broker 唯一出口、Live 關閉。

## Owner 核准的批次

| 批次 | 內容 | 驗證階段 |
|---|---|---|
| B1 | Runtime 證據寫入與讀取：快照事件節流、finalize 冪等、事件鏈 watermark（migration 004）、HEALTHCHECK 改增量、`/paper/session` 單次重驗、Dashboard 增量驗證、SQLite 交易改 `BEGIN IMMEDIATE`、刪 `paperrisk.Evaluate` 佔位 | operational_release 之有界修復；safety-reviewer |
| B2 | Host 包：Watchdog heal 先取交易 tick 鎖、開機重抓秘密的 oneshot unit、Dashboard 容器改 bridge network 只 publish 127.0.0.1:8088 | safety-reviewer；Host 包 change set |
| B3 | 刪不可達程式：14 個 internal 套件、`cmd/quant-runtime`、`cmd/contractprobe`、`cmd/report`（含 `alert`／`alert-receipt` CLI 契約）與對應測試、Dockerfile 死建置 | milestone_verification |
| B4 | 治理資料對齊：Kill Switch 名實相符、Release 指標檔進 Git、`provisional_paper` 進生命週期與 Mandate 2.0.2、broker.py TMF 預設改 1.2.0、Windows 絕對路徑、文件漂移、日曆 `known_through` | development／milestone_verification；broker 預設改動 safety-reviewer |
| B5 | CI 補底：全量 `go build/vet/test`、四套 Python 測試、REGISTRY↔argparse 一致性、`papercontract` 測試、parity 調查、日曆覆蓋警告 | milestone_verification |
| B6 | `backtest validate` 支援 validation policy 2.1.0 | development |
| B7 | Codex 混合平面清理：無 Context 安全路徑先搬到 day plan 3.0.0 再刪 2.0.0、fixed lane 分支、ops.py 休眠分支、`report ai-cost` 與 model-routing 同退、無引用檔、Risk fixture 搬到測試目錄 | operational_release 之有界修復；safety-reviewer |
| B8 | Go 單一控制者：Paper 發布 Go 原生化、SSM 入口直達 Go、刪 bash 腳本與測試替身 | operational_release；每子批次 safety-reviewer |

## 方案內含的具體選擇（核准即確認）

1. `verified_account_snapshot` 只在帳戶或帳本有變化、距上次已記錄快照 ≥ 15 分鐘、或發生 open／close／exit／reconcile 時 append；其餘每分鐘風控只留在 Operation Log。代價：append-only 證據的風控粒度變成 15 分鐘。
2. 容器 HEALTHCHECK 改為一次 `quick_check` 加從 watermark 起的增量鏈驗證；完整 `integrity_check` 與全鏈驗證在 `serve` 啟動與每日台北 05:30 執行；完整驗證失敗寫入健康檔並讓 HEALTHCHECK fail closed。
3. 鏈驗證 watermark 是 migration 004 的單列快取表，可覆寫；事件表本身維持 append-only。
4. Kill Switch 不移除 Broker 子命令，改 REGISTRY、CLI.md、`workspace/README.md`、trading-safety-code 的文字，明寫緊急停止是 `agent-paper-deactivate`／`safe-close`。
5. 刪 Go `cmd/report` 與 `internal/alertstore`，REGISTRY 的 `alert`、`alert-receipt` 一併移除。
6. 不刪任何 Risk／Broker 政策檔；`risk-policy-1.1.0`／`1.2.0` 只搬成測試 fixture；`paper-broker-policy-tmf-1.0.0` 與 execution profile 的刪除另開 issue。
7. 現行 Paper Release 以指標檔 `workspace/releases/paper-current.yaml` 進 Git，每次 `paper-daily-migrate` 成功後由 Agent 更新並 commit；主機側 `workspace/automation/runtime-control/` 是工作副本，加入 `.gitignore`。
8. Dashboard 容器改 bridge network，只 publish `127.0.0.1:8088`，容器內監聽 `0.0.0.0:8088`。

## 明確不包含

- 策略、商品、Session、硬上限、Risk 規則、Broker 能力、Live 的任何改變。
- `tmf-foreign-positioning-agent-paper-daily-1.0.0` 自動化契約的刪除（現役策略 `tmf-foreign-options-agreement-only@0.1.0` 的執行參考 fallback；需新策略版本，另開 issue）。
- Dashboard 無人呼叫的 route 刪除、映像 `COPY . .` 瘦身（另開 issue）。
- 歷史 Validation、Decision、Evidence 的重跑或改寫。
- 任何由 Agent dispatch 的部署或 change set；部署步驟由 Owner 依 `/deploy` 執行。

## 更正 review 報告的兩項事實

- 日常 Paper 的盤前選擇不是純 deterministic：day plan 3.0.0 的 `daily_decision` 以 selector 2.0.0 在隔離 Codex 容器內於 roster 候選中選一或 cash，模型不可用時才走明示的 fallback。本決定不改這條路徑。
- 以 `go list -deps` 從五個正式入口計算可達性後，runtime、runtimecycle、runtimeintegration、policylease、paperentry、paperruntime、paperselection、paperbroker、strategycatalog、strategypapereval、toolclient、marketdata、contract、evidence 都是活的；真正不可達的是 alertstore、cli、integratedruntime、provenance、releaseauth、runtimeexecutor、runtimehost、runtimetask、schedulemanifest、scheduler、strategyengine、strategyengineadapter、strategyeval、strategyrepository 與三個 cmd。B3 以此為準。

## Rollback

程式批次以 `git revert` 單一 PR 回復；Paper release 以 `paper-release-recover` 回原 exact digest（migration 004 只新增表，舊映像照常開啟）；Host 包以 change set 帶前一個 bundle SHA 重裝；治理檔變更由 Git 歷史復原且不影響 Runtime。

本決定不授予新的交易、Risk、Paper 或 Live 權限，也不取代各批次要求的 safety-reviewer 檢查與 Owner 的部署操作。

## 更正（2026-10-21，B1 safety-reviewer 審查後）

- 選擇 3 原寫「鏈驗證 watermark 是 migration 004 的單列快取表」，Rollback 段原寫「migration 004 只新增表，舊映像照常開啟」。這與程式不符：`applyAndVerifyMigrations` 會拒絕 `schema_migrations` 中它不認識的版本，套用 004 後前一版映像打不開正式 SQLite，回滾不可行。實作改為資料庫旁的 sidecar 檔 `<db>.chain-mark.json`（`opsruntime.ChainMarkPath`）：schema 不變、不新增 migration、舊映像忽略此檔；「可覆寫、是快取不是證據」的性質不變。
- 補強 fail closed：mark 所指的列缺失或被改時，增量與完整驗證都判定無效且不覆寫 mark；完整驗證在 mark 之前的列發現損毀時刪除 mark，讓增量讀者改走全鏈驗證；任何確定性失敗（mark 所指的列缺失或被改、任一列 hash 不符、`serve` 完整驗證的 `integrity_check` 非 ok）寫入獨立的 `<db>.chain-invalid.json`（第一筆發現保留，mark 寫入者不碰它，所以並行的 mark 寫入不能抹掉它），之後所有 HEALTHCHECK 與 Dashboard 讀者持續判定無效，直到 Owner 修復證據並移除該檔。`serve` 遇到確定性失敗不退出，只讓 HEALTHCHECK 失敗，因為取消、歸零、Snapshot、Reconcile 都要 `docker exec` 進這個容器（證據失敗可擋新增風險，不得擋降低風險）。HEALTHCHECK 不再依賴 health 檔。
- 日盤 finalize 的 no-op 只在距上次已驗證帳戶快照不到 15 分鐘時成立，之後的重複 finalize 重新向 Broker 對帳；`reconcile_required` 的那次讀數即使帳戶事實未變也一律寫入鏈。

## 更正（2026-10-21，B1 第三輪 safety-reviewer 審查後）

- 上一段寫「`serve` 遇到確定性失敗不退出，只讓 HEALTHCHECK 失敗」，但當時沒有任何新增風險的路徑讀 HEALTHCHECK 或紀錄檔，等於拿掉了舊的「重啟迴圈擋住一切」卻沒放回「擋新增風險」。現在新增風險由三層拒絕：Runtime 的 `paper-portfolio open`／`open-daily` 在任何 Broker 呼叫前以唯讀 store 做增量鏈驗證，紀錄存在或驗證不過即回 `runtime_evidence_invalid` 的未送單終態；Host 控制面的 `openGuard` 看到 `<paper>/runtime/runtime.sqlite3.chain-invalid.json` 就拒絕進場（不再啟動決策 worker）；watchdog 的 heal 看到同一個檔不重啟容器。取消、歸零、poll-risk、close、finalize、Snapshot、Reconcile 與所有 recovery 入口都不讀這個檔。
- store 自己發現鏈損毀但寫不進紀錄檔時（磁碟滿、inode 用盡、唯讀掛載），錯誤改為包住 `opsruntime.ErrEventChainInvalid`，`serve` 將它與 `integrity_check` 的紀錄寫入失敗同樣處理：記錄再失敗就退出，讓重啟重新驗證，不會在沒有任何紀錄的情況下繼續跑。

## 更正（2026-10-21，B1 第四輪 safety-reviewer 審查後）

- heal 在紀錄存在時原本連 Host Broker 都不修；改為仍重啟 Host Broker（取消、停損、歸零、對帳都要經過它），只跳過容器重啟。
- 紀錄寫不進去時，發現損毀的那次驗證同時刪掉 `<db>.chain-mark.json`，讓 HEALTHCHECK 與進場前檢查退回全鏈驗證而持續判定無效；任何驗證在寫 mark 前發現它在這次通過期間被移除就不重寫並判定無效。只有 `integrity_check`／`quick_check` 才看得到的頁面損毀仍只靠 HEALTHCHECK 失敗與 `serve` 每日完整驗證的紀錄。
- Qualified Paper Trial 的進場加入同一個檢查：Runtime 的 session 在送出進場單前以唯讀 store 驗證鏈（`AgentExecutorConfig.EntryGuard`），Host 的 `trialGuard` 看到紀錄就拒絕啟動 session。

## 更正（2026-10-21，B1 第五輪 safety-reviewer 審查後）

- 第四輪寫「紀錄寫不進去時，發現損毀的那次驗證同時刪掉 mark」，但 mark 所指的列缺失或被改（資料被截斷）時 mark 是唯一的證人：刪掉它，下一次全鏈驗證會把截斷後的鏈驗成乾淨的。現在只有某列 hash 或前一列不符才刪 mark（全鏈重驗會再撞到那一列）；mark 所指的列缺失或被改時 mark 保留，之後每次驗證繼續在它上面失敗。「寫 mark 前發現它被移除就不重寫」只套用在增量驗證；全鏈驗證已逐列驗過，照常寫回。
- 紀錄存在時 heal 原本每五分鐘無條件重啟 Host Broker（HEALTHCHECK 持續紅燈時 watchdog 每五分鐘呼叫 heal），會不斷打斷降低風險的 Broker 連線。改為只在 `aiql-host-broker.service` 不是 active 或 `/run/aiql-broker/broker.sock` 不存在時重啟，並在釋放 tick 鎖前有上限（20 秒）地等 socket 出現。
- Trial 進場的 Operation Log 原本不分原因一律記 `runtime_evidence_invalid`；現在只有錯誤包著 `opsruntime.ErrEventChainInvalid` 才記它，驗證本身做不了（資料庫打不開）記 `runtime_evidence_unverified`，兩者都拒絕進場。session 的接線抽成 `sessionEntryGuard` 並有單元測試。
- 第四輪對 Trial 的描述「回 `runtime_evidence_invalid` 的未送單終態」不精確：Trial 進場被拒時是不送單、session 以錯誤結束，由 Host 既有規則標記不安全並暫停，不是 Portfolio 那種未送單終態。`.claude/rules/paper-runtime.md` 已改寫。

## 更正（2026-10-21，B1 第五輪與 B7 follow-up 的 safety-reviewer 審查後）

- 第五輪寫 heal「有上限地等 socket 出現」，但 gateway 只在啟動時 unlink socket 檔、退出時不刪，unit 停掉後殘留的檔會讓 `test -S` 立刻成立，等待在第一輪就結束。現在 heal 以實際 connect（`broker_listening`，用主機上 gateway 自己的 python3）判斷 Broker 是否在監聽：重啟條件與等待迴圈都用它，最多等 `BROKER_SOCKET_WAIT_SECONDS`（20 秒），等不到也放開 tick 鎖並在 log 寫明 Broker 仍未監聽。測試補上「unit 停掉且 socket 檔殘留」、「重啟後 listener 出現」兩種情況。
- 規則文字原本把 mark 一律寫成快取。紀錄寫不進去而 mark 所指的列缺失或被改時，mark 是唯一的證人，Owner 修復資料前不得刪它；`.claude/rules/paper-runtime.md` 已補明。
- Portfolio 的 `paper-portfolio open`／`open-daily` 原本不分原因一律記 `runtime_evidence_invalid`；現在與 Trial 共用 `opsruntime.EvidenceRefusalCode`：錯誤包著 `ErrEventChainInvalid` 記 `runtime_evidence_invalid`，驗證做不了記 `runtime_evidence_unverified`，兩者都是未送單終態。
- 審查留下的窄窗口另開 issue：#125（紀錄寫不進去時 `serve` 退出形成重啟迴圈，可能擋住 `docker exec` 的歸零）、#126（mark 寫入沒有 compare-and-swap、hash 不符刪 mark 後的第二次截斷、heal 看不出卡住但仍在監聽的 gateway、gateway 退出不 unlink socket）。本批不處理。
- a5da661 的 commit message 說「沒有活動 Context 的舊映像回報 fixed plan 時 Host 檢查會 fail closed」，這個情境到不了：`paper-control plan` 沒有有效的 daily Context 就回 `active_binding_invalid`，有的話一律輸出 3.0.0 plan，所以刪掉 fixed 分支只是防禦性收緊，Host 的六個 `plan()` 呼叫點行為不變。commit message 不改寫（歷史只在 Git），以本段為準。
- 無 Context failure-safety 的 Broker 身分 `contextUnavailableTaskID` 補上測試（非空、符合 Broker owner 規則、`NewShioajiBroker` 接受）；`cmd/quant-cloud-runtime/main.go` 與 `internal/paperday/profile.go` 兩處仍提到 fixed lane 的註解已改。

## 更正（2026-10-21，B1 第六輪 safety-reviewer 審查後）

- 第六輪用 connect 探測 Broker 是否在監聽，但 Linux 的 AF_UNIX 在 accept 佇列滿時立刻回 EAGAIN，單執行緒 gateway 正在跑最長 150 秒的工具呼叫時佇列就可能滿，探測會把活著的 Broker 判成沒在監聽而重啟它，砍掉正在跑的取消或歸零；每次探測也在 gateway 的 journal 留一筆 BrokenPipe traceback。現在 `broker_listening` 改讀 `/proc/net/unix`：路徑相符且旗標 `00010000`（listening）才算活著，不開連線、不依賴 python3；佇列滿仍算活著。測試新增「佇列滿的 Broker 不重啟」案例。
- `EvidenceRefusalCode` 原本插在 `RequireVerifiedEvidence` 的 doc comment 與宣告之間，已搬到 doc comment 之前；heal 的開頭註解被插入的函式切成兩段，已恢復；新測試改名為 `TestContextUnavailableIdentityIsABrokerExecutionOwner`（它不測 Risk）。Windows 上只跳過需要 Unix socket、fork 與 `/proc/net/unix` 的四個 heal 案例，其餘照跑。
