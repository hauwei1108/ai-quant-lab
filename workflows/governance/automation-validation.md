# Automation 營運驗證與 Canary Workflow

## 目的

驗證的對象不是 TOML 是否標示 `ACTIVE`，而是指定 Automation 是否在正確的
台北時間啟動、完成必要交接、留下雜湊可驗證的 Run，並在不確定時停止新風險。
本 Workflow 只建立驗證 Artifact，不呼叫券商、不變更排程，也不授予 Paper 或
Live 交易權限。

活動契約：`workspace/automation/contracts/tmf-experimental-paper-1.0.0.yaml`。

## 每個關鍵排程的固定程序

1. 先依 `workflows/governance/alert-triage.md` 取得含時區的台北時間。
2. 依契約的 `scheduled_time` 建立 `report automation-run --phase start`；命令會
   同時核對 Tools Registry 的 Automation ID 與時間規則。日盤
   `cycle` 是當日；夜盤 `cycle` 是 14:15／15:00 所在的交易日，04:55 與
   05:10 使用同一 cycle 而不是次一曆日。
3. 若本輪可能建立新風險，先用 `report automation-gate --new-risk`：
   - 所有 `new_risk_prerequisites` 必須提供同 cycle 的 terminal Ledger，且
     outcome 必須為 `completed`。
   - 控制面若已驗證啟用，使用 `verified_active`；若開倉後才可依既有
     Workflow 啟動監控，可暫用 `activation_pending`。
   - `unknown`、缺少前置、超時或 Gate 非零時，記錄 cash／fail-closed，
     不得呼叫 Risk Authorization、Broker 開倉或以其他方式建立新風險。
4. 若使用 `activation_pending` 建立本地 Paper 委託，必須在 terminal Ledger 前
   依既有 Workflow 使對應曝險監控為 `ACTIVE`，並以 Tool 或受控備援重新讀取
   驗證為 `verified_active`。無法驗證時 terminal 必須失敗關閉。
5. 封存原本 Workflow 所需的 Run、Handoff、Decision、對帳與 Audit 後，以該
   Run Artifact 執行 `report automation-run --phase terminal`。終態只可使用
   契約的 `allowed_outcomes`；遲到、缺 Gate、控制面不明或 Run Artifact 雜湊
   不一致都必須保留紀錄並以非零結束。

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

### 離線發佈閘門

任何 Report、Portfolio、Risk、Broker、Workflow、Context、Policy 或既有
Automation Prompt 的相關修改，至少必須通過：

1. Portfolio → Risk 真實 Proposal 契約測試。
2. 日盤 Paper 成功 E2E：Proposal、Risk、Authorization、local Paper submit、
   settle、stop monitor、EOD flat、snapshot、Risk monitor。
3. fail-closed E2E：持倉期間資格缺失、前置缺失、控制面 unknown、排程遲到、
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
