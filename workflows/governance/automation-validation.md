# Automation 營運驗證與 Canary Workflow

## 目的

驗證的對象不是 TOML 是否標示 `ACTIVE`，而是指定 Automation 是否在正確的
台北時間啟動、完成必要交接、留下雜湊可驗證的 Run，並在不確定時停止新風險。
本 Workflow 只建立驗證 Artifact，不呼叫券商、不變更排程，也不授予 Paper 或
Live 交易權限。

活動契約：`workspace/automation/contracts/tmf-experimental-paper-1.1.0.yaml`。

## 每個關鍵排程的固定程序

1. 先依 `workflows/governance/alert-triage.md` 取得含時區的台北時間。
2. 固定時間排程先執行`report automation-watchdog`：
   - `run_primary`或`retry_authorized`才可繼續；重試只可取得一次不可變Claim。
   - `skip_completed`或`skip_in_progress`立即短路，不得重複執行。
   - `fail_closed_*`時封存cash／異常，不得補造Run或建立新風險。
   - 日盤盤前08:18、日盤狀態閘門08:48／13:48、日盤盤後18:50、夜盤盤前14:18、
     夜盤進場15:03、強制歸零04:56及夜盤檢討05:14是一次重試觸發，不是新的
     投資決策時點。
3. 依契約的主要 `scheduled_time` 建立 `report automation-run --phase start`；命令會
   同時核對 Tools Registry 的 Automation ID 與時間規則。日盤
   `cycle` 是當日；夜盤 `cycle` 是 14:15／15:00 所在的交易日，04:55 與
   05:10 使用同一 cycle 而不是次一曆日。
4. 若本輪可能建立新風險，先用 `report automation-gate --new-risk`：
   - 所有 `new_risk_prerequisites` 必須提供同 cycle 的 terminal Ledger，且
     outcome 必須為 `completed`。
   - 控制面若已驗證啟用，使用 `verified_active`；若開倉後才可依既有
     Workflow 啟動監控，可暫用 `activation_pending`。
   - `unknown`、缺少前置、超時或 Gate 非零時，記錄 cash／fail-closed，
     不得呼叫 Risk Authorization、Broker 開倉或以其他方式建立新風險。
   Gate Artifact必須以`risk evaluate --automation-gate`及
   `risk authorize-execution --automation-gate`交給Risk Tool；Agent口頭宣稱通過無效。
5. 若使用 `activation_pending` 建立本地 Paper 委託，必須在 terminal Ledger 前
   依既有 Workflow 使對應曝險監控為 `ACTIVE`，並以 Tool 或受控備援重新讀取
   驗證為 `verified_active`。無法驗證時 terminal 必須失敗關閉。
6. 封存原本 Workflow 所需的 Run、Handoff、Decision、對帳與 Audit 後，以該
   Run Artifact 與已驗證的 Start Ledger 執行 `report automation-run --phase terminal`；
   terminal 的預定時間唯一取自 Start Ledger，不得也不需要重複輸入`--scheduled-at`。
   終態只可使用
   契約的 `allowed_outcomes`；遲到、缺 Gate、控制面不明或 Run Artifact 雜湊
    不一致都必須保留紀錄並以非零結束。
7. 需要觀測本機設定時使用`report automation-config-inspect`；它只能證明TOML、
   Registry與雜湊一致，`runtime_verified`固定為false。正式Automation Tool
   Handler無法讀取時，控制面仍是`unknown_handler_unavailable`，不得以本機
   `status=ACTIVE`冒充Runtime已驗證。

## 重試安全

- Watchdog只重試「尚無Start Ledger」的整個Agent Workflow一次；已有Start時不得
  猜測原Run已死亡並並行重跑。
- `client_order_id`、Execution Request或Broker結果逾時時，禁止由Watchdog重送委託；
  必須先使用`execution-status`與`execution-reconcile`確認唯一事件鏈，只有既有
  Broker CLI的冪等回放規則可處理相同ID。
- 超過啟動或終態截止後只允許失敗關閉、取消、停損、降低部位或強制歸零。
- 同一Codex Scheduler的第二觸發不能證明整個Scheduler可用；仍以Start／Terminal
  Ledger與Readiness作為唯一營運證據。

## 零曝險與報價規則

- 零 submitted 委託、零開放 Paper 部位時，曝險監控可維持 `PAUSED`，但狀態
  閘門必須記錄 `skipped_no_exposure` 或 `control_plane_unknown`。
- `paper-monitor-stops` 先驗證是否有開放 Paper 部位；零部位時不需要即時報價。
  因此過期報價不得單獨被升級為零曝險的重大異常。
- 有 submitted 委託或開放部位時，監控未能確認為 ACTIVE、行情過期、Event Chain
  損壞或時間順序不明都必須停止新風險並依既有通知政策建立異常 Outbox。

## 日盤與夜盤交接

- 日盤盤後 terminal 後，執行 `report automation-readiness`，至少要求
  `day-pre-market`、`day-open-state-gate`、`day-close-state-gate`、
  `day-post-market`。
- 夜盤 05:10 收盤檢討 terminal 後，執行同一命令，至少要求
  `night-pre-session`、`night-entry-state-gate`、`night-force-flat`、
  `night-post-session`。
- `operational_not_ready` 代表本輪排程營運驗證失敗，不得被說成正常完成、不得
  補造前置訊號、不得以補單彌補錯過時段。後續新風險維持停止，並由 Review
  建立 Incident／Tool Gap 或修正計畫。
- 全域暫停後恢復 Automation 前，必須先執行涵蓋已錯過關鍵時段的
  `automation-readiness`。若缺 Ledger，恢復紀錄必須明確標為
  `operational_not_ready`／cash，而非假定本輪正常。

## Canary 與發佈閘門

任何Automation或其上下游Tool進入本Workflow前，必須先依
`workflows/governance/operational-release-preflight.md`取得
`offline_release_ready`；沒有版本化Scope、情境矩陣或Evidence SHA-256時，不得
啟用未來排程。`offline_release_ready`不代表本Workflow的真實Canary已完成。

### 離線發佈閘門

任何 Report、Portfolio、Risk、Broker、Workflow、Context、Policy 或既有
Automation Prompt 的相關修改，至少必須通過：

1. Portfolio → Risk 真實 Proposal契約及同週期Automation Gate硬閘門測試。
2. 日盤 Paper 成功 E2E：Proposal、Risk、Authorization、local Paper submit、
   settle、stop monitor、EOD flat、snapshot、Risk monitor。
3. fail-closed E2E：持倉期間資格缺失、Gate缺失／錯週期、前置缺失、控制面unknown、排程遲到、
   stale quote 且零部位，以及 stale quote 且有部位。
4. Automation Run Ledger／Readiness 測試、全量 Tool 測試、YAML／JSON 驗證、
   機密掃描、Decision Impact Scan 固定點重掃與 `report audit`。

### 真實交易日 Canary

必須累積至少 3 個完整市場週期，且每一輪的契約 required schedules 都得到
`operational_ready`，才可宣稱排程時效已驗證。以下任一情況使 Canary 歸零並需
重新累積：

- 任一關鍵排程逾期、缺少 terminal Ledger 或 Run Artifact SHA-256 不一致。
- 夜盤 `night-force-flat` 未在 05:00 前完成。
- 有曝險時監控控制面無法驗證、前置缺失卻嘗試建立新風險，或 EOD／05:00 後
  未歸零。
- Context、Protocol、Policy、模型路由或 Automation Prompt 綁定發生變更。

Canary 通過只證實營運流程，不證實策略 Edge、Paper 成交品質或 Live 資格。
