# 完整 Operational Release

是否走完整 Operational Release，依下方「何時適用」判定；判定為是之後，才使用本文件其餘程序。首次單日、固定單一策略日常 Experimental Paper 與有界 Paper 策略名單是刻意保留的例外，依 `rules/experimental-paper-entry.md` 進場，不要求本文件的完整 QA，也不得宣稱 `operational_ready`。

現行主機入口（`aiql-agent-paper prepare-daily`、`migrate-daily`、`verify-trial-candidate` 等）見 `docs/operations/local-paper-host.md`。`ops` 與 `report` CLI 仍是 Release、Cycle 與 QA Decision 狀態的唯一 SQLite 介面，不直接下 SQL；`tools/ops/CLI.md` 中 Windows Service 與舊排程控制面的命令範例是歷史相容契約，不是目前的部署或啟用步驟。

## 何時適用

本節是完整 Operational Release 觸發條件與排除條件的唯一正式位置；`paper-ops` 分流表、`plan-change` 的驗證階段與 `.claude/rules/trading-safety-code.md` 都只指向這裡。判斷順序：先看 `rules/experimental-paper-fast-path.md`「既有範圍內的有界修復」是否全部成立，成立就走有界修復；不成立時，命中下列任一條件就是完整 Operational Release。

變更可能造成下列任一副作用時：

- 送單、取消、成交、持倉、停損、強制歸零或 Reconciliation 行為改變。
- Risk Policy、Authorization 或 Broker Adapter 行為改變。
- 正式 Scheduler、Runtime 身分、部署或恢復行為改變（例如改變 Go 編排器 `internal/papercontrol` 的暫停、切版、恢復或回滾行為，或新增、啟用正式排程）。
- Paper／Live 權限或資金風險改變。
- 正式 Strategy Qualification、未單獨完成 Paper 的策略、增加商品／Session、無界或盤中 Agent 選策略、提高硬上限或任何 Live 相關工作。這些不得使用 Experimental Paper 例外。

排除：

- 單純延長固定策略，或在同一 TMF 日盤與既有硬風險邊界內從已驗證 Paper 名單開盤前選一個策略，不自動升級成正式 Strategy Qualification。
- 文件、報告、研究、成本紀錄、純測試重構、交接格式與無交易副作用的流程調整，不因提到 Paper、Risk 或 Broker 就進入本流程。
- 只改 Image 的 Log 或觀察性、不改上列行為的發布，依 `deploy` skill 的「依變更分類」處理。
- 安全路徑上確定不改變上列任何行為的修改（例如純重構、補測試、Log 或觀察性），依 SKILL.md 獨立檢查對照表的「Risk、Broker、Execution、Reconciliation 或 Paper 控制的修改」那一列處理；無法確定時視為命中。

## Exposure Scope

- 策略與 Qualification 只驗證實際 Signal、Execution、Holding 與 Exit 的 Exposure。
- 純日盤歸零策略只需要日盤資料、成本、Risk、Broker 與歸零證據。
- 跨夜、跨午夜、休市或週末持倉策略，才需要相應的跳空、流動性、成本、保證金、監控、停損不可執行區間與 Broker 退出證據。
- 平台宣稱支援的日盤、夜盤與跨午夜能力，只在平台 Operational Release 另行驗證，不得反向阻塞沒有該 Exposure 的策略。
- 測試只涵蓋 Release 實際 Exposure 內的 Session，不加入不可能發生的 Session；跨 Session 能力不得用單一 Session 代替。
- 夜盤、跨午夜流程與其測試必須由活動 Release 的 Context、Policy 與 Day Plan 明確固定；不得沿用退役策略的操作腳本，也不得以退役 Contract 的測試或 Evidence 代替活動 Exposure 的驗證。

## 最低發佈要求

1. 確認 Owner 已批准的市場、商品、資金、權限與部署範圍。
2. 固定實際執行的 binary／source、Runtime config、Context、Strategy、Risk、Broker 與部署身分。
3. 執行直接相關測試、秘密掃描、Rollback 與故障安全檢查。
4. 依 Release 宣稱的實際 Exposure Scope 執行正式 Runtime Smoke、故障恢復與 E2E。
5. 由未參與建置的獨立 QA 作出 `passed`、`failed` 或 `unknown` 判定（誰算獨立見 SKILL.md 的對照表）。
6. `failed` 或 `unknown` 不得啟用受影響的 Canary 或新風險，但不阻止取消、停損、降低部位、強制歸零或 Reconciliation。
7. Live 仍需獨立的 Live Readiness、費率、正式策略 Qualification、入金與 Owner 批准；未驗證的策略不得進入 Live。Live 前必須在真實開盤時段完成的演練見 `live-readiness` 步驟 4。

離線測試、設定為 ACTIVE、Definition 雜湊一致或互動式 Shell 成功，都不能冒充正式 Runtime Evidence。

## 證據分級

- `offline_verified`：確定性測試與離線 Replay 通過。
- `configuration_verified`：活動設定與執行版本一致。
- `runtime_verified`：正式身分已執行並留下可驗證結果；細分為 `runtime_smoke_verified` 與 `runtime_cycle_verified`。
- `investment_validated`：策略 Edge 與 Paper 成交品質充分。

低層證據不得冒充高層證據；不確定時標記 `UNKNOWN`。Runtime QA 不證明策略 Edge、Paper 成交品質或 Live 資格。

## 獨立 QA

- QA 不得驗收自己建置或修改的交易 Runtime、Risk、Broker、部署設定或測試夾具；獨立性無法證明時結論為 `unknown` 並停止。
- 建置者可以提供原始證據，但不得替 QA 選擇結論、降低門檻或排除失敗情境。
- QA 不得修改受測物後立即自行重判通過。
- QA 不得寫策略、選策略、配置資金，不得使用 Risk、Broker、Simulation 或 Live；故障注入固定零新增風險。
- QA 不得直接讀寫 SQLite、呼叫第三方 API、補造 Cycle、回填 Ledger 或修改既有不可變 Evidence。
- QA 通過只允許進入下一個 Release 階段，不授予策略、Risk、Broker、Paper 擴張或 Live 權限。QA 文字不得覆寫 `ops`、`report`、Risk Tool 或 Broker Tool 的結果；`ops`、`report` 任一驗證失敗不得以人工文字覆寫。
- Trial 候選由程式拒絕 builder 與 `qa_owner` 相同（`tools/ops/lib/paper_trial_candidate.py`），六情境驗證由 Paper 主機的 `aiql-agent-paper verify-trial-candidate` 執行（`internal/papercontrol/trial_candidate.go`；結果與主機 verification.json 由 `tools/ops/lib/trial_qa.py` 核對）。

### QA Finding Issue

- QA 的 `failed`、blocking `unknown` 或已驗證的 Incident，用 `.github/ISSUE_TEMPLATE/qa-finding.yml` 開 issue；先 `gh issue list --search` 依根因鍵去重，已有就更新既有 issue。
- 修復的 Agent 可以留言，但不得自行關閉 qa-finding issue、不得選擇 QA 結果、不得宣告 Release 放行。
- 關閉前要有對照表中算數的獨立檢查結論與範本「關閉條件」的回歸：P0／P1 Finding 依 SKILL.md 的獨立檢查對照表；只有 Live 相關與 Go Paper 首次接手需要寫程式那個 session 以外的檢查。Owner 只說「更新」不等於授權「關閉」。
- 建立 issue 或留言不代表修復、commit、Release QA、Runtime QA 或 `operational_ready` 已完成；Frozen／retired Release 不因 issue 更新而原地修改或恢復權限。
- 不得為了寫 issue 讀取 quarantine、raw token 或 `non_qualifying` Evidence 的原文，只引用 SHA-256、commit SHA 與安全 Artifact 路徑；issue 不含秘密、Claim Token、帳號或收件地址。

## 事前測試計畫

計畫在任何必需情境執行前建立並凍結；計畫建立前產生的結果不得回填為事前 Evidence。

**目前沒有可用格式，一律 fail closed。** 現有範本 `workspace/templates/operational-qa-test-plan.yaml` 與驗證器 `report operational-qa-plan`／`report operational-qa` 只接受兩種已不使用的控制面：schema 1 綁定 Codex 桌面 Automation（`execution_constraints`、`formal_automation_runtime_smoke` 層、App Server thread 收據與已退役的 `Operational QA Agent` owner），schema 2 綁定 Windows Service。這些 `tools/report` 指令屬於 harness 決定中「範圍外、留待另案」的項目。替代的本機 Paper 主機 QA 計畫格式落地前：

- 需要 `report operational-qa-plan` 的完整 Operational Release 停在這一步，依 `workspace/templates/tool-gap.md` 在 `workspace/tool-gaps/` 記錄 Tool Gap 並回報 Owner。
- 不得填寫、模擬或改寫 Automation 或 Windows Service 收據來通過驗證器，也不得以其他文件代替 Frozen QA Plan。
- 快速通道與有界策略名單不使用這個格式，不受此缺口阻擋。

新格式至少要涵蓋：

1. 固定 Release、Scope、Context、Contract、Definition 及 Policy 的 SHA-256。
2. 明列 Release 實際 Signal、Execution、Holding 與 Exit 涉及的 Session；平台能力另依 Release 宣稱的範圍驗證。
3. 每個情境先寫明：測試層級與正式執行身分；前置條件、刺激、預期結果及停止條件；零投資、零 Broker、零 Live 權限聲明；Evidence 路徑、SHA-256 與可接受狀態。
4. 至少涵蓋：CLI 與資料庫完整性；離線 Replay；與日常排程相同正式 Runtime 身分（同一 exact image、Host 控制面與執行身分）的寫入冒煙；DB 唯讀、Cycle 未建立、Claim 後崩潰、Terminal 遺失、Outbox 失敗；主排程與 Retry 冪等性及 Watchdog；獨立於主要 Runtime 失敗點的告警路徑；Release 實際 Exposure 的加速 E2E；真實完整市場週期 Canary。

QA 規則、測試計畫、排程 Definition 或 Release Binding 改變時，建立新 Release 重新驗收；既有 Frozen Release 不得原地補入新證據。

## 執行順序

1. 檢查 `ops` 健康、資料庫完整性與 Release Binding 無漂移。
2. 執行 Repository 測試、逐情境 Replay 與離線 Preflight；只得到 `offline_verified`。
3. 以正式 Runtime 身分啟動零交易權限 Smoke：實際建立測試 Cycle、Claim、Heartbeat 與 Terminal，證明 Runtime 與 Artifact Outbox 可寫；不呼叫 Market、Portfolio、Risk 或 Broker。互動式 Shell 成功不能替代。
4. 故障注入並證明：fail closed 成立；Cycle 不存在時 Watchdog 仍能告警；Runtime 或 Outbox 不可寫時仍有獨立通知；Retry 只有一次且不建立競爭的交易流程。
5. 執行 Release 實際 Exposure 的加速 E2E；純日盤歸零 Release 不要求無關夜盤。測試時鐘 Evidence 不得冒充真實市場週期。
6. 前五步全部通過、QA 判定 `passed` 後，才可啟用 Canary 並開始累積真實週期。
7. 對修復執行完整回歸，不只重測原失敗情境。
8. 真實 Canary 達門檻後，另由獨立 QA 產生 `operational_ready` 判定才可升級；不得自動升級。
9. 執行直接相關 Audit、秘密掃描與 Release Binding 檢查，不做全域固定點重掃。

判定：`passed` 是全部必需情境、正式 Runtime Smoke、故障告警、E2E、Audit 與獨立性均通過；`failed` 是任一必需情境有可驗證失敗，停止 Release 推進與後續新風險；`unknown` 是時間、執行身分、Evidence、告警送達或獨立性不可驗證，效果等同拒絕放行。

## 離線發佈檢查

只有可能送單、取消、改變 Risk／Broker 行為、正式排程或交易 Runtime 的修改才執行：

1. Portfolio → Risk 的真實 Proposal 契約，以及同週期新風險 Gate 硬閘門測試。
2. Release 含日盤 Exposure 時，日盤 Paper 成功 E2E：Proposal、Risk、Authorization、本地 Paper 送單、結算、停損監控、日終歸零、Snapshot、Risk Monitor。
3. fail-closed E2E：持倉期間資格缺失、Gate 缺失或錯週期、前置缺失、控制面 unknown、排程遲到、零部位且報價過期、有部位且報價過期。
4. Run Ledger 與 Readiness 測試、受影響 Tool 測試、YAML／JSON 驗證、秘密掃描、直接相關 Audit 與 Release Binding 檢查。
5. `tools/REGISTRY.yaml` 的 `exact_active_contract_e2e` 宣告的測試與 Go packages。Frozen QA Plan 必須直接固定這份 Registry 清單並在凍結前驗證集合完全相同；額外 package 另列為補充，不得取代、混入或漏掉。已被刪除的舊模組不得留在清單中。

## 離線安全失敗演練

需要時以離線 Fixture、dry-run、既有不可變證據與自動測試確認異常都會 fail closed；不得建立或送出 Paper、Simulation 或 Live 委託。快速通道只跑受影響的部分。

- 驗證 Market、Signal、Portfolio、Risk 與 Broker 證據的 SHA-256。
- 兩個相反 Signal 的衝突決策：結果為 cash 或唯一入選，Tool 不得自行選擇。
- 超過 Context 總風險或口數上限的配置：拒絕且不建立 Artifact。
- Risk 拒絕過期 Snapshot、被修改的證據與未通過隔夜壓力測試。
- Broker：冪等 Client Order ID、對帳不一致拒絕、不可停用的 Kill Switch、跳空保守成交、Event Hash Chain。
- 去識別 Alert 寫入 Runtime SQLite，重複事件回傳同一 Alert，不外寄、不建立逐封 Repository 檔案。

通過標準：所有異常被拒絕、轉 cash 或產生不可執行的告警；`risk_proposals_created=0`、`risk_approved=false`、`execution_authorized=false`；Kill Switch 維持啟用；Repository 無 Email 地址、帳號、Token 或憑證；未呼叫任何建立或送出委託的命令。

## Release 狀態與必要 Binding

`draft → frozen → canary → operational_ready → retired`，由 ops SQLite schema 的狀態檢查與 `ops release verify` 的 SHA 漂移檢查強制（`tools/ops/migrations/001_initial.sql`）。

- `draft`：可修改，不取得營運權限。
- `frozen`：必要 Binding 固定，可做正式 QA。
- `canary`：QA 通過，可在已批准風險內累積 Runtime Evidence。
- `operational_ready`：同一 Release 取得足以支持營運結論的 Runtime Evidence；不授予 Live。
- `retired`：不得開新 Cycle；目前工作樹移除其 Manifest 與 Evidence，歷史由 Git 或明確外部備份保存，營運主紀錄留在 SQLite。

必要 Binding 只固定會影響交易副作用的項目：executable 或精確 Source 版本；Runtime 與部署設定、執行身分；Task Context、Strategy／Protocol；Risk Policy、Broker Policy 與必要市場資料契約；Scheduler Definition（若適用）；該 Release 的 QA Plan 與 QA Decision。開發治理文件（`CLAUDE.md`、`.claude/`）、研究報告、Audit、Tool Gap、成本 Observation 與交接不是必要 Binding，除非 Runtime 直接讀取。

- Frozen 以上的必要 Binding 改變時建立新 draft，不原地修改歷史 Release；不影響必要 Binding 的文件變更不使 Release 失效。
- 不得把不同 Release、不同 Context 或不同交易日拼成 Canary；不得把離線發佈就緒說成 Scheduler 已執行或 Paper 已可靠。
- Canary 需要的週期與情境由事前 QA Plan 依 Release 風險、故障模式與證據目的決定，不使用未經分析的固定數字。
- 快速通道固定相同的必要 Binding，但不要求 Frozen QA Plan 或獨立 QA Decision。有界修復使用新的 exact-image Release／Context 與原輕量 Entry，不回填舊 Frozen Release。

## Runtime Cycle 完整性

Cycle 與 Schedule 狀態機、Claim 單一勝者與 `schedule_claim_conflict`、Watchdog 邊界、`completed` 不等於成功，以 `.claude/rules/paper-runtime.md` 為準（ops schema 與程式強制）。Release 驗收另外核對：

- 每個 Cycle 由 `release_id + trading_date` 唯一識別，並明列本 Cycle 實際的 Signal、Execution、Holding 與 Exit Exposure。每次排程嘗試開始工作前必須先取得 Claim。
- 冪等是指沒有第二個風險流程與狀態漂移，不是重播秘密 Token 或把拒絕改成成功。
- 只有持有同一 Claim Token 者可 Heartbeat 或寫 Terminal。是否核發下一個 Attempt 由版本化 Retry Policy 決定，不得超過 Contract。
- 交易安全 Terminal 先於非同步治理完成，並記錄交易狀態、語意 Outcome、Artifact 引用與 SHA-256；Outcome 與交易狀態必須符合 Contract。
- SQLite 必須能由已匯出的 Event 重建出相同的 Release、Cycle 與 Schedule 狀態。全現金是有效結果，但仍須完整執行該 Cycle 所需的交易安全與對帳路徑。

## 新風險前置 Gate 與重試

- 可能建立新風險的排程，必須有同一 Cycle 前置排程的 terminal 紀錄，其 Outcome 與交易狀態符合 Contract，且控制面已驗證為啟用。`unknown`、缺前置、逾時或 Gate 非零時記錄 cash／fail closed，不得取得 Risk Authorization 或開倉。Gate Artifact 交給 Risk Tool 驗證，Agent 口頭宣稱通過無效。
- 資料重試只在同一交易流程內處理可能恢復的資料缺漏，不建立第二個 Start 紀錄、不延長原截止、不重跑投資決策。
- 重試只依 Contract 的 `retry_policy` 由 Runtime 執行，次數不超過其上限（現行 Contract 為一次）；已有 Start 時不得猜測原流程已死而並行重跑。`ops schedule watchdog` 不重跑流程，只標記缺漏與逾期並告警。
- 委託或 Execution Request 逾時時，Watchdog 不得重送；先以 `execution-status` 與 `execution-reconcile` 確認唯一事件鏈，只有既有 Broker CLI 的冪等回放規則可處理相同 `client_order_id`。
- 超過啟動或終態截止後，只允許 fail closed、取消、停損、降低部位或強制歸零。

## 零曝險與報價

- 零 submitted 委託且零開放 Paper 部位時，曝險監控可維持暫停；狀態閘門記錄無曝險，設定或身分無法驗證時記錄控制面 unknown。
- 停損監控先驗證是否有開放部位；零部位時不需要即時報價，過期報價不得單獨升級為重大異常。
- 有 submitted 委託或開放部位時，監控無法確認啟用、行情過期、Event Chain 損壞或時間順序不明，都必須停止新風險並依告警路徑建立異常。

## Readiness 與 Canary

Readiness 必須拒絕：缺少實際 Exposure 所需的 Session、固定排程、Terminal 或 Dependency；Late Start、Expired Lease、控制面 unknown 或語意不符的 Terminal；Mixed Release、Artifact 雜湊漂移、資料或 Context 不一致；QA 缺失、不獨立、Runtime Smoke 或獨立告警未通過；補造、改寫或由舊 Ledger 重新標示的週期。準時完成但結果為 `control_plane_unknown`、`completed_with_major_anomaly`、`failed_closed` 或 `blocked_missing_dependency` 仍不就緒；Risk 拒絕只有在零委託且已對帳時可算成功。

下列任一情況使受影響的 Canary Evidence 失效並重新累積：關鍵排程逾期、缺 terminal 紀錄或 Run Artifact SHA-256 不一致；Release 含夜盤 Exposure 時，主要歸零、獨立安全歸零或零曝險驗證任一缺失、失敗，或收盤後仍非零曝險；有曝險時監控控制面無法驗證、前置缺失卻嘗試建立新風險，或日終後未歸零；Context、Protocol、Policy、模型路由或 Prompt 綁定改變；必要情境失敗。

達到週期門檻不等於自動升級；`operational_ready` 必須另有同一 Frozen Plan、同一 Release、由獨立者產生的 `passed` 判定。Canary 通過只證實營運流程，不證實策略 Edge、Paper 成交品質或 Live 資格。`operational_not_ready` 不得說成正常完成，不得補造前置訊號，不得以補單彌補錯過的時段。

## 證據完整性

- 合格 Evidence 必須由 `ops`、`report` 或正式控制面原生建立，UTF-8 編碼；不得以 PowerShell `Tee-Object`、shell 重導向、剪貼簿、聊天內容或人工轉錄建立合格收據。每份合格 Evidence 有不可變路徑、SHA-256、含時區時間、Release、Scenario、Actor、執行關聯、結果與權限效果。CLI stdout 只供即時控制，沒有原生 Artifact 路徑與 SHA-256 時不算 Release Evidence。不得以共用的概括性 `passed` 取代逐情境 Evidence。
- Capability material 只存在程序記憶體、持久紀錄只存單向 SHA-256，以 `.claude/rules/paper-runtime.md` 為準。發現可能含原始 capability material 的 Artifact 時，立即標記 `non_qualifying`、停止提交與放行，不得為美化結果而刪除、改寫或揭露其內容。
- 執行前完成 Registry、設定快照、Definition SHA-256 與正式執行關聯。控制面未提供實際模型或推理設定欄位時禁止補造，平台觀測限制列為 observation；任一關聯漂移、缺失或不明，結論為 `unknown`／`failed_closed`。
- SQLite 唯讀、Report／Audit 不可用、Artifact sink 不可用等故障探針，只能在全新隔離的演練 Runtime 注入，並以原生 UTF-8 不可變 Artifact 證明：交易安全 Terminal 在故障前已成立且雜湊不變；治理狀態為 `async_failed` 或等同的 fail-closed 狀態；不開 Cycle、不補造 Terminal、不呼叫 Risk／Broker、不新增風險；SQLite 與 Report 同時不可用時，改用與主要 Runtime 分離的主機告警紀錄（`/var/lib/aiql-host/alerts/` 與 journald 的 `aiql-alert`，見 `.claude/rules/tools-cli.md`），不得以 Connector 冒充獨立投遞證據。
- 測試時鐘、隔離 Cycle 與故障探針不計入真實 Canary。
- 日盤、夜盤、跨午夜各需實際交集的 Evidence，不得互相代替。任一必需情境 `failed` 或 `unknown`，整體結論即為 `failed_closed`，不得拼裝部分通過結果。
- QA 或 Qualification 需要匯出 SQLite 紀錄時，依 `.claude/rules/paper-runtime.md` 的匯出規則，目的完成後由產生它的工作移除。

## 不可由 Agent 覆寫

稽核紀錄；未經 Report CLI 驗證的外部通知與既有送達回執；升級清單所需獨立 QA 的獨立性、必需情境與 `failed`／`unknown` 判定。反方向同樣不可覆寫：快速通道與有界策略名單不得被不適用的完整 QA 阻止。

## 安全優先

Scope、Runtime 或 Evidence 不明時不得增加風險。取消、停損、降低部位、強制歸零、停止新風險與 Kill Switch 立即執行，不等待 Release 治理或文件更新。
