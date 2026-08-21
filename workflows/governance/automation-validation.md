# Automation 營運驗證與 Canary Workflow

## 目的

驗證的對象不是 TOML 是否標示 `ACTIVE`，而是指定 Automation 是否在正確的
台北時間啟動、完成必要交接、留下雜湊可驗證的 Run，並在不確定時停止新風險。
本 Workflow 只建立驗證 Artifact，不呼叫券商、不變更排程，也不授予 Paper 或
Live 交易權限。

活動契約不得由本 Workflow 靜態指定；必須由 `ops release verify` 驗證後，解析同一
Release Manifest 的 `automation_contract` 或 `contract` Binding。缺少、重複、跨 Release
或雜湊漂移時一律 fail closed。

每個固定排程在既有 Report Ledger 前，必須先驗證 Frozen Operational Release，
再透過`ops schedule claim`取得同一 Release／Cycle／Schedule／Attempt 的唯一執行權。
`ops`只提供營運協調，不取代 Risk Gate、Broker Reconcile 或交易安全終態。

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
     Outcome、`transaction_state`及`transaction_terminal_complete`必須符合前置排程的
     `readiness_success_outcomes`與`readiness_transaction_states`。
   - 新風險控制面只能使用`verified_active`，並必須綁定五分鐘內由
     `report automation-control-plane-confirm`建立的正式Paper狀態轉移Evidence；
     `activation_pending`、本機字串聲明或單獨TOML狀態均不得建立新風險。
   - `unknown`、缺少前置、超時或 Gate 非零時，記錄 cash／fail-closed，
     不得呼叫 Risk Authorization、Broker 開倉或以其他方式建立新風險。
   Gate Artifact必須以`risk evaluate --automation-gate`及
   `risk authorize-execution --automation-gate`交給Risk Tool；Agent口頭宣稱通過無效。
5. 非現金提案必須先用正式Codex Automation Tool把對應曝險監控設為`ACTIVE`，隨後執行
   `report automation-control-plane-confirm`。Confirmation只證明本次Paper狀態轉移及設定
   落盤，不證明Scheduler已執行，也不得用於Live。任何一步無法驗證時維持cash。
6. Market／Portfolio／Risk／Execution、委託／部位、取消／停損／強制歸零及Execution
   Reconcile完成後，先封存交易安全Run，再以該Run Artifact與已驗證Start Ledger執行
   `report automation-run --phase terminal`：
   - Schema 2必須提供符合契約的`--transaction-state`。
   - Memory、Research及Live Review使用
     `--governance-state async_pending|async_completed|async_failed`記錄，但不得阻止取消、
     停損、降低風險、強制歸零或回寫既有交易終態。
   - 當次交易或必要證據失敗可建立Incident並依既有Gate阻止下一輪新風險；AI Cost超標只通知，全Repository維護狀態不影響Cycle。
   terminal 的預定時間唯一取自 Start Ledger，不得也不需要重複輸入`--scheduled-at`。
   終態只可使用契約的`allowed_outcomes`與對應交易安全狀態；遲到、缺Gate、
   控制面不明、交易狀態不符或Run Artifact雜湊不一致都必須保留紀錄並以非零結束。
7. 需要觀測本機設定時使用`report automation-config-inspect`；它只能證明TOML、
   Registry與雜湊一致，`runtime_verified`固定為false。正式Automation Tool
   Handler無法讀取時，控制面仍是`unknown_handler_unavailable`。只有目前Codex Run內
   正式Automation Tool成功變更加`automation-control-plane-confirm`可證明Paper狀態轉移；
   本機`status=ACTIVE`本身不得冒充Runtime，Live仍不得接受此Evidence。
   - 零submitted、零部位且目標是降低風險的`PAUSED`時，若設定雜湊及狀態皆已驗證，
     不需要再次執行狀態轉移；記錄`configuration_verified_state_transition_not_required`，
     Handler不可用不單獨構成重大異常。這仍不是`runtime_verified`。
   - 任何`ACTIVE`、可能建立新風險或設定尚未達目標的狀態，仍必須正式Tool成功轉移及建立
     Confirmation；Handler不可用時維持cash並fail-closed。

## 重試安全

- 夜盤盤前的永豐完整日盤證據可在同一Transaction內由Market CLI最多重試三次；
  只處理可能恢復的資料缺漏，不建立第二個Start Ledger、不延長原排程截止，也不重跑投資決策。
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
  閘門必須記錄 `skipped_no_exposure`、`configuration_verified_state_transition_not_required`
  或在設定／身分無法驗證時記錄`control_plane_unknown`。
- `paper-monitor-stops` 先驗證是否有開放 Paper 部位；零部位時不需要即時報價。
  因此過期報價不得單獨被升級為零曝險的重大異常。
- 有 submitted 委託或開放部位時，監控未能確認為 ACTIVE、行情過期、Event Chain
  損壞或時間順序不明都必須停止新風險並依既有通知政策建立異常 Outbox。

## Exposure Scope交接

- 日盤Exposure的盤後terminal後，執行`report automation-readiness`，至少要求
  `day-pre-market`、`day-open-state-gate`、`day-close-state-gate`、
  `day-post-market`。
- 具有夜盤Exposure時，05:10收盤檢討terminal後執行同一命令，至少要求
  `night-pre-session`、`night-entry-state-gate`、`night-force-flat-precheck`、
  `night-force-flat-primary`、`night-force-flat-safety`、
  `night-zero-exposure-verification`及`night-post-session`。
- Readiness除唯一準時Start／Terminal與Run SHA-256外，必須驗證
  `readiness_success_outcomes`及交易安全狀態。`control_plane_unknown`、
  `completed_with_major_anomaly`、`failed_closed`及`blocked_missing_dependency`
  即使準時也固定`operational_not_ready`；Risk拒絕只有
  `risk_rejected_zero_order_reconciled`可成功。
- `operational_not_ready` 代表本輪排程營運驗證失敗，不得被說成正常完成、不得
  補造前置訊號、不得以補單彌補錯過時段。後續新風險維持停止，並由 Review
  建立 Incident／Tool Gap 或修正計畫。
- 全域暫停後恢復 Automation 前，必須先執行涵蓋已錯過關鍵時段的
  `automation-readiness`。若缺 Ledger，恢復紀錄必須明確標為
  `operational_not_ready`／cash，而非假定本輪正常。

## Canary 與發佈閘門

Qualification、擴大 Paper、Risk／Broker 行為變更或 Live 的 Automation／Tool 進入本 Workflow 前，必須先依
`workflows/governance/operational-release-preflight.md`取得
`offline_release_ready`；沒有版本化Scope、情境矩陣或Evidence SHA-256時，不得
啟用未來排程。`offline_release_ready`不代表本Workflow的真實Canary已完成。

首次單日，或經人類明確批准且固定單一策略與既有硬風險上限的日常 Experimental Paper，不進入本完整 Canary 閘門；它依
`rules/experimental-paper-entry.md`通過五條安全線、核心安全測試與同 Runtime 無委託演練後，只啟用一天並自動暫停。

### 離線發佈閘門

只有可能送單、取消、改變Risk／Broker行為、正式排程或交易Runtime的修改，才執行以下離線發佈檢查：

1. Portfolio → Risk 真實 Proposal契約及同週期Automation Gate硬閘門測試。
2. Release含日盤Exposure時，驗證日盤Paper成功E2E：Proposal、Risk、Authorization、local Paper submit、
   settle、stop monitor、EOD flat、snapshot、Risk monitor。
3. fail-closed E2E：持倉期間資格缺失、Gate缺失／錯週期、前置缺失、控制面unknown、排程遲到、
   stale quote 且零部位，以及 stale quote 且有部位。
4. Automation Run Ledger／Readiness 測試、全量 Tool 測試、YAML／JSON 驗證、
   機密掃描、直接相關Audit與Release Binding檢查。
5. 直接執行目前 Registry 宣告且可匯入的
   `tools.report.tests.test_report_cli.AutomationValidationReportTests`、
   `tools.report.tests.test_report_cli.OperationalPreflightReportTests`與
   `tools.common.tests.test_candidate_graph.CandidateGraphTests`，再執行 Registry 綁定的 Go Paper
   Runtime packages。這組測試必須驗證 Release 實際 Exposure、候選身分與權限、PAUSED 控制面、
   完整 native preflight trace 邊界、QA Plan 指定的Canary週期、缺少必要情境、準時但語意失敗、
   Risk拒絕的零委託對帳條件及控制面unknown阻擋新風險。被 Artifact 生命週期規則移除的舊模組
   不得繼續留在 Workflow 或 Registry，也不得以退役日夜盤 Contract 的測試替代活動日盤 Exposure。
   Frozen QA Plan 必須直接從 `tools/REGISTRY.yaml` 的 `exact_active_contract_e2e.go_packages`
   固定 Registry-required Go 清單，並在 freeze 前驗證集合完全相同；額外 Cloud Runtime package
   可以獨立列為補充測試，但不得取代、混入或漏掉 Registry-required 清單。
   目前清單固定為 `./internal/agentpaper`、`./internal/agentpaperexecution`、
   `./internal/opsruntime`、`./internal/paperrisk`。

### 真實交易日 Canary

Canary所需週期數與情境由事前QA Plan依Release風險、故障模式與證據目的決定；每一輪契約required schedules都必須得到`operational_ready`。以下任一情況使受影響Evidence失效並需重新累積：

- 任一關鍵排程逾期、缺少 terminal Ledger 或 Run Artifact SHA-256 不一致。
- Release含夜盤Exposure時，`night-force-flat-primary`、`night-force-flat-safety`或
  `night-zero-exposure-verification`任一缺失、失敗，或05:00仍非零曝險。
- 有曝險時監控控制面無法驗證、前置缺失卻嘗試建立新風險，或 EOD／05:00 後
  未歸零。
- Context、Protocol、Policy、模型路由或 Automation Prompt 綁定發生變更。

Canary 通過只證實營運流程，不證實策略 Edge、Paper 成交品質或 Live 資格。
