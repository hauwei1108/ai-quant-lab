---
name: manage-ai-quant-lab-schedules
description: 建立、修改、暫停、恢復、檢查與驗證 AI Quant Lab 的 Codex Automation 排程。使用於新增日盤、夜盤、跨午夜、研究、監控、Watchdog、重試、安全歸零、QA Runtime 或 Heartbeat 排程，以及調整時間、頻率、模型、推理強度、通知、Project、工作目錄、Prompt 綁定或狀態；重現本專案既有排程的 Contract → Definition／Registry → 正式 Automation 控制面 → 設定快照 → Preflight → 獨立 QA 完整流程。
---

# 管理 AI Quant Lab 排程

## 核心觀念

把排程視為一個可驗證的營運能力，不是單一 `RRULE` 或 `automation.toml`。

Codex Automation 是 Agent 可操作的正式能力。本專案已驗證的正式工具為
`codex_app.automation_update`；建立、更新、暫停、恢復與檢查排程，應由 Agent 自行使用目前可呼叫的
正式 Automation Tool 完成。不得把正式建立描述成預設需要使用者在 Desktop 或 Web 手動點選的
人類專屬動作，也不得因本輪 Handler 未掛載就要求使用者代做。

固定依序處理：

```text
基金經理人範圍決定
→ 版本化 Automation Contract
→ Prompt／Definition／Registry 綁定
→ 正式 Codex Automation 控制面
→ 設定快照與控制面確認
→ 離線測試／Preflight
→ 獨立 Operational QA
→ Canary／未來真實週期
```

`ACTIVE`、TOML 存在或雜湊一致只代表設定狀態，不代表 Scheduler 已執行，也不代表投資流程、Paper 或 Live 已通過。

若需要理解既有排程如何形成、常用時間結構與 Prompt 組成，讀取
[`references/established-patterns.md`](references/established-patterns.md)。其中時間只作歷史模式範例，執行前仍須讀取目前活動 Contract。

## 1. 先判斷操作類型與授權

將任務分類為：

- 建立或刪除 Automation。
- 修改時間、頻率、Session、模型、推理強度、通知政策、Project 或執行環境。
- 修改 Prompt 內已批准的 Context、Contract、Release、Policy、Workflow、Skill 或 SHA-256 綁定。
- 暫停、恢復或檢查現有 Automation。
- 建立 Cron、Heartbeat、研究／Shadow、曝險監控、狀態閘門、Watchdog、重試或安全排程。

建立、刪除，以及變更時間、頻率、Session、模型、推理強度、通知、Project 或權限範圍前，取得人類明確批准。若使用者已在當前要求中明確指定，即視為該範圍的批准。

降低風險的暫停可優先執行；恢復可能建立新風險的排程仍須通過活動 Release、控制面及 QA Gate。

## 2. 讀取活動事實來源

在 AI Quant Lab Repository 中完整讀取：

1. `AGENTS.md`。
2. `rules/automation-change-control.md`。
3. `rules/architecture-and-operational-release-gates.md`。
4. `workflows/governance/automation-validation.md`。
5. `workflows/governance/operational-release-preflight.md`。
6. 活動 Operating Scope、Task Context、Model Routing 與 AI Cost Policy。
7. 活動 Automation Contract、Definition bundle 與 `tools/REGISTRY.yaml`。
8. 目標 Workflow、Agent、Skill 與 Tool CLI 契約。
9. 最新且通過 SHA-256 驗證的 Checkpoint，只作導航。

先透過正式 Automation 控制面查看目標。只有控制面缺少必要唯讀能力時，才唯讀解析 `$CODEX_HOME/automations/<id>/automation.toml`；不得把本機檔案狀態冒充 Runtime。

## 3. 定義排程契約

新增或實質修改前，先在版本化 Contract 中確定：

- `schedule_id`、`automation_id`、名稱與責任 Agent。
- `timezone: Asia/Taipei`、Session、主要時間及跨午夜 `cycle_day_offset`。
- Start／Terminal deadline。
- 允許 Outcome、成功 Outcome 與對應 Transaction State。
- 前置 Schedule、Dependency 及 `new_risk_prerequisites`。
- 是否允許新風險，以及 Risk／Broker／Live 權限固定為何。
- Retry 時點、觸發條件、Attempt 上限及冪等鍵。
- Watchdog、Heartbeat、告警與控制面確認方式。
- 曝險監控何時 ACTIVE、何時零曝險短路為 PAUSED。
- Project、工作目錄、模型、推理強度、通知與成本路由。
- Prompt 必須讀取的 Context、Release、Contract、Workflow、Skill、Agent 與雜湊。

日盤、夜盤、跨午夜是平台範圍，不可從單一 Task Context 推定其他 Session 不需要。新增或移除 Session、改變交易時間或完成標準時，先執行 Architecture Scope Review。

## 4. 選擇排程模式

### Project Cron

用於需要在指定 Repository、模型與工作目錄執行的研究、Paper、監控、檢討或 QA Runtime。指定 Project、`executionEnvironment`、模型、推理強度、通知政策及 `RRULE`。

### Thread Heartbeat

只用於回到指定 Thread 的後續追蹤或收尾。不要把 Heartbeat 冒充 Project Cron、正式 Runtime Smoke 或交易排程；它不帶 Project 執行環境與模型欄位。

### 主要時點與一次重試

主要時點與「缺少 Start／Claim 過期」的一次重試可放在同一 Automation 的時間規則中，但 Prompt 與 Contract 必須區分 Attempt 1／2。重試不得重新做第二次投資決策、延長截止時間或重送未知券商委託。

### 獨立安全排程

強制歸零、獨立安全檢查及絕對零曝險驗證使用獨立 Schedule／Claim／Terminal。不得只相信前一個 Agent 的文字結論。

### 曝險監控

無 submitted 委託及無部位時保持 PAUSED 或短路為 `skipped_no_exposure`，避免空轉成本；有曝險時必須先經正式控制面設為 ACTIVE 並取得可驗證確認。

## 5. 撰寫 Automation Prompt

Prompt 只描述 Agent 工作與安全流程，不在 Tool 中放投資判斷。至少包含：

1. Repository 與繁體中文要求。
2. 必讀 AGENTS、Context、Contract、Release、Workflow、Agent、Skill 及 SHA-256 綁定。
3. `ops release verify`、Watchdog、唯一 Claim、Heartbeat 與 Terminal 順序。
4. 需要新風險時的 Dependency、Automation Gate、Risk 與 Broker 邊界。
5. 交易安全終態先封存，Memory、Audit、Cost、Research 與 Review 後置。
6. 超時、缺證據、控制面 unknown、資料不新鮮或 Tool 失效時的 fail-closed 行為。
7. 異常通知與 Outbox／已批准 Connector 的安全降級規則。
8. 禁止補造歷史、直接 SQL、正式帳務、未批准 Live、秘密與 `.env`。

不要硬編碼「最新」Decision 路徑。由 `ops release verify` 取得同一 Frozen Release 唯一且合格的 QA Decision；缺少、重複或漂移即停止。

## 6. 建立或更新正式控制面

### 正式建立流程

1. 確認當前要求或有效 Decision 已明確批准建立範圍；使用者已指定目的、狀態或設定時，不重複索取
   相同批准。
2. 先完成版本化 Contract、Prompt、Definition 與 Registry 綁定，不以聊天文字或 TOML 取代契約。
3. 在本輪實際可呼叫工具清單搜尋 `automation_update`。先搜尋工具名稱與描述，再判定 Handler 是否
   掛載；不要只檢查 Plugin 名稱、固定命名空間或 CLI。
4. 用 Codex App 的 Project 能力解析精確 Project ID、Repository 與工作目錄。
5. 由 Agent 呼叫正式 Automation Tool 建立排程，至少傳入已批准的名稱、Prompt、RRULE、Project、
   工作目錄、模型、推理強度、通知與狀態。任何可能影響投資或 QA Runtime 的新排程預設 `PAUSED`。
6. 控制面回傳後，由 Agent 再次查看精確 Automation，核對 ID、kind、狀態、時間規則、時區、模型、
   推理強度、通知、Project、工作目錄與 Prompt 綁定；不要求使用者代為目視確認。
7. 以台北時間向使用者說明結果，不要求使用者閱讀原始 `RRULE`。

### 正式更新流程

1. 先查看目標 Automation 並保存未授權欄位。
2. 由 Agent 呼叫正式 Automation Tool 更新批准欄位；降低風險的 `PAUSED` 可依治理規則優先處理。
3. 更新後重新查看並執行與建立相同的身分、設定與證據核對。

正式控制面可用時禁止直接修改 TOML。只有 Handler 不可用，且變更屬於既有 Automation 已批准的 Prompt 綁定或降低風險狀態時，才可依專案規則受控修改。建立／刪除 Automation 或改時間、頻率、模型、Project 等不得以 TOML 備援繞過正式工具與人類批准。

### Handler 未掛載時

1. 重新檢查本輪工具清單與可發現工具，確認不是只漏看 `automation_update`。
2. 將結果標記為 `handler_unavailable_failed_closed`；區分「Automation 是 Agent 可用能力」與
   「本輪 Handler 沒有掛載」。
3. 保留並驗證已完成的 Contract、Prompt、Definition、Registry、Preflight 與 QA Plan，繼續所有
   不需正式 Runtime 的安全工作。
4. 新 Automation 不直接建立 TOML 冒充正式控制面；Handler 恢復後仍由 Agent 續行正式建立。
5. 不要求使用者在 Desktop、Web、CLI 或檔案系統代為建立。只有缺少新的權限批准、登入／MFA 或
   其他真正人類專屬條件時，才精確說明唯一必要的人類步驟。

## 7. 同步 Repository 證據

控制面變更後：

1. 以正式 Tool 結果建立去敏設定觀測。
2. 執行 `report automation-config-inspect`，只宣稱 `configuration_verified`。
3. 只有當前 Run 內正式控制面成功改變狀態後，才執行對應 control-plane confirmation。
4. 更新 `tools/REGISTRY.yaml` 的時間片段、Prompt／Definition／設定雜湊與必要欄位。
5. 建立或更新版本化 Definition bundle；Runtime status 不納入不可變 Definition 身分。
6. 重新計算所有受影響 SHA-256。
7. 執行 Decision Impact Scan，完成同步後再掃一次。

Heartbeat 需要 type-aware、零交易權限的驗證 Artifact；不得沿用可被 Paper new-risk Gate 接受的控制面 Confirmation。

## 8. 發佈與 QA

首次單日，或經人類明確批准且固定單一策略與既有硬風險上限的日常 Experimental Paper，依 Repository 的 `rules/experimental-paper-entry.md` 使用輕量入口：五條安全線、核心安全測試、同 Runtime 無委託演練與啟用前 timers 安全暫停。日常模式的安全完成、cash 或未建立曝險的小型傳輸問題保留隔日排程；安全終態不明才跨日暫停。不得為它要求完整 Operational QA。Qualification、增加策略／商品／Session、讓 Agent 選策略、提高硬上限、Risk／Broker 行為變更與 Live 仍使用下列完整流程。

在啟用可能進入 Automation、Paper 或 Live 的新變更前：

1. 完成相關 Tool／Prompt／Contract 測試、秘密掃描與 Audit。
2. 建立完整日盤、夜盤、跨午夜、重試、重複觸發、故障告警與安全歸零情境矩陣。
3. 執行 `ops preflight run` 與 `report operational-preflight`。
4. 由未參與建置的 Operational QA Agent 事前凍結 Test Plan。
5. 使用正式 Automation 同身分執行 Runtime Smoke、故障注入與 E2E。
6. `failed` 或 `unknown` 一律維持 PAUSED／停止新風險。
7. QA `passed` 才能進 Canary；真實週期與後續 `operational_ready` 仍須另外累積。
8. Live 仍需獨立批准，不能由排程 QA 自動開啟。

## 9. 暫停、恢復與漏跑

- 暫停只影響未來觸發，不回寫過去 Run。
- 恢復前檢查暫停期間錯過的關鍵時點；缺 Ledger 時建立 `operational_not_ready`／cash，不補造訊號或交易。
- 超過盤前、進場、強制歸零或收盤截止後，只能 fail closed、取消、停損、降低部位或歸零。
- 設定 ACTIVE、Scheduler 執行、交易安全及投資有效性分別報告，不得混為一談。

## 10. 完成條件

只在以下全部成立時宣稱排程變更完成：

- 使用者授權範圍與活動 Operating Scope 一致。
- Contract、Definition、Registry 與控制面一致。
- 測試、Secret Scan、Audit、Preflight 與固定點重掃通過。
- 獨立 QA 結果符合該階段 Gate。
- Repository 的任務範圍變更已 commit／push，且本機與遠端 SHA 一致。

若任一步未知，回報已完成層級、阻塞原因、安全終態與唯一下一步；不得說「排程已正常運作」。

