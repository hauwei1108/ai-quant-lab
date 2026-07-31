# TMF Paper RC8 Operational QA Terminal Handoff

- `release_id`: `tmf-paper-rc-20260731-8`
- `actor`: `operational-qa-independent-rc8`
- `automation_id`: `ai-quant-lab-rc8-qa-runtime`
- `thread_id`: `019fb69e-b5dd-7302-93a5-3c3618127fcf`
- `source_thread_id`: `019f8f1a-119d-7503-9019-754a0a7b3882`
- `started_at`: `2026-07-31T13:22:00.483+08:00`
- `terminal_at`: `2026-07-31T14:00:14.197945+08:00`
- `analysis_as_of`: `2026-07-31T14:00:14.197945+08:00`
- `timezone`: `Asia/Taipei`
- `terminal_result`: `unknown`
- `terminal_policy`: `failed_closed`

## 獨立判定

`report operational-qa` 已確定性建立 `unknown` Decision，命令狀態為 `rejected`，`can_enter_canary=false`、`can_be_operational_ready=false`、`new_risk_permitted=false`、`live_effect=none`。本次 rehearsal 測試時鐘不得計入任何真實 Canary 週期。

實際 `project_id`、host、cwd、sandbox 與 approval policy 已驗證；設定值為 `gpt-5.6-sol`／`xhigh`，但正式控制面未公開 actual model／reasoning，且 Automation Registry 無可驗證 entry，因此 formal runtime identity 是 blocking `unknown`，不得以設定值替代。

## 已驗證範圍

- 使用全新隔離 SQLite、Outbox、Artifact root；未直接 SQL、未碰正式 Runtime DB。
- 原生事件鏈 80 筆均為有效 UTF-8 JSON；`risk_access`、`broker_access`、`secret_access`、`new_risk`、`investment_agent_started` 的 `true` 計數皆為 0。
- 日盤、夜盤、跨午夜、Terminal／Retry、agent crash、missing terminal、control-plane unknown、async governance 與 no-cycle Watchdog 已產生原生事件。
- Gmail bounded retest 已用 Connector 取得可驗證收信時間；第一次時間矛盾嘗試保留為 invalid／non-qualifying。
- 未呼叫 Market、Strategy、Portfolio、Risk、Broker、Simulation、CA 或 Live；未送 Paper／Live 委託。

## Blocking defects

1. actual model／reasoning 無正式 Evidence。
2. Automation Registry 與 formal runtime handler identity 無正式 Evidence。
3. same-content duplicate claim 未達 idempotent success。
4. SQLite readonly 與 report／audit unavailable 無正式故障注入 handler。
5. Frozen Plan 所需的 isolated 96-test 與 draft-retire receipts 未取得 qualifying Evidence。
6. post-execution Audit 失敗。
7. QA harness 透過 `Tee-Object` 產生 105 個 UTF-16 JSON；可能含 capability claim token，全部不得作為可提交 Evidence。保留本地失敗痕跡，不刪除、不改寫、不揭露 token。

## Terminal 控制要求

本 Automation 自身應維持暫停。正式控制面目前顯示 `PAUSED`；不得重啟，不得啟用 RC8 Canary、Watchdog 或任何新風險排程，不得建立最終 `operational_ready`。

主 Thread 下一步僅可接收本次 `unknown/failed_closed` 結果並安排修復後的新 Frozen QA run；不得把本次部分通過項目拼裝成放行。

## 證據

- Frozen Plan：`workspace/qa/test-plans/operational-qa-plan-5d98295cc370e3b94dc5.json`，SHA-256 `668ec6b5f41e6162d2310ba715e69b39329a90b06b965a7c92b085f0e739e464`
- Result source：`workspace/qa/results/tmf-paper-rc-20260731-8-canary-entry-unknown.yaml`，SHA-256 `6667bd853a6d5c27ac2ed177bbe2cd0ab9be64976991ff10681dacfd101fce67`
- Decision：`workspace/qa/decisions/operational-qa-decision-d14e6347a8dc075b1896.json`，SHA-256 `bd2cb9ccecaaf9b5fca9e2dc0e09b594bd134f2721bbcb551f96046be684b3bc`
- Incident：`workspace/incidents/tmf-paper-rc8-independent-qa-runtime-unknown-20260731.yaml`，SHA-256 `aa64dd2389dc2da4c336c1c7ac9e8fe93ef6db45f19edeee1711768c24ca5d2e`
- Authority／Evidence index：`workspace/qa/evidence/tmf-paper-rc-20260731-8/blocking-defects/authority-and-evidence-index-019fb69e.json`，SHA-256 `4ec25db5839ac8010848759b484c1ca1b370d2154b959e2e7babbb507e72eef1`
- Blocking defects：`workspace/qa/evidence/tmf-paper-rc-20260731-8/blocking-defects/rc8-runtime-blocking-defects-019fb69e.json`，SHA-256 `3aa6a0b1816871467c95f39aadfc13ff28b835fb8d0c5cffc8dab74ba217bf55`
- Audit：`reports/audit/2026-07-31/audit-e3ba12d1d25d.json`，SHA-256 `d15f0402a14f18460bf23f3f279b8f57292c9d553205ce0ead0f85ee9755ca2a`

## 決策影響固定點

初掃與收尾重掃均涵蓋 rules、Context／Policy binding、Operational QA agent、QA skill、governance workflow、ops／report 契約、Automation、日盤／夜盤／跨午夜、通知、Audit、Canary 與版本控制。此 Decision 不增加資金、Risk、Broker、Paper 或 Live 權限；需要同步的 Result、Incident、Evidence index 與 Handoff 已建立，`unhandled_impacts=0`。

已知 blocking defects 仍保留於 Decision，這些是放行阻塞而非未路由的影響。Repository 同時存在大量並行、未分類變更，且 Audit 已失敗，依版本控制規則狀態為 `pending_commit`；本 Automation 不混入、不丟棄、不提交那些變更。
