# AI Quant Lab 既有排程建立模式

## 目的

說明既有排程是如何被建立與驗證。這些時間是歷史模式，不是永久政策；執行任何變更前，重新讀取活動 Automation Contract、Definition、Registry 與正式控制面。

## 排程真正的來源

既有排程通常經過下列步驟：

1. 基金經理人確認商品、日夜盤、跨午夜、資金、Agent 自主權、通知及完成標準。
2. 在 Repository 建立 Workflow、Agent、Skill、Context、Protocol 與 Automation Contract。
3. Contract 定義 Schedule ID、Automation ID、Session、主要時間、重試、截止時間、Dependency、Outcome 與安全 Transaction State。
4. Prompt 綁定活動 Release、Contract、Context、Workflow、Skill、Agent、CLI 與 SHA-256。
5. 使用正式 Codex Automation 控制面建立 Project Cron 或 Thread Heartbeat。
6. 控制面在 `$CODEX_HOME/automations/<id>/automation.toml` 落盤；該 TOML 是結果，不是唯一事實來源。
7. 將非機密的時間片段、Prompt／Definition／設定雜湊同步到 `tools/REGISTRY.yaml` 與版本化 Definition bundle。
8. 建立設定快照與控制面確認，分開標示 configuration、runtime、transaction safety 與 investment validation。
9. 經離線測試、Operational Preflight、獨立 QA、Canary 及真實週期累積後才逐級放行。

## 日盤模式

既有設計曾使用：

- 盤前團隊：08:15 主要執行，08:18 只在前次 Claim 過期時重試一次。
- 開盤狀態閘門：08:45，08:48 為一次重試。
- 收盤狀態閘門：13:45，13:48 為一次重試。
- 曝險監控：盤中每五分鐘，但只有 submitted 委託或部位時才需要 ACTIVE；零曝險應短路。
- 盤後團隊：18:45，18:50 為一次重試。

同一 Cron 含兩個分鐘不代表允許執行兩次投資決策。第二個時點只能由 Watchdog／Claim 判定是否具備唯一重試資格。

## 夜盤與跨午夜模式

既有設計曾使用：

- 夜盤盤前：14:15，14:18 為一次重試。
- 夜盤進場閘門：15:00，15:03 為一次重試。
- 夜盤曝險監控：15:00 至次日 04:45，每五分鐘且零曝險短路。
- 04:45：強制歸零前檢查，停止新風險。
- 04:50：主要歸零。
- 04:52：只在主要歸零缺 Start／Claim 過期時重試一次。
- 04:55：獨立安全歸零，不信任前一 Agent 的文字結論。
- 05:00：絕對零曝險驗證。
- 05:10：夜盤收盤檢討，05:14 為一次重試。

04:45 至 05:14 使用原夜盤交易日的 Cycle，不以跨午夜後的曆日另開新 Cycle。強制歸零、安全歸零與零曝險驗證使用不同 Schedule／Claim／Terminal。

## 研究與 QA 模式

- 研究／Shadow 排程使用獨立研究 Context，禁止 Portfolio、Risk、Broker、Paper 與 Live。
- QA Runtime 使用 Project Cron，以獨立 QA Actor、Frozen Plan 與零交易權限執行。
- QA 收尾 Heartbeat 回到指定 Thread 追蹤結果；Heartbeat 不等於 Project Runtime，也不能證明正式 Scheduler 或 Paper 新風險已通過。

## 每次觸發的執行鏈

```text
取得 Asia/Taipei 現在時間
→ ops release verify
→ automation watchdog
→ ops schedule claim
→ report automation-run start
→ dependency／control-plane／new-risk gate
→ Agent 只透過 CLI 工作
→ ops schedule heartbeat
→ 封存交易安全 Run
→ ops schedule terminal
→ report automation-run terminal
→ Memory／Audit／Cost／Research／Review 非同步治理
```

Watchdog 只決定 `run_primary`、`retry_authorized`、`skip_*` 或 `fail_closed_*`，不自行啟動投資 Agent、Risk 或 Broker。券商狀態不明時先 Status／Reconcile，禁止由排程盲目重送委託。

## Prompt 的固定結構

既有 Prompt 通常包含：

1. Repository、語言及目標 Workflow。
2. AGENTS、Agent、Skill、Rules、Context、Protocol、Contract、Release 與雜湊。
3. Release verify、Watchdog、Claim、Heartbeat、Terminal。
4. Market／Portfolio／Risk／Execution 的權限分離。
5. 零曝險短路、資料新鮮度、Session 對帳及跨午夜規則。
6. Risk 拒絕、Broker Reconcile、取消／停損／歸零優先。
7. Report Outbox 與已批准通知 Connector 的故障降級。
8. 禁止補造、直接 SQL、秘密、`.env`、正式帳務及未批准 Live。

## 建立與修改的差別

- 建立：正式 Automation Tool 建立新 ID；預設 PAUSED；同步 Contract、Registry、Definition、Preflight 與 QA。
- 修改 Prompt 綁定：正式 Tool 優先；Handler 不可用時，只有專案規則已批准的既有欄位可受控修改 TOML。
- 修改時間、頻率、模型、Project、通知或權限：先取得人類明確批准，建立新版本化 Release／Definition，再透過正式 Tool 修改。
- 暫停：可降低風險，但不代表歷史週期已完成。
- 恢復：只恢復未來觸發；先處理漏跑與 `operational_not_ready`，不得補造。

## 不可混淆的四層證據

| 層級 | 能證明 | 不能證明 |
|---|---|---|
| configuration_verified | TOML、Registry、Definition 與設定一致 | Scheduler 已執行 |
| runtime_verified | 正式 Start／Terminal／Readiness 存在 | 策略有 Edge |
| transaction_safe | 本輪委託、部位與對帳安全 | 可進 Live |
| investment_validated | 策略與 Paper 證據達門檻 | 自動取得 Live 授權 |

任何低層 Evidence 都不得冒充高層 Evidence。

