---
paths:
  - "internal/paper*/**"
  - "internal/agentpaper*/**"
  - "internal/multidaypaper/**"
  - "internal/runtime*/**"
  - "internal/opsruntime/**"
  - "internal/operationlog/**"
  - "cmd/**"
  - "deploy/host/**"
  - "tools/ops/**"
  - "scripts/check-paper.py"
---

# Paper Runtime

## 交易安全主線與非同步治理

- 交易安全主線只包含當下完成委託、部位、保護停損、取消、強制歸零、Snapshot、Reconcile 及其不可變 Terminal 所需的工作。
- Memory、Research、Repository Audit、AI Cost、Email 與通知、Review、Live Readiness、Git 都是非同步治理：不得延遲、阻止或改寫已完成的交易安全 Terminal，也不得回寫不可變的交易終態。
- 交易或當次必要證據失敗，可以阻止下一次新增風險或 Release 推進，但不得阻止取消、停損、Risk Exit 或歸零。
- AI Cost 超標只通知。全 Repository 的維護狀態不阻止工作。
- Runtime、Control Plane、Dependency 或 Evidence 狀態不明時，只能記為 `unknown` 或 `failed_closed`，不得推定成功。
- 任何失敗都不得擴大資金、Risk、Broker、Paper 或 Live 權限。
- 空手時查不到永豐不上鎖（`workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第五節第 1 條）。「空手」是三件事同時成立：帳本 0 口、沒有等待中的委託、上一次成功讀到永豐時是 0 口 0 掛單（`agentpaperexecution.flatLedger`）。此時帳戶快照讀取逾時或斷線（只有這兩種，`snapshotReadOutage`），Runtime 回 `broker_unavailable_flat`：每分鐘檢查、13:43 與 13:44 的收盤、盤後結算、15:00 夜盤開盤對帳、failure-safety 都略過那一步、不寫帳本、下一次再試；進場那一分鐘回的是「沒有送出」的終態，當天不進場、不留狀態不明的指令。Host 每次記一筆控制事件（stage `portfolio.broker`），同一步驟同一天記一則 `broker`／`flat-<步驟>` 告警。空手的例行檢查每 15 分鐘讀一次永豐，其間由帳本回答 `flat_verified_recently`。讀到永豐而對不上帳本（或因認證、資料異常而失敗）時，Runtime 刪掉帳本旁的 `<db>.account-reconciled.json`（08:15 盤前擷取讀到對不上的帳戶也刪）；這個標記不在的期間不算空手，之後永豐沒回應也照舊失敗，只有下一次讀成功而且對得上才重新寫入（`PortfolioCaller.accountInDoubt`）。用刪除而不是新增來記，磁碟滿了也記得住。不得放寬的部分：有部位、有掛單、認證失敗、資料異常、讀成功但和帳本對不上，都照舊失敗並走安全程序；`broker_unavailable_flat` 不是對帳成功，換版、修復、解鎖要求的 `reconciled` 不接受它；沒有讀到最新的帳戶狀態絕不送新單。

## Cycle 狀態語意

狀態定義在 `tools/ops/migrations/001_initial.sql`：Cycle 為 `planned → running → transaction_safe → governance_pending → completed`，任何不可驗證的狀態轉 `failed_closed`；Schedule 為 `due → claimed → running → terminal`，Lease 逾期且沒有 Terminal 時轉 `expired`。

- `transaction_safe` 只表示交易安全終態已封存，此時 `governance_pending` 仍可存在。
- 全部 required Schedule 與治理 Gate 完成，Cycle 才可 `completed`。`completed` 不得冒充策略驗證、Runtime Canary 或 Live Readiness，`completed` 這個字本身也不代表成功。
- 狀態只能前進。相同冪等鍵加相同內容可以重播；內容不同的衝突必須拒絕。
- 每個 `release_id + cycle_id + schedule_id + attempt` 只有一個 Claim 勝者。競爭的 Trigger 一律拒絕為 `schedule_claim_conflict`，不得取得原 Claim Token、開第二條流程或增加 Risk／Broker 權限。
- 有兩種 Watchdog，權限都不含啟動投資 Agent、Risk、Broker 或交易流程：
  - ops 週期 Watchdog（`ops schedule watchdog`）只標記缺漏與逾期並建立 Alert，不重跑流程。重試只依 Contract 的 `retry_policy` 由 Runtime 執行。
  - Host 容器 Watchdog 只檢查 Paper Container、Host Broker 與 Unix Socket，不健康時以 `aiql-agent-paper heal`（Go）重啟 Host Broker 與同一 exact digest 的 Paper 容器；仍不健康時 watchdog 單元以失敗結束並以 `systemd-cat -t aiql-alert -p err` 在 journal 留一行（本機沒有雲端指標）；Recovery Gate 存在時不重啟 Paper；Runtime 已在資料庫旁留下 `<db>.chain-invalid.json` 時也不重啟容器（重啟修不了證據，只會打斷降低風險的路徑），此時只在 Host Broker 的服務不是 active 或 socket 沒有在監聽（看 `/proc/net/unix` 的 listening 旗標；gateway 退出後殘留的 socket 檔不算，佇列滿但仍在監聽的 gateway 算活著，不重啟）時重啟 Broker，重啟後最多等 20 秒直到它再監聽才放開 tick 鎖，等不到也放開並在 log 寫明 Broker 仍未監聽；heal 先以非阻塞方式取得交易 tick 的 `portfolio-runtime.lock`，tick 進行中不重啟；取得後再確認沒有 Recovery Gate，重啟完成即釋放鎖再等健康。

## SQLite 與匯出

- Go Runtime 的 Paper、Risk、Broker、Reconciliation、Review、Runtime mutation 與 Alert 在同一個 SQLite Transaction 提交。SQLite 是營運紀錄的主資料源，永久 append-only；錯誤只能新增更正紀錄，不得就地修改或刪除（migration 的 `RAISE(ABORT ...)` trigger 強制）。
- SQLite、Log、Report、Outbox 與通知不得保存秘密、Claim／Session Token、原始帳號、原始收件地址或券商憑證；需要關聯時只保存單向 SHA-256。這些 capability material 只能短暫存在程序記憶體。
- 不得為每個事件在 Repository 建立鏡像檔。只有明確的備份、QA 或 Qualification 批次可以產生可重現匯出，並記錄範圍、來源資料庫版本與 SHA-256；目的完成後由產生它的工作移除。
- 資料庫檔、WAL 與 SHM 不得提交；Migration、Schema 與 CLI 必須提交。
- 事件鏈驗證的 mark 是資料庫旁的檔 `<db>.chain-mark.json`（`opsruntime.ChainMarkPath`）：平時是快取，不是證據、不進 schema，舊映像忽略它；只有下述「紀錄寫不進去而 mark 所指的列缺失或被改」的情況它是唯一的證人，此時任何人都不得刪它。任何驗證發現確定性損毀（mark 所指的列缺失或被改、任一列 hash 不符、`integrity_check` 非 ok）時，會在另一個檔 `<db>.chain-invalid.json` 寫入第一筆發現並保留，之後所有 HEALTHCHECK 與 Dashboard 讀者持續判定鏈無效，`serve` 不退出（讓取消、歸零、Snapshot、Reconcile 仍能 `docker exec` 進容器），但新增風險被三層拒絕：Runtime 的 `paper-portfolio open`／`open-daily` 在碰 Broker 前先唯讀驗證鏈（`opsruntime.RequireVerifiedEvidence`），紀錄存在或驗證不過就回 `runtime_evidence_invalid` 的未送單終態；Agent session（`RunAgentSession`）的進場走同一個驗證（executor 的 `EntryGuard`，Operation Log 記 `runtime_evidence_invalid`，驗證本身做不了時記 `runtime_evidence_unverified`），拒絕時不送單、session 以錯誤結束，Host 依既有規則標記不安全並暫停；Host 的 `openGuard` 看到同一個檔就拒絕進場；watchdog 的 heal 不重啟容器，只修實際沒在監聽的 Host Broker（見上）。紀錄本身寫不進去（磁碟滿、inode 用盡）時，那次驗證仍回報確定性失敗（錯誤包著 `opsruntime.ErrEventChainInvalid`）：發現的是某列 hash 或前一列不符時會刪掉 mark（unlink 不需要新的 inode），之後所有增量驗證退回全鏈驗證並再次撞到那一列；發現的是 mark 所指的列缺失或被改時 mark 保留，因為截斷後的鏈自己驗起來是乾淨的，mark 是唯一的證人，之後每次驗證繼續在它上面失敗（Owner 修復資料前不得刪這個 mark：刪了，下一次全鏈驗證會把截斷後的鏈驗成乾淨並放行進場；修好後由全鏈驗證自己重寫）；任何增量驗證在寫 mark 前發現它在這次通過期間被移除就不重寫，全鏈驗證已逐列驗過則照常寫回；`serve` 把寫不進紀錄當確定性失敗退出讓重啟重新驗證。只有 `integrity_check`／`quick_check` 才看得到的頁面損毀不在鏈驗證的覆蓋內：它們只讓 HEALTHCHECK 失敗，由 `serve` 的每日完整驗證寫入紀錄。直到 Owner 修復資料後移除該檔；移除它只是讓驗證重新計算，不是修復。Python 的 `ops db verify` 自行全鏈驗證，不讀這兩個檔。

## 計畫性暫停與恢復

暫停、切版與恢復由 Go 編排器強制（`internal/papercontrol` 的 `migration.go`、`deployment_upgrade.go`、`deployment_release.go`、`deployment_commit.go`、`deployment_recover.go`）。程式的實際行為如下，修改這段程式時不得移除：

- 任何 mutation 前先持久保存 pending：暫停前的 snapshot（`paper_was_active`、完整 timer set、Context、image）、執行程序身分與目標。
- **Migrate**（`migrate-daily`，以及有 Portfolio Context 時換 image 的 Paper `release`）：成功時啟用目標 Release 的完整 Portfolio timer set（`migrationMatches()`），不看暫停前的 `paper_was_active`。只有 `migrate-daily <release-id>/paused-validation-YYYY-MM-DD` 會設 `KeepPaused`：要求暫停前所有 Paper timers 已是 disabled／inactive（`deploymentRequirePausedRepair()`），成功後交易 timers 保持 disabled／inactive；只在 Owner 明確要求保持暫停時使用。Paper 原本已暫停時，image release 會自動改走 paused-validation。
- **Upgrade**（Host 與 Runtime 成對升級，`install-control <conf> <request.json>`）：`KeepPaused = paper_was_active != true`。原本在跑時，成功後啟用目標的完整 timer set；原本已暫停（包括 Owner 手動暫停）時保持暫停，接管不會替 Owner 恢復。它要求帳戶空手或只留著帳本上的多日部位（見下一條）、無 Gate、無 pending、服務閒置，而且整個 apply 必須在請求效期（最多 30 分鐘）內完成，逾期視為已知失敗並回滾。
- **留倉時的換版**（Migrate 與 Upgrade，`verifySettled()`／`carriedMultiDayOnly()`）：帳戶可以是空手，或「當日那一格是空的、沒有活動或未知委託、沒有等待中的委託意圖，而且券商各月份的淨部位（口數與方向）等於帳本上多日策略的部位」。多一口、少一口、方向相反或讀不到帳本，都照舊當成不是空手而拒絕。換版不平倉也不動留倉部位；啟用排程前還要確認目標 Program 有那一口所屬的多日策略（`carriedLotsOwned()`），沒有就是已知失敗、回到原 Release。帶著部位重開排程或解鎖只有兩種：換版自己的 resume，以及只有 Owner 能在主機執行的 `complete-recovery carried`、`portfolio-recover` 的 verify／resume（`Recovery.mayCarry()`；不帶參數的 `complete-recovery` 是 Agent 指令單唯一能送的形式，仍要求完全空手，主機也不自動解）。`recover-release` 等換版自己的復原、image-only release、清除殘留 Context 仍要求完全空手。盤前輸入用同一條規則（`agentpaperexecution.carriedMultiDayContracts()`）。
- **已知失敗**：同一個 transaction 內恢復原 image、Context、Host 檔案與暫停前的 timer set（`restoreMigration()`、`rollbackUpgrade()`）。Recovery Gate 存在或 Live 隔離不明時不自動恢復，改為保留 Recovery Gate。
- **終態不明**（Runtime mutation、容器命令或服務終態不明）：保留 pending 與 Recovery Gate（`holdOperation()`），不重送、不切回舊版。只能由正式恢復入口收尾：Migrate 與 image release 用 `aiql-agent-paper recover-release <原 pending 的 exact image>`（`RecoverRelease()`；進指令單之前由 Owner 在主機執行，之後 Agent 可依 `workspace/decisions/2026-11-12-paper-stage-agent-authority.md` 第一節第 4 項執行）；Upgrade 用同一份原請求執行 `install-control <conf> <request.json> recover`（`RecoverUpgrade()`）。恢復先證明原程序與容器世代已終止、Gate 沒有被其他安全動作取代，結果一律是 paused（`resume_required` 依原 `paper_was_active`），之後另走 verify／resume。
- **成功後不回滾**：commit 證據（`commit_proof`）持久化後，即使只剩清理失敗，也不回滾已接管的 target。清理只完成自有備份，不改 timers、Gate、Broker 或 Context，並保留 Owner 之後的手動暫停（`cleanupCommitted()`）。Upgrade 成功時 `clearPending()` 會移除自己的復原身分，`RecoverUpgrade()` 無法再執行，沒有退回舊 Bash Host 的路徑（`workspace/decisions/2026-10-19-go-paper-takeover.md` 決定 4）。
- Paper 原本在跑、Owner 要求部署後保持暫停時，不能直接用 paused-validation：先由 Owner 在主機執行 `aiql-agent-paper safe-close`（取消、歸零、對帳後停用交易 timers）安全暫停並確認終態，再走 paused-validation（safe-close 移除活動 Context 後的候選準備見 `docs/operations/paper-host.md`）。
- Broker、Risk、委託、部位、歸零或對帳的安全終態不明時保持暫停，先做 Snapshot、Reconcile 與 Recovery Gate。

操作程序與回報方式見 `paper-ops` skill。驗收的觀察值是：目標 Release 的完整 timer set 都是 enabled／active（`KeepPaused` 時都是 disabled／inactive）、exact image 與 Context／Program 一致、Live stopped。

## 完成回報

先寫出實際受影響鏈與預期終態。回報時分開寫 `code_fixed`、`control_plane_verified`、`runtime_started`、`full_cycle_completed`，四欄的值依 `paper-ops` 的 end-to-end-chain reference「完成回報欄位」；未實際走過的委託、成交、持倉、停損、歸零、對帳層另外逐層標 `not_observed`。

## 邊界

- Runtime 的秘密注入邊界以 `rules/security.md` 為準。
- 決策容器（`internal/paperday`、`internal/papercontrol` 的 `run-model`，由 `capability_model.go` 啟動）沒有網路、不取得任何 API key，只接受每日名單 Context；單日 Trial 與 Codex 已退役（`workspace/decisions/2026-10-29-retire-single-day-trial-and-codex.md`），不得加回模型呼叫或外部網路。
- 改到 Paper 控制、排程、恢復或部署路徑時，回報完成前執行 `safety-reviewer`。
