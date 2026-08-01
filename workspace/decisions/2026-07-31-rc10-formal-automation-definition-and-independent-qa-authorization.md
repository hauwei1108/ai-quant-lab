# RC10 正式 Automation Definition 與獨立 Operational QA 授權

- `decision_id`: `rc10-formal-automation-definition-and-independent-qa-authorization-20260731`
- `decided_at`: `2026-07-31T17:55:51.1152130+08:00`
- `decided_by`: `AI Hedge Fund Manager`
- `status`: `approved_pending_propagation`
- `impact_scan_status`: `blocked`
- `analysis_as_of`: `2026-07-31T17:55:51.1152130+08:00`

## 已授權範圍

基金經理人授權建立新的、未啟用的 RC10 Formal Automation Definition，並指派未參與 RC10
建置的 Operational QA Agent 執行零交易驗證。

## 不得逾越的邊界

- 不得修改 Frozen RC8 或 RC9，也不得原地修改既有 RC9 Automation Definition。
- 不得啟用排程、Canary、Watchdog、Paper 新風險、Paper 交易或 Live。
- 不得呼叫 Risk Tool 或 Broker Tool。
- 新 Definition 必須以 RC10 Release Fragment、Definition SHA-256、Automation ID、Project、cwd
  與 Handler 的去識別正式身分收據綁定；不得輸出 Prompt、target、秘密或 Capability Material。
- Heartbeat 僅能建立零交易驗證所需的 Registry Binding 與正式 Receipt；不建立任何狀態轉移。
- 獨立 QA 只能建立事前計畫、讀取安全 Evidence、執行受限零交易驗證及做出 Decision；不得驗收
  自己建置的變更。

## 必要驗收順序

1. 建立未啟用、版本化 RC10 Definition 並驗證其正式控制面身分。
2. 重新派生完整日盤、夜盤與跨午夜 Scenario Matrix。
3. 由獨立 QA 建立並凍結事前 QA Plan。
4. 執行零交易正式 Runtime Smoke、故障注入、告警與三個 required Session E2E。
5. 執行 Offline Preflight、release-scoped Audit 與 Decision Impact 重掃。
6. 未取得獨立 QA Decision、分類完成與所有 Release Gate 前，一律維持 failed_closed。

## 目前阻擋

- RC10 Formal Automation Definition 已於 `2026-07-31T19:35:12.9169975+08:00` 建立為
  `ai-quant-lab-rc10-qa-runtime`，狀態固定為 `PAUSED`；Scenario 尚未重新派生。
- `2026-07-31T19:23:03.8652817+08:00` 於已登入官方排程控制面的「對話」介面驗證「已暫停」
  清單為空；本機 `ops`／`report` CLI 亦無建立或更新正式 Definition 的命令。尚未驗證官方
  「工作」介面是否提供可稽核的正式建立能力；在此之前，一般對話排程不得用作 RC10 Definition。
- Heartbeat Registry Binding 尚未驗證。
- Runtime Artifact 分類與安全 commit 邊界仍由 GitHub Issue #7 阻擋。

## 2026-07-31T19:23:03.8652817+08:00 重掃觀察

- `analysis_as_of`: `2026-07-31T19:23:03.8652817+08:00`（Asia/Taipei）
- 已驗證歷史／目前狀態：官方控制面的「對話」介面在「已暫停」篩選下沒有任務。既有本機設定
  與正式排程身分尚無可驗證連結；「工作」介面尚未檢視，故完整控制面與 Runtime 狀態皆為
  `unknown`。
- 未來排程：未建立 RC10 任務，無可驗證的未來執行時間。
- 實際影響：維持 Canary、Watchdog、Paper 新風險與 Live 全部關閉；不得進行 Runtime Smoke 或
  宣稱已建立正式 RC10 Definition。

## 2026-07-31T19:37:05.264169+08:00 Definition 建立結果

- 正式 Automation ID：`ai-quant-lab-rc10-qa-runtime`
- Release binding：`tmf-paper-rc-20260731-10`
- 狀態：`PAUSED`
- 設定 SHA-256：`26e70c184485373022149ec201fe0be82cf701b12d37b5dcc7e5fc51dbd42737`
- Definition SHA-256：`d6b15a75d310794cab15dc3c3f5e0810cc09f87aaea90dea8e818535e0ce49f8`
- 安全版本化索引：
  `workspace/automation/definitions/rc10-operational-qa-runtime-definition-1.0.0.yaml`
  （SHA-256：`66fa1ab0e43e22333ab9ca52a7aa7d3bb20e1ed11e6f74039c559f66cd5b43b5`）
- `report automation-config-inspect`：`configuration_verified: true`、
  `runtime_verified: false`、`state_transition_required: false`、`new_risk_permitted: false`。
- 安全 Observation：
  `workspace/automation/control-plane/2026-07-31/automation-control-plane-74f44d47f7aef14adfbe.json`
  （SHA-256：`02fa7e312bab9de724b9c7a70c2181b5f37099abd76b07f82314f7d89d6eda91`）
- 時間序列：Definition 建立與設定驗證屬 `historical`；Scheduler Runtime 未啟動，實際執行狀態為
  `not_started`，沒有可宣稱的未來執行或 Operational QA 結果。
- 後續仍需 RC10 專屬 Contract、Release Manifest Binding、Frozen QA Plan、Formal Runtime Identity
  Receipt、Heartbeat、Preflight、release-scoped Audit 與三個 required Session E2E。

## 2026-07-31T19:44:17.6261291+08:00 獨立 QA 建立後重掃

- 獨立 Operational QA 交接：
  `workspace/handoffs/2026-07-31-independent-operational-qa-rc10-preplan-blockers.md`
  （SHA-256：`c94701a1b887fa72de6ac839200d295f96b8c7eea73324f213b08f466e081fad`）。
- QA 已確認 Definition 存在、`PAUSED` 且 `configuration_verified: true`；`runtime_verified: false`，未啟動任何
  Automation、Risk、Broker、Canary、Watchdog、Paper 新風險或 Live。
- `ops release diff`（run `d4111df26f5c499db36057bfcace8b42`）確認 RC10 仍為 `draft`，唯一漂移為
  `tool_registry`：Manifest 預期 SHA-256
  `616fd53f38442f8b312fdcf150d8213d8f593955ee313c363ae640b6fada0161`，目前實際 SHA-256
  `26cf8681dde03cd22b9aaf27460d1d0662f5c87a06f00d244de42210f2c33ef6`。
- `ops release verify`（run `c9ebc00ad9844976b94553900962f5a9`）以
  `release_verification_failed` 終止，因此不得凍結 QA Plan 或執行 Runtime Smoke。
- 現行 RC10 Manifest 尚無新 Definition Binding；其 Automation Contract
  `workspace/automation/contracts/tmf-experimental-paper-2.1.0.yaml` 仍綁定 RC8。Release Manager 必須產生
  綁定新版 Contract、Definition、Registry 與 Preflight 的新 Release Manifest，不能原地修改 Frozen RC8／RC9。
- Definition 內的命令 `ops qa runtime-smoke` 必須在正式收據中明確正規化為 canonical Handler ID
  `ops.qa.runtime-smoke`；尚未取得對應收據前，GitHub Issue #2 維持 open／failed_closed。
- 新增的 append-only 影響重掃為
  `workspace/decision-impact-scans/rc10-formal-automation-definition-and-independent-qa-authorization-20260731-independent-qa-post-definition.yaml`；
  `unresolved_items: 6`，決策尚未完整生效。
- 於 `2026-07-31T19:48:33.342928+08:00` 補查 Frozen RC9：`ops release diff`（run
  `018cf22a25694fe3a1c43487a12e930c`）列出 6 個既有 Ops／Report 實作、CLI 與測試 Binding 漂移，
  `ops release verify`（run `a61734d83644401ea93c97c937c2ab3d`）為 `release_verification_failed`。
  回傳漂移清單不含 `tool_registry`，不得把這 6 項漂移歸因於本次 Definition；RC9 先前零漂移結果只作歷史證據，
  目前仍無 QA Decision，且所有 Operational Gate 維持關閉。

## 2026-07-31T19:52:41.2191993+08:00 排程 Skill 更正

- 已完整採用 `C:\Users\hauwei\.codex\skills\manage-ai-quant-lab-schedules\SKILL.md`
  （SHA-256：`cbe6872d0621ddd57f104a7c9b798ed167c5c09e170fd0fabee4c8cda7fa612a`）。
- 該 Skill 明定：建立新 Automation 必須先有版本化 Contract，再由正式 Codex Automation 控制面建立；
  `$CODEX_HOME/automations/<id>/automation.toml` 是控制面落盤結果，不能以直接建立檔案冒充正式控制面。
- 因此先前的「正式 Automation 已建立」說法更正為：`ai-quant-lab-rc10-qa-runtime` 目前只有
  `PAUSED` 本機候選設定與 `configuration_verified` Evidence；正式控制面建立、Scheduler Runtime
  與 QA 均未驗證。
- Codex App 已解析正式 Project `544ac81c-9bd2-4740-8adc-e04695f16be5`，但本執行環境只提供
  Project／Thread Handler，沒有 Automation create／update／get／list Handler；結果為
  `handler_unavailable_failed_closed`，不得再用 TOML 建立作為備援。
- 安全 Definition 記錄更新為
  `workspace/automation/definitions/rc10-operational-qa-runtime-definition-1.0.0.yaml`
  （SHA-256：`4b3898e3846a5d92ffae44c430ccbc74633e526e53f2401929507c9b20f9db60`）；Registry SHA-256
  為 `6863b47efdac6d5f514103e79b4dc6ecbe67b1ad6c485721e3b207b55b8e3da0`。
- RC10 仍為 Draft；`ops release diff`（run `5aecab5782d24a8db5a1230b494a108b`）確認唯一漂移仍是
  `tool_registry`。沒有未來 Run，Risk、Broker、Canary、Watchdog、Paper 新風險與 Live 全部未啟用。
- 本次 append-only 重掃為
  `workspace/decision-impact-scans/rc10-formal-automation-definition-and-independent-qa-authorization-20260731-schedule-skill-reclassification.yaml`；
  `unresolved_items: 6`，決策維持 `approved_pending_propagation / blocked`。
- 更正後嘗試重新執行 `report automation-config-inspect` 時，子命令 help（run
  `b462622e612f4d69ba36add62f60dd18`）與一次正式重驗（run `28673581c5624fa284ed248486ccbe6e`）皆回傳
  `invalid_input`，未產生狀態變更。依活動 AI Cost Policy 的未計畫重試上限停止再猜參數；舊的
  `configuration_verified` 只保留為更正前歷史證據，目前設定重驗狀態為 `unknown / failed_closed`。

## 2026-07-31T21:23:54.9392856+08:00 退役 Draft 後的 RC11 接續

- `tmf-paper-rc-20260731-10` 已退役，故依 Release Workflow 使用全新 ID
  `tmf-paper-rc-20260731-11`；使用者對「RC10」的授權是候選修復工作名稱，不授權重用已退役 ID。
- 新 Automation Contract 為 `workspace/automation/contracts/tmf-experimental-paper-2.3.0.yaml`
  （SHA-256 `2cf02618810d7acc57e77d738b6921decfc03ff15fcce17e72ffb98ec1e57148`）。
- 新版本化 Definition 候選為
  `workspace/automation/definitions/rc11-operational-qa-runtime-definition-1.0.0.yaml`
  （SHA-256 `1da4bc9712d7023541e1b4240c86a88d232e114e4e55badf45fa7c9f1fc7e11c`），
  desired status 為 `PAUSED`，且 Risk、Broker、新風險、Canary、Watchdog 與 Live 權限全部為 false／none。
- Codex App Project 已重新解析為 `544ac81c-9bd2-4740-8adc-e04695f16be5`，路徑為本 Repository；
  目前工具仍沒有 Automation create／update Handler。依排程技能沒有直接建立 TOML，也沒有啟動排程。
- `analysis_as_of`：`2026-07-31T21:21:52.0764305+08:00`（Asia/Taipei）。目前正式控制面建立、
  configured status、Runtime 與未來排程都只能判定 `unknown / failed_closed`；不存在可宣稱為
  `in_progress` 的 Run，交易與風控能力沒有增加。
- 對應影響掃描：
  `workspace/decision-impact-scans/rc11-release-candidate-and-paused-automation-definition-20260731-initial.yaml`。
